"""Serveur web local d'Alfred, écrit avec la seule bibliothèque standard de Python.

Routes :
    GET  /                              la page d'Alfred
    GET  /api/status                    moteurs disponibles, mission en cours, maître, salutation et présentation d'Alfred
    POST /api/maitre                    enregistre le prénom du maître dans le .env de cet ordinateur
    GET  /api/cases                     cas de test du dossier cas_de_test/
    POST /api/cases                     enregistre un cas de test écrit dans la page
    POST /api/missions                  lance une mission (« memoire »: false pour tout refaire avec l'IA,
                                        « oracle »: false pour interdire à l'agent de vision de regarder l'écran,
                                        « navigateur »: chromium, firefox ou webkit, « appareil »: "iPhone 15"...)
    POST /api/relance                   relance, l'un après l'autre, les cas dont la dernière exécution n'a pas réussi
    POST /api/propositions/stories      analyse un site et propose des user stories (critères en Gherkin). Oracle regarde
                                        chaque page (« oracle »: false pour l'interdire : aucune capture ne part à l'IA)
    GET  /api/propositions/captures/<n> la capture de la page n qu'Oracle a reçue pendant la dernière analyse
    POST /api/propositions/cas          propose des cas de test pour une user story
    POST /api/propositions/enregistrer  enregistre les propositions choisies dans cas_de_test/
    POST /api/conversation              une phrase libre du testeur : réponse d'Alfred et action contrôlée
    GET  /api/missions/<id>/events      événements de la mission, en direct (Server-Sent Events)
    POST /api/missions/<id>/stop        demande l'arrêt de la mission
    POST /api/presence                  la page est ouverte : signal envoyé toutes les 30 secondes
    POST /api/quitter                   arrête la mission en cours, puis Alfred
    POST /api/redemarrer                relance Alfred pour charger une mise à jour (jamais pendant une mission)
    GET  /missions/<id>/<fichier>       captures, rapport et tests générés
    GET  /rapports/<dossier>/<fichier>  fichiers d'une exécution passée (Alfred les ouvre quand on les lui demande)
    POST /api/synthese                  prépare le point pour le chef de projet (feu vert, orange ou rouge), sans IA
    GET  /rapports/synthese.html        la page de ce point, et sa version texte (synthese.md)
    GET  /rapports/point_po.html        le point pour le PO : la décision, les chiffres, la tendance et les captures
    POST /api/synthese/pdf              écrit ce point en PDF (point_po.pdf), à joindre à un mail
    POST /api/batrang/variantes         Batrang : une seconde IA écrit des variantes du cas choisi. Rien n'est joué
    POST /api/batrang                   joue les variantes cochées, une mission par variante
    GET  /api/batrang/bugs              les bugs à confirmer, chasse par chasse : le testeur décide de chacun
    POST /api/batrang/decision          confirmer (le bug devient un cas de test), fausse piste, ou annuler. Rien n'est joué
    POST /api/batrang/rejouer           rejoue la variante seule, fenêtre visible ; le résultat est noté dans sa chasse
    GET  /batrang/<chasse>/<fichier>    la page d'une chasse, et les rapports, fiches et captures de ses variantes

Sécurité : Alfred n'écoute que sur 127.0.0.1, refuse les requêtes dont l'en-tête
Host n'est pas local (protection contre le « DNS rebinding »), refuse les POST
venant d'un autre site et ne sert que les fichiers de ses propres missions.

Arrêt automatique (Alfred.app) : lancé avec arret_auto, Alfred s'arrête seul
quand plus aucune page ne s'est signalée depuis ce délai et qu'aucune mission
ne tourne. Fermer la fenêtre suffit donc à libérer la mémoire de l'ordinateur.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from dataclasses import replace
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Error as PlaywrightError

import agent
from agent import batrang, blancs, documentation, oracle, point_po, synthese
from agent.analyse import AnalysisError, SiteAnalysis, analyse_site
from agent.bilan import lire_executions
from agent.execution import missing_session
from agent.memoire import Memory
from agent.navigateur import choisir
from agent.propositions import (
    case_from_dict,
    criteres_de,
    criteres_du_texte,
    propose_cases,
    propose_stories,
    sans_cas,
    save_cases,
    save_stories,
    story_text,
)
from agent.providers import (
    DEFAULT_CLAUDE_MODEL,
    DEFAULT_GEMINI_MODEL,
    ProviderError,
    ScriptedProvider,
    make_provider,
)
from agent.resultat import read_results
from agent.solutions import MAX_ACTIONS
from agent import coffre
from agent.coffre import Coffre
from agent.testcase import TestCase, parse_test_case, slugify
from agent.user_stories import UserStory, feature_cases, story_from_dict

from . import maitre, modeles, narration, stabilite
from .audit import AuditManager
from .conversation import MAX_TEXT, build_context, converse, default_url, secrets_of
from .missions import MAX_SERIES, MissionBusy, MissionManager, Options, failed_cases
from .smoke import TYPES as SMOKE_TYPES
from .smoke import SmokeBusy, SmokeManager
from .tension import TensionManager

STATIC_DIR = Path(__file__).resolve().parent / "static"
CODE_DIR = Path(__file__).resolve().parent.parent  # le dossier du projet : agent/ et alfred/, tels qu'ils sont sur le disque
VERSION = agent.__version__  # la version chargée par ce programme, à son démarrage
# Les fichiers de la page, par dossier : le nom attendu et le type annoncé au navigateur. Le type du JavaScript est
# écrit ici, car celui de Windows vient du registre et peut être faux : le navigateur refuserait alors le fichier.
STATIC_FILES = {
    "js": (re.compile(r"[a-z]+\.js"), "text/javascript; charset=utf-8"),
    "css": (re.compile(r"[a-z]+\.css"), "text/css; charset=utf-8"),
    "polices": (re.compile(r"[a-z0-9-]+\.woff"), "font/woff"),
}
MISSION_ID = r"[\w.-]+"
CASE_CODE = re.compile(r"\s*([A-Z]{2,}-\d+)\b")
MAX_BODY = 200_000  # octets
MAX_PAUSE = 30.0  # secondes
# Une solution appliquée (agent/solutions.py) change un réglage de la relance : son nom là-bas, puis dans la demande de la page.
# Le nombre d'actions n'y est pas : la page n'a pas ce réglage, il va droit dans les options de la mission.
SURCHARGES = {"provider": "provider", "pause_s": "pause", "use_memory": "memoire", "headed": "headed", "oracle": "oracle"}
TEXT = "text/plain; charset=utf-8"
MISSION_FILE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".md": TEXT, ".py": TEXT, ".robot": TEXT, ".feature": TEXT,
                      ".json": "application/json; charset=utf-8", ".html": "text/html; charset=utf-8"}
REPORT_PAGE = "rapport.html"  # la page du rapport d'une exécution (report_html.py)
# Les seules pages HTML servies dans le dossier d'une exécution : le rapport et la fiche d'anomalie, écrits par l'agent
PAGES = (REPORT_PAGE, "anomalie.html")
POSTMAN_FILES = (".postman_collection.json", ".postman_environment.json")  # les seuls .json servis (pas resultat.json)
DEMO_PROPOSALS = "propositions_demo.json"  # réponses enregistrées : propositions de la démo sans IA
DEMO_BATRANG = "scenario_batrang_{code}.json"  # à côté du cas : la chasse de la démo sans IA (variantes écrites d'avance)
PERIMEES = "Ces variantes ne sont plus d'actualité : demandez-en de nouvelles."
DEMO_ORIGIN = "http://localhost:8000"
MAX_SAVED = 10  # propositions enregistrées en une fois
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; font-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
# La page du rapport d'une mission s'affiche dans la fenêtre d'Alfred, et nulle part ailleurs
CSP_RAPPORT = CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'")


def case_code(title: str) -> str | None:
    """« CT-01 Connexion valide » donne « CT-01 »."""
    match = CASE_CODE.match(title)
    return match.group(1) if match else None


def scenario_for(path: Path, case: TestCase) -> Path | None:
    """Scénario de la démo sans IA, s'il existe : scenario_CT-00.json à côté du cas."""
    code = case_code(case.title)
    scenario = path.parent / f"scenario_{code}.json" if code else None
    return scenario if scenario is not None and scenario.is_file() else None


def list_cases(cases_dir: Path, memory: Memory | None = None) -> list[dict]:
    """Les cas Markdown, puis chaque scénario des fichiers Gherkin (.feature), qui se lance comme un cas."""
    found: list[tuple[str, Path, TestCase, int]] = []  # (identifiant, fichier, cas, numéro du scénario)
    for path in cases_dir.rglob("*.md"):
        try:
            found.append((path.relative_to(cases_dir).as_posix(), path, parse_test_case(path.read_text(encoding="utf-8")), 0))
        except (OSError, UnicodeDecodeError, ValueError):
            continue  # ce fichier n'est pas un cas de test
    for path in cases_dir.rglob("*.feature"):
        try:
            scenarios = feature_cases(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        name = path.relative_to(cases_dir).as_posix()
        found += [(f"{name}#{number}", path, case, number) for number, case in enumerate(scenarios, 1)]
    cases = []
    for case_id, path, case, number in found:
        cases.append({
            "id": case_id,
            "code": case_code(case.title),
            "title": case.title,
            "url": case.url,
            "host": urlsplit(case.url).netloc,
            "text": case.text,
            # Avant le lancement : une étape qui tape un mot de passe en clair, un secret déclaré qui n'a pas de valeur
            "alertes": coffre.alertes(case.text),
            "blancs": blancs.trouver(case.text),  # « <mot de passe> », « <bouton de création> » : à compléter avant de lancer
            "secrets_manquants": [coffre.variable(nom) for nom in Coffre.from_case(case.text).manquants],
            # Chaque accès que le cas déclare : son libellé, et s'il a déjà sa valeur (elle se change depuis la page)
            "secrets": coffre.acces(case.text),
            "gherkin": number > 0,  # scénario d'un fichier .feature
            "demo": scenario_for(path, case) is not None,
            "memory": memory.info(case) if memory is not None else None,  # parcours déjà réussi, rejoué sans IA
            "_tri": (case_code(case.title) is None, case_code(case.title) or "", case_id.partition("#")[0], number),
        })
    cases.sort(key=lambda c: c.pop("_tri"))
    return cases


def secret_a_donner(variables: list[str]) -> str:
    """Ce que dit Alfred quand un cas attend un secret sans valeur. Dans la page, un champ la demande sous le cas :
    pas besoin d'ouvrir le fichier .env ni de relancer Alfred."""
    if len(variables) == 1:
        return f"Il manque la valeur d'un secret, {variables[0]} : donnez-la dans le champ affiché sous le cas, puis relancez."
    liste = ", ".join(variables[:-1]) + f" et {variables[-1]}"
    return f"Il manque la valeur de {len(variables)} secrets, {liste} : donnez-les dans les champs affichés sous le cas, puis relancez."


def load_case(cases_dir: Path, case_id: str) -> tuple[TestCase, Path]:
    """Un cas de test (« CT-01_x.md », ou « US-01_x.feature#2 » pour un scénario), sans sortir du dossier des cas."""
    name, _, number = case_id.partition("#")
    root = cases_dir.resolve()
    path = (root / name).resolve()
    if path.is_relative_to(root) and path.is_file():
        if path.suffix == ".md" and not number:
            return parse_test_case(path.read_text(encoding="utf-8")), path
        if path.suffix == ".feature" and number.isdigit():
            scenarios = feature_cases(path.read_text(encoding="utf-8"))
            if 1 <= int(number) <= len(scenarios):
                return scenarios[int(number) - 1], path
    raise ValueError("Cas de test introuvable.")


def providers_status() -> dict:
    """Moteurs disponibles. Les clés ne quittent jamais le serveur : seule leur présence est indiquée."""
    gemini, claude = bool(os.getenv("GEMINI_API_KEY")), bool(os.getenv("ANTHROPIC_API_KEY"))
    return {
        "gemini": {
            "ready": gemini,
            "model": os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,
            "oracle": os.getenv("GEMINI_ORACLE_MODEL") or "",  # le modèle d'Oracle ; vide : le même que le pilote
            "hint": None if gemini else "Ajoutez GEMINI_API_KEY dans le fichier .env, puis relancez Alfred.",
        },
        "claude": {
            "ready": claude,
            "model": os.getenv("CLAUDE_MODEL") or DEFAULT_CLAUDE_MODEL,
            "oracle": os.getenv("CLAUDE_ORACLE_MODEL") or "",
            "hint": None if claude else "Ajoutez ANTHROPIC_API_KEY dans le fichier .env, puis relancez Alfred.",
        },
        "scripted": {"ready": True, "model": "scénario simulé", "hint": None},
    }


class ServeurDiscret(ThreadingHTTPServer):
    """Un serveur local qui se tait quand la page se ferme avant la fin d'une réponse. Les autres erreurs s'affichent."""

    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class AlfredServer(ServeurDiscret):

    def __init__(self, address=("127.0.0.1", 8765), cases_dir="cas_de_test", reports_dir="rapports", max_steps=20,
                 env_path=".env", memory_dir=None, arret_auto: float | None = None, periode_veille: float = 15.0):
        super().__init__(address, AlfredHandler)
        self.arret_auto = arret_auto  # secondes sans page ouverte avant l'arrêt automatique (None : jamais)
        self.saluer_dans_la_page = False  # posé par le lanceur quand l'ordinateur n'a pas de voix système (voir maitre.py)
        self.derniere_presence = time.monotonic()
        # Change à chaque lancement : un onglet resté ouvert pendant une mise à jour voit qu'il date d'avant, et se recharge
        self.depart = f"{time.time_ns():x}"
        self.arrete = threading.Event()
        # Mise à jour et redémarrage : la version chargée, l'heure du démarrage, et le dossier du code sur le disque
        self.version, self.demarre, self.code = VERSION, time.time(), CODE_DIR
        self.redemarrable = False  # posé par le lanceur quand un veilleur relancera Alfred (relance.py)
        self.relance_demandee = False
        self.cases_dir = Path(cases_dir)
        self.env_path = Path(env_path)  # le .env de cet ordinateur : clés d'API et prénom du maître
        self.missions = MissionManager(Path(reports_dir), max_steps, memory_dir, self.env_path)
        self.smoke = SmokeManager(Path(reports_dir))  # smoke test d'un site : un à la fois, comme les missions
        self.tension = TensionManager(Path(reports_dir))  # test de tension : jamais en même temps qu'un autre test
        self.audit = AuditManager(Path(reports_dir))  # audit : performance, API, accessibilité, chaos, aspect
        self.memory = Memory(self.missions.memory_dir)
        self.proposing = threading.Lock()  # une proposition à la fois : chacune coûte une requête au modèle
        # Un enregistrement de propositions à la fois : deux demandes ne lisent jamais les mêmes numéros libres. Et la
        # dernière sélection enregistrée : envoyée deux fois (un double clic), elle n'est écrite qu'une fois
        self.enregistrement = threading.Lock()
        self.derniere_selection: tuple[str, dict] | None = None
        self.talking = threading.Lock()  # une phrase à la fois dans la conversation libre
        self.impression = threading.Lock()  # un PDF à la fois : chacun lance un navigateur
        self.last_analysis: SiteAnalysis | None = None  # sert à rédiger les cas avec les libellés exacts du site
        # Batrang : les dernières variantes proposées, relues par le programme. Seules celles-là peuvent être jouées, une fois
        self.variantes_proposees: dict | None = None
        port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.allowed_origins = {f"http://{host}" for host in self.allowed_hosts}
        if arret_auto is not None:
            threading.Thread(target=self._veiller, args=(periode_veille,), name="veille", daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"

    # --- Présence de la page, arrêt ---------------------------------------------------

    def presence(self) -> None:
        """La page d'Alfred est ouverte : l'arrêt automatique attend encore."""
        self.derniere_presence = time.monotonic()

    def mission_en_cours(self) -> bool:
        current = self.missions.current
        return (current is not None and not current.finished) or self.essai_en_cours()

    def essai_en_cours(self) -> bool:
        """Un smoke test, un test de tension ou un audit est en cours."""
        return self.smoke.en_cours() or self.tension.en_cours() or self.audit.en_cours()

    def occupe(self) -> str | None:
        """Ce qui empêche de lancer autre chose : une mission, un smoke test ou un test de tension en cours."""
        if self.smoke.en_cours():
            return "Un smoke test est en cours : attendez la fin ou arrêtez-le."
        if self.tension.en_cours():
            return "Un test de tension est en cours : attendez la fin ou arrêtez-le."
        if self.audit.en_cours():
            return "Un audit est en cours : attendez la fin ou arrêtez-le."
        current = self.missions.current
        if current is not None and not current.finished:
            return "Une mission est déjà en cours : attendez la fin ou arrêtez-la."
        return None

    def arreter_mission(self) -> None:
        """Demande l'arrêt de la mission en cours, et des missions suivantes d'une série."""
        self.smoke.arreter()
        self.tension.arreter()
        self.audit.arreter()
        current = self.missions.current
        if current is not None and not current.finished:
            current.stop_event.set()
            if current.serie is not None:
                current.serie.stop.set()

    def quitter(self) -> None:
        """Arrête la mission en cours, puis le serveur. Depuis un autre fil que serve_forever."""
        if self.arrete.is_set():
            return
        self.arrete.set()
        self.arreter_mission()
        threading.Thread(target=self.shutdown, name="arret", daemon=True).start()

    def redemarrer(self) -> None:
        """Arrête le serveur pour que le veilleur relance Alfred : le lanceur rend alors le code de relance."""
        self.relance_demandee = True
        self.quitter()

    def mise_a_jour(self) -> dict | None:
        """Le code sur le disque n'est plus celui qui tourne : {"version": celle du disque, ou None si elle n'a pas changé}.

        Alfred charge son code au démarrage. Une mise à jour installée ensuite ne sert donc qu'après un redémarrage :
        elle se reconnaît à un numéro de version différent, ou à un fichier de code écrit depuis le démarrage.
        """
        try:
            texte = (self.code / "agent" / "__init__.py").read_text(encoding="utf-8")
            sources = [chemin for dossier in ("agent", "alfred") for chemin in (self.code / dossier).rglob("*.py")]
            recent = max((chemin.stat().st_mtime for chemin in sources), default=0.0)
        except OSError:
            return None  # dossier illisible un instant (synchronisation en cours) : pas de fausse alerte
        trouve = re.search(r'^__version__\s*=\s*"([^"]+)"', texte, re.MULTILINE)
        version = trouve.group(1) if trouve else self.version
        if version != self.version:
            return {"version": version}
        return {"version": None} if recent > self.demarre else None

    def attendre_mission(self, delai: float) -> None:
        """Après l'arrêt du serveur : la mission arrêtée a le temps d'écrire son rapport avant la fin du programme."""
        fin = time.monotonic() + delai
        while self.mission_en_cours() and time.monotonic() < fin:
            time.sleep(0.2)

    def _veiller(self, periode: float) -> None:
        """Arrêt automatique : plus de page ouverte depuis arret_auto secondes, et aucune mission en cours."""
        while not self.arrete.wait(periode):
            if self.mission_en_cours():
                self.presence()  # une mission peut durer : le délai repart de sa fin
            elif time.monotonic() - self.derniere_presence > self.arret_auto:
                print("Plus de fenêtre Alfred ouverte : Alfred s'arrête.", flush=True)
                self.quitter()

    def status(self) -> dict:
        current = self.missions.current
        nom = maitre.nom_du_maitre()
        saluer, self.saluer_dans_la_page = self.saluer_dans_la_page, False  # une seule fois par lancement
        return {
            "providers": providers_status(),
            "mission": current.summary() if current else None,
            "max_steps": self.missions.max_steps,
            "dossier_rapports": self.missions.reports_dir.as_posix(),  # pour écrire la commande qui lance un fichier généré
            "modeles": modeles.SUGGESTIONS,
            "smoke": self.smoke.current.resume() if self.smoke.current else None,
            "tension": self.tension.current.resume() if self.tension.current else None,
            "audit": self.audit.current.resume() if self.audit.current else None,
            "maitre": {"nom": nom, "suggestion": maitre.suggestion(), "ordinateur": socket.gethostname()},
            "salutation": maitre.salutation(nom),
            "identite": maitre.identite(nom),
            "saluer": saluer,  # la page doit dire la salutation à voix haute (pas de voix système sur cet ordinateur)
            "depart": self.depart,
            "version": self.version,
            "mise_a_jour": self.mise_a_jour(),  # le code sur le disque a changé depuis le démarrage : à charger en redémarrant
            "redemarrage": self.redemarrable,  # la page peut demander le redémarrage (bouton « Redémarrer »)
            "batrang": {"a_decider": self.bugs_a_decider()[1]},  # la page montre le bouton « Bugs à confirmer » s'il y en a
        }

    def bugs_a_decider(self) -> tuple[list[batrang.Chasse], int]:
        """Les chasses qui ont encore un bug à décider, la plus récente d'abord, et le nombre de ces bugs."""
        chasses = batrang.chasses_a_decider(self.missions.reports_dir)
        return chasses, sum(len(batrang.a_decider(chasse)) for chasse in chasses)


class AlfredHandler(BaseHTTPRequestHandler):
    server: AlfredServer
    server_version = "Alfred"
    sys_version = ""
    _tenu = None  # le verrou que cette demande tient (conversation ou propositions), s'il y en a un

    def log_message(self, format, *args):  # pas de journal HTTP dans le terminal
        pass

    # --- Routage -------------------------------------------------------------

    def do_GET(self):
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        if path == "/":
            return self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        dossier, _, nom = path.removeprefix("/").partition("/")
        if dossier in STATIC_FILES and STATIC_FILES[dossier][0].fullmatch(nom):
            return self._send_file(STATIC_DIR / dossier / nom, STATIC_FILES[dossier][1], cache=dossier == "polices")
        if path == "/api/status":
            return self._json(200, self.server.status())
        if path == "/api/cases":
            return self._json(200, {"cases": list_cases(self.server.cases_dir, self.server.memory)})
        if match := re.fullmatch(rf"/api/missions/({MISSION_ID})/events", path):
            return self._events(match.group(1))
        if match := re.fullmatch(r"/api/propositions/captures/(\d{1,2})", path):
            return self._capture_analysee(int(match.group(1)))
        if match := re.fullmatch(rf"/missions/({MISSION_ID})/(.+)", path):
            return self._mission_file(match.group(1), unquote(match.group(2)))
        if match := re.fullmatch(r"/rapports/(\d{8}-\d{6}_[\w.-]+)/((?:captures/)?[\w.-]+)", path):
            return self._report_file(match.group(1), match.group(2))
        if match := re.fullmatch(r"/batrang/(\d{8}-\d{6}_[\w.-]+)/((?:V\d+_[\w.-]+/)?(?:captures/)?[\w.-]+)", path):
            return self._batrang_file(match.group(1), match.group(2))
        if path == "/api/batrang/bugs":
            return self._batrang_bugs()
        if path == f"/rapports/{point_po.SORTIE}":  # le point pour le PO s'affiche dans la fenêtre d'Alfred
            return self._send_file(self.server.missions.reports_dir / point_po.SORTIE, "text/html; charset=utf-8",
                                   politique=CSP_RAPPORT)
        if path == f"/rapports/{point_po.PDF}":
            return self._send_file(self.server.missions.reports_dir / point_po.PDF, "application/pdf", telechargement=True)
        if path in ("/rapports/synthese.html", "/rapports/synthese.md", "/rapports/synthese.txt"):  # à côté des rapports
            return self._send_file(self.server.missions.reports_dir / path.rpartition("/")[2],
                                   "text/html; charset=utf-8" if path.endswith(".html") else TEXT)
        if match := re.fullmatch(r"/api/smoke/(\d{8}-\d{6}b*)", path):
            return self._smoke_status(match.group(1))
        if match := re.fullmatch(r"/smoke/(\d{8}-\d{6}b*)/((?:captures/)?[\w.-]+)", path):
            return self._smoke_file(match.group(1), match.group(2))
        if match := re.fullmatch(r"/api/tension/(\d{8}-\d{6}b*)", path):
            return self._smoke_status(match.group(1), self.server.tension)
        if match := re.fullmatch(r"/tension/(\d{8}-\d{6}b*)/([\w.-]+)", path):
            return self._smoke_file(match.group(1), match.group(2), self.server.tension)
        if path == "/api/audits":
            return self._json(200, {"audits": self.server.audit.precedents()})
        if match := re.fullmatch(r"/api/audit/(\d{8}-\d{6}b*)", path):
            return self._smoke_status(match.group(1), self.server.audit)
        if match := re.fullmatch(r"/audit/(\d{8}-\d{6}b*)/([\w.-]+)", path):
            return self._smoke_file(match.group(1), match.group(2), self.server.audit)
        self._json(404, {"error": "Adresse inconnue."})

    def do_POST(self):
        if not self._host_ok() or not self._post_ok():
            return
        path = urlsplit(self.path).path
        if path == "/api/missions":
            return self._start_mission()
        if path == "/api/relance":
            return self._relaunch()
        if path == "/api/cases":
            return self._save_case()
        if path == "/api/maitre":
            return self._save_master()
        if path == "/api/modele":
            return self._save_model()
        if path == "/api/secrets":
            return self._save_secret()
        if path == "/api/smoke":
            return self._start_smoke()
        if match := re.fullmatch(r"/api/smoke/(\d{8}-\d{6}b*)/stop", path):
            return self._stop_smoke(match.group(1))
        if path == "/api/tension":
            return self._start_tension()
        if match := re.fullmatch(r"/api/tension/(\d{8}-\d{6}b*)/stop", path):
            return self._stop_smoke(match.group(1), self.server.tension)
        if path == "/api/audit":
            return self._start_audit()
        if match := re.fullmatch(r"/api/audit/(\d{8}-\d{6}b*)/stop", path):
            return self._stop_smoke(match.group(1), self.server.audit)
        if path == "/api/batrang/variantes":
            return self._batrang_propose()
        if path == "/api/batrang":
            return self._batrang_start()
        if path == "/api/batrang/decision":
            return self._batrang_decide()
        if path == "/api/batrang/rejouer":
            return self._batrang_replay()
        if path == "/api/stabilite":
            return self._start_stability()
        if path == "/api/synthese":
            return self._synthese()
        if path == "/api/synthese/pdf":
            return self._synthese_pdf()
        if match := re.fullmatch(rf"/api/missions/({MISSION_ID})/stop", path):
            return self._stop_mission(match.group(1))
        if path == "/api/propositions/stories":
            return self._propose(self._stories)
        if path == "/api/propositions/cas":
            return self._propose(self._cases)
        if path == "/api/propositions/enregistrer":
            return self._save_proposals()
        if path == "/api/conversation":
            return self._converse()
        if path == "/api/presence":
            self._vider()
            self.server.presence()
            return self._json(200, {"ok": True, "depart": self.server.depart, "mise_a_jour": self.server.mise_a_jour()})
        if path == "/api/redemarrer":
            return self._redemarrer()
        if path == "/api/quitter":
            self._vider()
            stopping = self.server.mission_en_cours()
            self._json(202, {"arret": True, "mission_arretee": stopping})
            return self.server.quitter()
        self._json(404, {"error": "Adresse inconnue."})

    def _redemarrer(self):
        """Relancer Alfred pour charger une mise à jour : seulement s'il a un veilleur, et jamais au milieu d'un travail."""
        self._vider()
        if not self.server.redemarrable:
            return self._json(409, {"error": "Alfred ne peut pas se relancer seul ici : fermez-le, puis relancez-le "
                                             "(Alfred.bat, Alfred.app ou python -m alfred)."})
        occupe = self.server.occupe()
        if occupe is None and self.server.proposing.locked():
            occupe = "Je prépare des propositions : attendez qu'elles arrivent avant de redémarrer."
        if occupe is not None:
            return self._json(409, {"error": occupe})
        self._json(202, {"redemarrage": True, "depart": self.server.depart})
        return self.server.redemarrer()

    # --- Protections -----------------------------------------------------------

    def _host_ok(self) -> bool:
        if self.headers.get("Host", "") in self.server.allowed_hosts:
            return True
        self._json(403, {"error": "Alfred ne répond qu'aux adresses locales (127.0.0.1 ou localhost)."})
        return False

    def _post_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.allowed_origins:
            self._json(403, {"error": "Requête venant d'un autre site : refusée."})
            return False
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            self._json(415, {"error": "Le corps de la requête doit être au format JSON."})
            return False
        return True

    def _vider(self) -> None:
        """Lit le corps d'une requête qui n'attend pas de paramètre, pour ne pas le laisser dans la connexion."""
        try:
            length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
        except ValueError:
            return
        if length > 0:
            self.rfile.read(length)

    def _body(self) -> dict:
        try:
            length = int(str(self.headers.get("Content-Length") or 0).strip())
        except ValueError:
            length = -1
        if length < 0:  # lire « -1 octet », c'est lire jusqu'à la fermeture de la connexion : le fil resterait bloqué
            raise ValueError("Requête mal formée : sa longueur n'est pas un nombre positif.")
        if length > MAX_BODY:
            raise ValueError("Requête trop volumineuse.")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("Un objet JSON est attendu.")
        return data

    # --- Missions ----------------------------------------------------------------

    @staticmethod
    def _options(body: dict) -> Options:
        """Les réglages d'une mission : fenêtre, pause, mémoire, navigateur, appareil et Oracle (vérifiés)."""
        try:
            navigateur, appareil = choisir(str(body.get("navigateur") or "chromium"), str(body.get("appareil") or "") or None)
        except ValueError as exc:  # « navigateur inconnu : ... » devient une phrase
            raise ValueError(str(exc)[:1].upper() + str(exc)[1:]) from None
        return Options(headed=bool(body.get("headed")), pause_s=min(max(float(body.get("pause") or 0), 0.0), MAX_PAUSE),
                       use_memory=body.get("memoire", True) is not False,
                       navigateur=navigateur, appareil=appareil, oracle=body.get("oracle", True) is not False)

    def _start_mission(self):
        if self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": self.server.occupe()})
        try:
            body = self._body()
            case, scenario = self._case_from(body)
            if body.get("url"):  # champ « Site à tester » : même cas, autre adresse
                case = case.with_url(str(body["url"]))
            trous = blancs.trouver(case.text)
            if trous:  # un cas à trous (« <mot de passe> », « <bouton de création> ») : rien ne part, au testeur de le compléter
                raise ValueError(blancs.phrase(trous))
            manquants = [coffre.variable(nom) for nom in Coffre.du_cas(case).manquants]
            if manquants:  # le cas écrit {secret:NOM} sans valeur : rien ne part, la page demande la valeur sous le cas
                raise ValueError(secret_a_donner(manquants))
            # « Appliquer » une solution proposée à la fin d'une mission : ses réglages priment sur ceux de la page
            solution, origine = self._solution(body, case)
            if solution is not None:
                body = {**body, **{cle: solution.relance[nom] for nom, cle in SURCHARGES.items() if nom in solution.relance}}
            provider = self._provider_from(body.get("provider", "gemini"), scenario)
            options = self._options(body)
            if solution is not None:
                actions = min(int(solution.relance.get("max_steps") or 0), MAX_ACTIONS) or None
                options = replace(options, max_steps=actions, chaine=(*origine.chaine, solution))
            # Le cas reprend une session qui n'est pas encore enregistrée : Alfred joue d'abord le cas qui l'enregistre
            prealable = None if body.get("url") else self._prealable(case, str(body.get("provider") or "gemini"))
            if prealable is not None:
                mission = self.server.missions.start_series([prealable, (case, provider)], options, mode="prerequis",
                                                            session=case.session)
            else:
                mission = self.server.missions.start(case, provider, headed=options.headed, pause_s=options.pause_s,
                                                     use_memory=options.use_memory,
                                                     navigateur=options.navigateur, appareil=options.appareil,
                                                     oracle=options.oracle, max_steps=options.max_steps, chaine=options.chaine)
            if solution is not None:
                origine.appliquees.add(solution.code)  # la relance est partie : cette solution ne jouera pas deux fois
        except MissionBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, ProviderError) as exc:
            return self._json(400, {"error": str(exc)})
        reponse = {"id": mission.id, "events": f"/api/missions/{mission.id}/events"}
        if solution is not None:
            reponse["appliquee"], reponse["say"] = solution.to_dict(), narration.solution_speech(solution)
        if prealable is not None:
            reponse["solution"] = {"session": case.session, "prealable": prealable[0].title, "demande": case.title}
            reponse["say"] = narration.prerequisite_speech(case.session, prealable[0].title, case.title)
        self._json(201, reponse)

    def _solution(self, body: dict, case: TestCase):
        """La solution que le testeur applique, et la mission qui la proposait. (None, None) : une mission ordinaire.

        La page ne renvoie que deux repères : la mission et le code de la solution. Les réglages de la relance sont
        ceux que le serveur a gardés : rien de ce que la page écrirait à leur place n'est lu.
        """
        demande = body.get("solution")
        if demande is None:
            return None, None
        origine = self.server.missions.missions.get(str(demande.get("mission"))) if isinstance(demande, dict) else None
        if origine is None:
            raise ValueError("Cette solution n'est plus disponible : relancez la mission pour en avoir de nouvelles.")
        code = demande.get("code") if isinstance(demande.get("code"), str) else ""
        if code in origine.appliquees:
            raise ValueError("Cette solution a déjà été appliquée.")
        solution = next((proposee for proposee in origine.proposees if proposee.code == code and proposee.applicable), None)
        if solution is None:
            raise ValueError("Cette solution n'est pas proposée pour cette mission.")
        if origine.case.title != case.title:
            raise ValueError(f"Cette solution vaut pour {origine.case.title} : choisissez ce cas pour l'appliquer.")
        return solution, origine

    def _prealable(self, case: TestCase, name: str):
        """Le cas du dossier qui enregistre la session que ce cas reprend, si elle manque : (cas, modèle), sinon None.

        Seulement un cas du dossier des cas de test, et un seul : Alfred ne remonte pas une chaîne de prérequis.
        Avec la démo sans IA, ce cas doit avoir son scénario enregistré.
        """
        if missing_session(case, self.server.missions.sessions_dir) is None:
            return None
        for entry in list_cases(self.server.cases_dir, self.server.memory):
            try:
                autre, path = load_case(self.server.cases_dir, entry["id"])
            except ValueError:
                continue
            if autre.save_session != case.session:
                continue
            if missing_session(autre, self.server.missions.sessions_dir) is not None:
                continue  # ce cas attend lui-même une session qui manque (ou c'est le cas demandé) : pas de chaîne
            scenario = scenario_for(path, autre)
            if name == "scripted" and scenario is None:
                continue
            return autre, self._provider_from(name, scenario)
        return None

    def _relaunch(self):
        """« Relance les tests en échec » : les cas dont la dernière exécution n'a pas réussi, l'un après l'autre."""
        if self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": self.server.occupe()})
        try:
            body = self._body()
            options = self._options(body)
            name = str(body.get("provider") or "gemini")
            cases = list_cases(self.server.cases_dir, self.server.memory)
            failed = failed_cases(cases, read_results(self.server.missions.reports_dir, limit=500))
            items, skipped = [], 0
            for entry in failed:
                case, path = load_case(self.server.cases_dir, entry["id"])
                scenario = scenario_for(path, case)
                if name == "scripted" and scenario is None:  # la démo sans IA ne rejoue que les cas qui ont un scénario
                    skipped += 1
                    continue
                items.append((case, self._provider_from(name, scenario)))
            if not items:
                say = narration.nothing_to_relaunch_speech() if not failed else (
                    "Les tests en échec n'ont pas de démo sans IA : choisissez Gemini ou Claude pour les relancer.")
                return self._json(200, {"cas": [], "say": say})
            mission = self.server.missions.start_series(items, options)
        except MissionBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, ProviderError) as exc:
            return self._json(400, {"error": str(exc)})
        titles = [case.title for case, _ in items[:MAX_SERIES]]
        self._json(201, {"id": mission.id, "events": f"/api/missions/{mission.id}/events", "cas": titles,
                         "say": narration.relaunch_speech(titles, skipped)})

    def _start_stability(self):
        """Test de stabilité : le même cas joué plusieurs fois, l'un après l'autre."""
        if self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": self.server.occupe()})
        try:
            body = self._body()
            fois = stabilite.verifier_fois(body.get("fois", 5))
            case, scenario = self._case_from(body)
            if body.get("url"):
                case = case.with_url(str(body["url"]))
            # un moteur neuf par passage : celui de la démo avance dans son scénario
            items = [(case, self._provider_from(body.get("provider", "gemini"), scenario)) for _ in range(fois)]
            mission = self.server.missions.start_series(items, self._options(body), "stabilite")
        except MissionBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, ProviderError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, {"id": mission.id, "events": f"/api/missions/{mission.id}/events", "fois": fois})

    # --- Batrang, le chasseur de bugs ----------------------------------------------------

    def _batrang_demo(self, body: dict, case: TestCase) -> tuple[ScriptedProvider, list[list[dict]]]:
        """La démo sans IA d'une chasse : (la réponse enregistrée, à la place de la seconde IA ; le scénario de chaque variante)."""
        code = case_code(case.title)
        chemin = load_case(self.server.cases_dir, str(body["case"]))[1].parent / DEMO_BATRANG.format(code=code) if (
            body.get("case") and code) else None
        if chemin is None or not chemin.is_file():
            raise ValueError("La démo sans IA de Batrang n'existe que pour les cas qui ont une chasse enregistrée, comme CT-90. "
                             "Pour ce cas, choisissez Gemini ou Claude.")
        reponse, scenarios = batrang.lire_demo(chemin)
        if len(batrang.lire_variantes(reponse, case, batrang.MAX_VARIANTES)[0]) != len(scenarios):
            raise ValueError("démo sans IA illisible (un scénario par variante est attendu)")  # sinon, une variante jouerait le scénario d'une autre
        return ScriptedProvider([json.loads(reponse)]), scenarios

    def _batrang_propose(self):
        """Une seconde IA écrit des variantes du cas choisi : une requête, du texte. Rien n'est joué, le testeur choisit d'abord.

        Le programme relit chaque variante (terrain du cas, forme) et garde la liste : seules ces variantes pourront être jouées.
        """
        current = self.server.missions.current
        if (current is not None and not current.finished) or self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": "Une mission est en cours : attendez sa fin pour demander des variantes."})
        if not self._prendre(self.server.proposing):
            self._vider()
            return self._json(409, {"error": "Je prépare déjà des propositions : un instant."})
        try:
            body = self._body()
            nombre = batrang.verifier_nombre(body.get("nombre"))
            case = self._case_from(body)[0]
            if body.get("url"):  # champ « Site à tester » : même cas, autre adresse. C'est le testeur qui choisit le terrain
                case = case.with_url(str(body["url"]))
            name, scenarios = str(body.get("provider") or "gemini"), None
            if name == "scripted":
                provider, scenarios = self._batrang_demo(body, case)
            else:
                provider = self._provider_from(name, None)
            parcours = batrang.dernier_parcours(case, self.server.missions.reports_dir)
            variantes, ecartees = self._from_model(lambda: batrang.proposer(case, provider, nombre, parcours))
        except ProviderError as exc:
            return self._json(502, {"error": f"Le modèle n'a pas pu répondre : {exc}"})
        except (ValueError, TypeError) as exc:
            return self._json(502 if getattr(exc, "du_modele", False) else 400, {"error": str(exc)})
        finally:
            self._rendre()
        proposition = {"id": secrets.token_hex(8), "source": case, "variantes": variantes, "ecartees": ecartees,
                       "provider": name, "scenarios": scenarios}
        self.server.variantes_proposees = proposition
        self._json(200, {
            "proposition": proposition["id"], "cas": case.title, "demo": name == "scripted",
            "variantes": [{"numero": numero, "titre": v.titre, "technique": v.technique, "idee": v.idee, "etapes": v.etapes,
                           "resultats": v.resultats} for numero, v in enumerate(variantes, 1)],
            "ecartees": ecartees,
            # Par variante, au plus : les actions du pilote, les regards d'Oracle, le diagnostic d'un échec. La page annonce le total
            "cout": {"actions": self.server.missions.max_steps, "oracle": oracle.MAX_REGARDS, "diagnostic": 1},
            "say": narration.batrang_proposal_speech(len(variantes), case.title, len(ecartees))})

    def _batrang_start(self):
        """Joue les variantes cochées, l'une après l'autre. La page n'envoie que des numéros : le texte des variantes est
        celui que le programme a relu et gardé, jamais celui d'une requête."""
        if self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": self.server.occupe()})
        try:
            body = self._body()
            current = self.server.missions.current
            if current is not None and not current.finished:
                raise MissionBusy("Une mission est déjà en cours : attendez sa fin ou arrêtez-la.")
            proposition, cle = self.server.variantes_proposees, body.get("proposition")
            if proposition is None or not isinstance(cle, str) or not secrets.compare_digest(cle.encode(), proposition["id"].encode()):
                raise ValueError(PERIMEES)
            choix = body.get("choix")
            if not isinstance(choix, list) or not choix:
                raise ValueError("Cochez au moins une variante.")
            for numero in choix:
                if isinstance(numero, bool) or not isinstance(numero, int) or not 1 <= numero <= len(proposition["variantes"]):
                    raise ValueError(f"Variante inconnue : {numero}.")
            numeros = sorted(set(choix))
            options = self._options(body)
            # Un moteur par variante : celui de la démo avance dans son scénario, et chaque variante a le sien
            providers = [ScriptedProvider(proposition["scenarios"][numero - 1]) if proposition["scenarios"] is not None
                         else self._provider_from(proposition["provider"], None) for numero in numeros]
            mission = self.server.missions.start_chasse(proposition["source"], [proposition["variantes"][n - 1] for n in numeros],
                                                        providers, options, proposition["ecartees"], numeros)
            self.server.variantes_proposees = None  # une proposition sert une fois
        except MissionBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, ProviderError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, {"id": mission.id, "events": f"/api/missions/{mission.id}/events", "variantes": len(numeros),
                         "say": narration.batrang_start_speech(len(numeros), proposition["source"].title)})

    # Après la chasse : le testeur décide de chaque bug à confirmer. La page n'envoie que le nom d'une chasse et un numéro :
    # le texte d'une variante est toujours relu sur le disque, puis contrôlé comme le jour où il a été écrit.

    def _dossier_de_chasse(self, nom) -> Path:
        """Le dossier d'une chasse nommée par la page : un vrai dossier, directement dans rapports/batrang, rien d'autre."""
        racine = (self.server.missions.reports_dir / batrang.DOSSIER).resolve()
        if isinstance(nom, str) and batrang.NOM_DE_CHASSE.fullmatch(nom):
            dossier = (racine / nom).resolve()
            if dossier.parent == racine and dossier.name == nom and dossier.is_dir():
                return dossier
        raise ValueError("Cette chasse est introuvable.")

    def _cas_du_testeur(self) -> dict[str, tuple[TestCase, Path]]:
        """Les cas du testeur, par titre (le premier fichier, dans l'ordre des noms, pour un titre écrit deux fois)."""
        cases_dir, trouves = self.server.cases_dir, {}
        for path in sorted(cases_dir.rglob("*.md")) + sorted(cases_dir.rglob("*.feature")):
            try:
                texte = path.read_text(encoding="utf-8")
                cas = [parse_test_case(texte)] if path.suffix == ".md" else feature_cases(texte)
            except (OSError, UnicodeDecodeError, ValueError):
                continue  # ce fichier n'est pas un cas de test
            for case in cas:
                trouves.setdefault(case.title, (case, path))
        return trouves

    @staticmethod
    def _source(chasse: batrang.Chasse, cas: dict[str, tuple[TestCase, Path]]) -> tuple[TestCase, Path]:
        """Le cas d'origine d'une chasse, relu dans les cas du testeur : la chasse ne garde ni son texte ni son mot de passe.
        Jouée sur une autre adresse (champ « Site à tester »), elle y reste : c'est là que le défaut a été vu."""
        if chasse.cas not in cas:
            raise ValueError(f"Le cas d'origine, « {chasse.cas} », n'est plus dans vos cas de test : sans lui, je ne peux ni "
                             "rejouer cette variante ni en faire un cas.")
        case, path = cas[chasse.cas]
        return (case if case.url == chasse.url else case.with_url(chasse.url)), path

    def _chasse_pour_la_page(self, chasse: batrang.Chasse, cas: dict[str, tuple[TestCase, Path]]) -> dict:
        """Une chasse et ses bugs, décidés ou non, pour la fenêtre « Bugs à confirmer »."""
        adresse = f"/batrang/{chasse.dossier.name}"

        def lien(passage: batrang.Passage, fichier: str) -> str | None:
            return f"{adresse}/{passage.dossier}/{fichier}" if passage.dossier and fichier else None

        source = cas.get(chasse.cas)
        return {
            "chasse": chasse.dossier.name, "cas": chasse.cas, "quand": f"{chasse.debut:%d/%m/%Y à %H:%M}", "demo": chasse.demo,
            "modele": chasse.modele, "source": source is not None,  # sans le cas d'origine : ni rejeu, ni cas créé
            "page": f"{adresse}/{batrang.PAGE}",
            # Où la chasse a été jouée. Ailleurs que sur l'adresse du cas (champ « Site à tester ») : la fenêtre le dit,
            # parce qu'un rejeu ira à cette adresse et que le cas créé la gardera
            "url": chasse.url, "autre_site": source is not None and source[0].url != chasse.url,
            "bugs": [{"numero": p.numero, "titre": p.variante.titre, "technique": p.variante.technique, "idee": p.variante.idee,
                      "constat": p.constat, "gravite": p.gravite, "etapes": p.variante.etapes, "resultats": p.variante.resultats,
                      "decision": p.decision, "cas_cree": p.cas_cree, "rejeu": batrang.dernier_rejeu(p), "rejeux": len(p.rejeux),
                      "rapport": lien(p, p.rapport), "anomalie": lien(p, p.anomalie)}
                     for p in chasse.passages if p.etat == "bug"],
        }

    def _batrang_bugs(self):
        """Les bugs à confirmer, chasse par chasse, et ce que coûte un rejeu (au plus) : la fenêtre l'annonce avant."""
        chasses, nombre = self.server.bugs_a_decider()
        cas = self._cas_du_testeur()
        self._json(200, {"chasses": [self._chasse_pour_la_page(chasse, cas) for chasse in chasses], "a_decider": nombre,
                         "cout": {"actions": self.server.missions.max_steps, "oracle": oracle.MAX_REGARDS, "diagnostic": 1}})

    def _batrang_decide(self):
        """Le testeur décide d'un bug : confirmer (il devient un de ses cas de test, et son exécution rejoint ses résultats),
        fausse piste, ou retour en arrière. Une décision ne joue rien et n'appelle aucun modèle."""
        try:
            body = self._body()
            dossier = self._dossier_de_chasse(body.get("chasse"))
            decision, numero = body.get("decision"), body.get("numero")
            if not isinstance(decision, str) or decision not in (batrang.CONFIRME, batrang.FAUSSE_PISTE, ""):
                raise ValueError("Décision inconnue.")
            cas = self._cas_du_testeur()
            if decision == batrang.CONFIRME:
                chasse = batrang.charger(dossier)
                batrang.bug_a_decider(chasse, numero)  # d'abord le bug : le cas d'origine ne sert que pour un bug à décider
                source = self._source(chasse, cas)[0]
                chasse, chemin, resultat = batrang.confirmer(dossier, numero, source, self.server.cases_dir,
                                                             self.server.missions.reports_dir)
                titre = parse_test_case(chemin.read_text(encoding="utf-8")).title
                reponse = {"cas": {"fichier": chemin.name, "titre": titre,
                                   "id": chemin.relative_to(self.server.cases_dir).as_posix()},
                           "resultat": resultat.name if resultat is not None else None,
                           "say": narration.batrang_confirm_speech(titre, resultat is not None)}
            else:
                chasse = batrang.decider(dossier, numero, decision)
                reponse = {"say": narration.batrang_decision_speech(decision)}
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        except OSError:  # dossier verrouillé, disque plein : rien n'a été écrit à moitié (voir batrang.confirmer)
            return self._json(500, {"error": "Je n'ai pas pu écrire cette décision : le dossier des rapports ou celui des cas "
                                             "de test refuse l'écriture. Rien n'a changé."})
        self._json(200, {**reponse, "chasse": self._chasse_pour_la_page(chasse, cas), "a_decider": self.server.bugs_a_decider()[1]})

    def _scenario_du_rejeu(self, passage: batrang.Passage, source: TestCase, chemin: Path) -> list[dict]:
        """Démo sans IA : le scénario enregistré pour cette variante, si la démo est encore celle de la chasse."""
        code = case_code(source.title)
        fichier = chemin.parent / DEMO_BATRANG.format(code=code) if code else None
        try:
            reponse, scenarios = batrang.lire_demo(fichier) if fichier is not None and fichier.is_file() else ("", [])
            variantes = batrang.lire_variantes(reponse, source, batrang.MAX_VARIANTES)[0] if reponse else []
        except ValueError:
            variantes, scenarios = [], []
        rang = passage.numero - 1
        # Même numéro, même variante, un scénario par variante : sinon le rejeu jouerait le scénario d'une autre
        if len(variantes) != len(scenarios) or not 0 <= rang < len(variantes) or variantes[rang] != passage.variante:
            raise ValueError("Le scénario de cette démo n'est plus là : cette variante ne peut pas être rejouée sans IA.")
        return scenarios[rang]

    def _batrang_replay(self):
        """« Rejouer » : la variante d'un bug à confirmer est rejouée seule, fenêtre visible, pour que le testeur voie le
        défaut. Le résultat est noté dans la chasse d'origine ; il ne décide de rien."""
        if self.server.essai_en_cours():
            self._vider()
            return self._json(409, {"error": self.server.occupe()})
        try:
            body = self._body()
            current = self.server.missions.current
            if current is not None and not current.finished:
                raise MissionBusy("Une mission est déjà en cours : attendez sa fin ou arrêtez-la.")
            chasse = batrang.charger(self._dossier_de_chasse(body.get("chasse")))
            passage = batrang.bug_a_decider(chasse, body.get("numero"))
            source, chemin = self._source(chasse, self._cas_du_testeur())
            variante = batrang.relire(passage.variante, source)  # le texte vient du disque : il repasse le contrôle du terrain
            options = self._options({**body, "headed": body.get("headed", True)})  # sans précision : la fenêtre est montrée
            if chasse.demo:
                provider = ScriptedProvider(self._scenario_du_rejeu(passage, source, chemin))
            else:
                name = str(body.get("provider") or "gemini")
                if name == "scripted":
                    raise ValueError("Cette chasse a été jouée avec un modèle : choisissez Gemini ou Claude pour rejouer la variante.")
                provider = self._provider_from(name, None)
            mission = self.server.missions.start_chasse(source, [variante], [provider], options, [], [passage.numero],
                                                        rejeu_de={"chasse": chasse.dossier.name, "variante": passage.numero})
        except MissionBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, ProviderError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, {"id": mission.id, "events": f"/api/missions/{mission.id}/events", "variantes": 1,
                         "say": narration.batrang_replay_start_speech(passage.numero, chasse.cas, options.headed)})

    def _batrang_file(self, folder: str, name: str):
        """Un fichier d'une chasse : sa page, et les rapports, fiches et captures de ses variantes. Rien d'autre."""
        root = (self.server.missions.reports_dir / batrang.DOSSIER).resolve()
        path = (root / folder / name).resolve()
        if not self._servable(path, root, pages=(*PAGES, batrang.PAGE)):
            return self._json(404, {"error": "Fichier introuvable."})
        self._send_file(path, MISSION_FILE_TYPES[path.suffix], politique=CSP_RAPPORT)

    def _case_from(self, body: dict) -> tuple[TestCase, Path | None]:
        if body.get("case"):
            case, path = load_case(self.server.cases_dir, str(body["case"]))
            return case, scenario_for(path, case)
        if body.get("markdown"):
            return parse_test_case(str(body["markdown"])), None
        raise ValueError("Choisissez un cas de test ou écrivez-en un.")

    @staticmethod
    def _provider_from(name: str, scenario: Path | None):
        if name == "scripted":
            if scenario is None:
                raise ValueError("La démo sans IA n'existe que pour les cas qui ont un scénario enregistré, comme CT-00.")
            return ScriptedProvider.from_file(scenario)
        if name not in ("gemini", "claude"):
            raise ValueError(f"Moteur inconnu : {name}")
        return make_provider(name)

    def _stop_mission(self, mission_id: str):
        mission = self.server.missions.missions.get(mission_id)
        if mission is None:
            return self._json(404, {"error": "Mission inconnue."})
        mission.stop_event.set()
        if mission.serie is not None:  # relance des tests en échec : les missions suivantes ne partent pas
            mission.serie.stop.set()
        self._json(202, {"stopping": not mission.finished})

    def _events(self, mission_id: str):
        """Flux Server-Sent Events : chaque événement de la mission, dès qu'il arrive."""
        mission = self.server.missions.missions.get(mission_id)
        if mission is None:
            return self._json(404, {"error": "Mission inconnue."})
        last = self.headers.get("Last-Event-ID", "")
        index = int(last) + 1 if last.isdigit() else 0  # reprise après une reconnexion
        if mission.finished and index >= len(mission.events):
            self.send_response(204)  # rien de plus : le navigateur arrête de se reconnecter
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while True:
                events, finished = mission.events_after(index, timeout=15)
                for event in events:
                    data = json.dumps(event, ensure_ascii=False)
                    self.wfile.write(f"id: {event['id']}\nevent: {event['type']}\ndata: {data}\n\n".encode())
                index += len(events)
                if not events and not finished:
                    self.wfile.write(b": en attente\n\n")  # garde la connexion ouverte
                self.wfile.flush()
                if finished and index >= len(mission.events):
                    return
        except ConnectionError:  # sous Windows, c'est ConnectionAbortedError (WinError 10053)
            return  # la page a été fermée

    @staticmethod
    def _servable(path: Path | None, root: Path | None, pages: tuple[str, ...] = PAGES) -> bool:
        """Un fichier produit par l'agent, dans le dossier de l'exécution : rapport, captures, tests, collection Postman."""
        if path is None or root is None or not path.is_relative_to(root) or path.suffix not in MISSION_FILE_TYPES:
            return False
        if path.suffix == ".json" and not path.name.endswith(POSTMAN_FILES):
            return False
        if path.suffix == ".html" and path.name not in pages:  # un fichier joint par un test n'est pas une page d'Alfred
            return False
        return path.is_file()

    def _mission_file(self, mission_id: str, relative: str):
        mission = self.server.missions.missions.get(mission_id)
        root = mission.out_dir.resolve() if mission else None
        path = (root / relative).resolve() if root else None
        if not self._servable(path, root):
            return self._json(404, {"error": "Fichier introuvable."})
        self._send_file(path, MISSION_FILE_TYPES[path.suffix], politique=CSP_RAPPORT)

    def _report_file(self, folder: str, name: str):
        """Un fichier d'une exécution passée, sans jamais sortir du dossier des rapports."""
        root = self.server.missions.reports_dir.resolve()
        path = (root / folder / name).resolve()
        if not self._servable(path, root):
            return self._json(404, {"error": "Fichier introuvable."})
        self._send_file(path, MISSION_FILE_TYPES[path.suffix], politique=CSP_RAPPORT)

    # --- Point pour le chef de projet ----------------------------------------------

    def _synthese(self):
        """Le point de recette, calculé à la demande et sans IA à partir des résultats, puis écrit avec les rapports.

        « dossier » : un dossier de cas (sans sortir de cas_de_test/), pour voir aussi les cas pas encore joués ;
        « depuis » : le premier jour de la période (AAAA-MM-JJ), sinon le dernier jour de tests ; « titre » : la recette.
        """
        try:
            body = self._body()
            try:
                depuis = date.fromisoformat(str(body["depuis"])) if body.get("depuis") else None
            except ValueError:
                raise ValueError("La date doit être au format AAAA-MM-JJ, par exemple 2026-12-22.") from None
            prevus = None
            if body.get("dossier"):
                racine = self.server.cases_dir.resolve()
                dossier = (racine / str(body["dossier"])).resolve()
                if not dossier.is_relative_to(racine) or not dossier.is_dir():
                    raise ValueError("Dossier de cas inconnu.")
                prevus = synthese.cas_du_dossier(dossier)
                if not prevus:
                    raise ValueError("Aucun cas de test dans ce dossier.")
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        rapports = self.server.missions.reports_dir
        bilan = synthese.synthetiser(lire_executions(rapports, code_obligatoire=False), depuis=depuis, prevus=prevus)
        point = {"niveau": bilan.niveau, "libelle": synthese.FEUX[bilan.niveau][0], "phrase": bilan.phrase,
                 "reserves": bilan.reserves, "periode": synthese.periode(bilan), "cas": len(bilan.lignes),
                 "chiffres": [{"libelle": libelle, "nombre": nombre} for libelle, nombre, *_ in synthese.chiffres(bilan)],
                 "questions": []}  # ce que le PO doit trancher
        if bilan.niveau != synthese.AUCUN:
            point["questions"] = synthese.questions(bilan.lignes)
            titre = str(body.get("titre") or "").strip()[:120]
            try:
                synthese.ecrire(bilan, rapports / synthese.SORTIE, rapports=rapports, titre=titre)
                point_po.ecrire(bilan, rapports / point_po.SORTIE, rapports=rapports, titre=titre)
                (rapports / point_po.PDF).unlink(missing_ok=True)  # le PDF du point précédent ne part pas avec celui-ci
            except OSError as exc:
                return self._json(500, {"error": f"Impossible d'écrire la page ({exc})."})
            point["fichiers"] = {"page": "/rapports/synthese.html", "texte": "/rapports/synthese.md",
                                 "message": "/rapports/synthese.txt",  # message : le point à coller dans un mail
                                 "po": f"/rapports/{point_po.SORTIE}"}  # le point pour le PO, en page
        self._json(200, point)

    def _synthese_pdf(self):
        """Le point pour le PO en PDF, à joindre à un mail : la page déjà préparée, imprimée par un navigateur sans fenêtre."""
        self._vider()
        rapports = self.server.missions.reports_dir
        if not (rapports / point_po.SORTIE).is_file():
            return self._json(409, {"error": "Préparez d'abord le point : le PDF est fait à partir de lui."})
        if not self._prendre(self.server.impression):
            return self._json(409, {"error": "Je prépare déjà le PDF : un instant."})
        try:
            point_po.pdf(rapports / point_po.SORTIE, rapports / point_po.PDF)
        except Exception as exc:  # navigateur absent, impression impossible, disque plein : Alfred le dit et continue
            ligne = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
            return self._json(502, {"error": f"Le navigateur n'a pas pu écrire le PDF : {ligne}"})
        finally:
            self._rendre()
        self._json(200, {"pdf": f"/rapports/{point_po.PDF}", "nom": point_po.PDF})

    # --- Cas de test -------------------------------------------------------------

    def _save_case(self):
        try:
            text = str(self._body().get("markdown", "")).strip()
            case = parse_test_case(text)
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        code = case_code(case.title)
        name = f"{code}_{slugify(case.title[len(code):])}.md" if code else f"{case.slug}.md"
        path = self.server.cases_dir / name
        if path.exists():
            return self._json(409, {"error": f"Le fichier {name} existe déjà dans cas_de_test : changez le titre."})
        path.write_text(text + "\n", encoding="utf-8")
        self._json(201, {"id": name})

    # --- Propositions : user stories et cas de test -----------------------------------

    def _propose(self, handler):
        """Une proposition à la fois, et jamais pendant une mission : chacune demande une requête au modèle."""
        current = self.server.missions.current
        if current is not None and not current.finished:
            return self._json(409, {"error": "Une mission est en cours : attendez sa fin pour demander des propositions."})
        if not self._prendre(self.server.proposing):
            return self._json(409, {"error": "Je prépare déjà des propositions : un instant."})
        try:
            body = self._body()
            url = str(body.get("url") or "").strip()
            if not re.fullmatch(r"https?://[^\s/?#]+\S*", url, flags=re.IGNORECASE):
                raise AnalysisError("L'adresse du site doit commencer par http:// ou https://.")
            return handler(body, url)
        except (AnalysisError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        except ProviderError as exc:
            return self._json(502, {"error": f"Le modèle n'a pas pu répondre : {exc}"})
        except ValueError as exc:  # réponse du modèle inutilisable, ou demande invalide
            return self._json(502 if getattr(exc, "du_modele", False) else 400, {"error": str(exc)})
        except PlaywrightError as exc:
            first_line = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
            return self._json(502, {"error": f"Le navigateur n'a pas pu analyser le site : {first_line}"})
        finally:
            self._rendre()

    def _proposal_provider(self, body: dict, url: str, kind: str, story: str = ""):
        """Gemini, Claude, ou les réponses enregistrées de la démo sans IA (site de démo local seulement)."""
        name = body.get("provider", "gemini")
        if name != "scripted":
            return self._provider_from(name, None)
        address = urlsplit(url)
        if address.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("La démo sans IA des propositions ne fonctionne qu'avec le site de démo local "
                             f"({DEMO_ORIGIN}). Pour un autre site, choisissez Gemini ou Claude.")
        demo = json.loads((self.server.cases_dir / "demo" / DEMO_PROPOSALS).read_text(encoding="utf-8"))
        answer = demo["stories"] if kind == "stories" else demo["cas"].get(story) or next(iter(demo["cas"].values()))
        raw = json.dumps(answer, ensure_ascii=False).replace(DEMO_ORIGIN, f"{address.scheme}://{address.netloc}")
        return ScriptedProvider([{"raw": raw}])

    @staticmethod
    def _from_model(call):
        """Une réponse du modèle mal formée donne une erreur 502, pas 400 : la demande, elle, était valide."""
        try:
            return call()
        except ValueError as exc:
            error = ValueError(f"La réponse du modèle est inutilisable ({exc}). Réessayez.")
            error.du_modele = True
            raise error from exc

    def _stories(self, body: dict, url: str):
        try:
            provider = self._proposal_provider(body, url, "stories")
        except OSError:
            raise ValueError("Les réponses de la démo sans IA sont introuvables (cas_de_test/demo).") from None
        username = str(body.get("identifiant") or "").strip() or None
        password = str(body.get("mot_de_passe") or "") or None  # sert à la connexion ; gardé seulement si « garder » est vrai
        # Oracle regarde chaque page, sauf interdiction (application confidentielle) : aucune capture n'est alors prise.
        # La démo sans IA n'a pas de modèle pour regarder.
        regarde = body.get("oracle", True) is not False and getattr(provider, "name", "") != "scripted"
        analysis = analyse_site(url, username, password, capture=regarde)
        if regarde:  # une requête par page ; ses constats rejoignent le relevé, en texte
            oracle.regarder_les_pages(analysis, provider)
        self.server.last_analysis = analysis
        # Le modèle qui rédige reçoit le relevé en texte : aucune image ne part avec cette demande
        stories = self._from_model(lambda: propose_stories(analysis, provider))
        # Gardé seulement si le testeur l'a demandé (« Garder ce mot de passe »), et la réponse le dit
        acces = self._garder_le_mot_de_passe(url, password, analysis.logged_in) if body.get("garder") is True and password else ""
        password = None
        self._json(200, {"analyse": analysis.to_dict(), "stories": [story.to_dict() for story in stories], "acces": acces,
                         "say": narration.stories_speech(analysis, len(stories))})

    def _garder_le_mot_de_passe(self, url: str, password: str, connecte: bool) -> str:
        """Le mot de passe donné pour l'analyse devient le secret du site, celui que ses cas demandent
        ({secret:MOT_DE_PASSE_SITE}) : le testeur ne le retape pas. Seulement si la connexion a réussi, sinon il
        ferait échouer tous les tests du site. Renvoie ce qui a été fait, en une phrase, sans jamais la valeur."""
        if not connecte:
            return "La connexion avec ce compte n'a pas abouti pendant l'analyse : le mot de passe n'a pas été gardé."
        try:
            variable = coffre.enregistrer(blancs.secret_du_site(url), password, self.server.env_path)
        except (ValueError, OSError) as exc:
            return f"Le mot de passe n'a pas été gardé : {exc}"
        return f"Mot de passe gardé pour les tests de ce site, dans le fichier .env de cet ordinateur ({variable})."

    def _capture_analysee(self, numero: int):
        """Ce qui est parti à l'IA reste vérifiable : la capture exacte qu'Oracle a reçue pour la page n de la dernière analyse."""
        analysis = self.server.last_analysis
        pages = analysis.pages if analysis is not None else []
        capture = pages[numero - 1].capture if 1 <= numero <= len(pages) else None
        if capture is None:
            return self._json(404, {"error": "Aucune capture pour cette page."})
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(capture)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(capture)

    def _cases(self, body: dict, url: str):
        story = body.get("story")
        if isinstance(story, dict):  # une user story proposée par Alfred : relue comme à son arrivée
            parsed = story_from_dict(story)
            title, text, criteres = parsed.title, story_text(parsed), criteres_de(parsed)
        else:
            # Les retours à la ligne restent : ils séparent les critères d'acceptation que le testeur a écrits
            lignes = (" ".join(ligne.split()) for ligne in str(body.get("texte") or "").splitlines())
            text = "\n".join(ligne for ligne in lignes if ligne)
            if len(text) < 15:
                raise ValueError("Écrivez la user story, par exemple : En tant que client, je veux trier les produits "
                                 "par prix, afin de trouver le moins cher.")
            title, criteres = "", criteres_du_texte(text)
        # Seulement les critères qui n'ont pas encore de cas : le bouton de la page, après une première réponse incomplète
        seulement = body.get("criteres") if body.get("criteres") is not None else []
        if not isinstance(seulement, list) or any(isinstance(numero, bool) or not isinstance(numero, int)
                                                  or not 1 <= numero <= len(criteres) for numero in seulement):
            raise ValueError("Ces critères d'acceptation n'existent pas dans la user story.")
        try:
            provider = self._proposal_provider(body, url, "cas", title)
        except OSError:
            raise ValueError("Les réponses de la démo sans IA sont introuvables (cas_de_test/demo).") from None
        last = self.server.last_analysis
        site = last.to_prompt() if last is not None and urlsplit(last.url).netloc == urlsplit(url).netloc else ""
        cases = self._from_model(lambda: propose_cases(text, url, provider, site, criteres, seulement))
        manquent = sans_cas(criteres, cases, seulement)  # None : l'IA n'a pas dit ce que ses cas vérifient
        self._json(200, {"cas": [case.to_dict() for case in cases], "criteres": criteres, "sans_cas": manquent,
                         "say": narration.cases_speech(len(cases), title, [criteres[numero - 1] for numero in manquent or []])})

    def _save_proposals(self):
        """Enregistre ce que le testeur a gardé. Tout est relu à nouveau : la page ne fait jamais foi."""
        try:
            body = self._body()
            url = str(body.get("url") or "").strip()
            if not re.fullmatch(r"https?://[^\s/?#]+\S*", url, flags=re.IGNORECASE):
                raise ValueError("L'adresse du site doit commencer par http:// ou https://.")
            stories: list[UserStory] = [story_from_dict(item) for item in (body.get("stories") or [])[:MAX_SAVED]]
            cases = [case_from_dict(item) for item in (body.get("cas") or [])[:MAX_SAVED]]
            if not stories and not cases:
                raise ValueError("Cochez au moins une proposition à enregistrer.")
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        selection = json.dumps([url, (body.get("stories") or [])[:MAX_SAVED], (body.get("cas") or [])[:MAX_SAVED]],
                               sort_keys=True, ensure_ascii=False)
        empreinte = hashlib.sha256(selection.encode("utf-8")).hexdigest()
        with self.server.enregistrement:
            deja = self.server.derniere_selection
            if deja and deja[0] == empreinte and all((self.server.cases_dir / name).is_file() for name in deja[1]["files"]):
                return self._json(200, deja[1])  # la même sélection, déjà écrite : rien de plus dans le dossier
            paths = save_stories(stories, url, self.server.cases_dir) + save_cases(cases, url, self.server.cases_dir)
            ids = [path.relative_to(self.server.cases_dir).as_posix() for path in paths]
            first = ids[0] + ("#1" if ids[0].endswith(".feature") else "")
            reponse = {"files": ids, "first": first, "say": narration.saved_speech(len(stories), len(cases))}
            self.server.derniere_selection = (empreinte, reponse)
        self._json(201, reponse)

    # --- Conversation libre ---------------------------------------------------------

    def _conversation_provider(self, wanted: str):
        """Le moteur choisi s'il est prêt, sinon l'autre : la démo sans IA ne sait pas converser."""
        ready = providers_status()
        for name in dict.fromkeys([wanted, "gemini", "claude"]):
            if name in ("gemini", "claude") and ready[name]["ready"]:
                return self._provider_from(name, None)
        return None

    def _converse(self):
        if not self._prendre(self.server.talking):
            return self._json(409, {"error": "Je vous réponds déjà : un instant, s'il vous plaît."})
        try:
            body = self._body()
            text = " ".join(str(body.get("texte") or "").split())[:MAX_TEXT]
            if not text:
                return self._json(400, {"error": "Je n'ai rien entendu."})
            provider = self._conversation_provider(str(body.get("provider") or ""))
            pages = documentation.question_pages(text)
            if provider is None and pages:  # sans clé, une question sur un outil reçoit au moins les bonnes pages
                return self._json(200, {"reponse": "Pour vous répondre, il me faudrait une clé Gemini ou Claude. Voici déjà "
                                                   "les pages de la documentation officielle qui en parlent.",
                                        "action": {"type": "aucune"}, "sources": documentation.links(pages)})
            if provider is None:
                return self._json(503, {"error": "Je n'ai pas compris cette phrase, et pour une conversation libre il me "
                                                 "faut une clé Gemini ou Claude dans le fichier .env. Sans clé, dites par "
                                                 "exemple : lance la démo, ou lance le cas 1."})
            cases = list_cases(self.server.cases_dir, self.server.memory)
            selection = next((case for case in cases if case["id"] == body.get("selection")), None)
            current = self.server.missions.current
            mission = None
            if current is not None and not current.finished:
                done = sum(1 for event in current.events if event["type"] == "step")
                mission = f"{current.case.title} ({done} étape{'s' if done > 1 else ''} réalisée{'s' if done > 1 else ''})"
            files = [str(name) for name in body.get("fichiers") or [] if str(name) in ("rapport", "anomalie", "pytest",
                                                                                        "robot", "gherkin", "robot_bdd",
                                                                                        "postman")]
            history = body.get("historique") if isinstance(body.get("historique"), list) else []
            results = read_results(self.server.missions.reports_dir, limit=100)  # pour retrouver un ancien rapport
            context = build_context(cases, results[:12], selection, mission, maitre.nom_du_maitre(), files)
            reply = self._from_model(lambda: converse(provider, text, history, context, cases, self.server.cases_dir,
                                                      default_url(cases, selection), secrets_of([c["text"] for c in cases]),
                                                      results))
        except ProviderError as exc:
            return self._json(502, {"error": f"Je ne peux pas consulter l'IA pour l'instant : {exc}"})
        except ValueError as exc:
            return self._json(502 if getattr(exc, "du_modele", False) else 400, {"error": str(exc)})
        finally:
            self._rendre()
        self._json(200, reply)

    # --- Maître -------------------------------------------------------------------

    def _save_master(self):
        try:
            nom = maitre.enregistrer(self._body().get("nom", ""), self.server.env_path)
        except (ValueError, TypeError, OSError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(200, {"nom": nom, "salutation": maitre.salutation(nom), "identite": maitre.identite(nom)})

    # --- Modèle de chaque moteur ------------------------------------------------------

    def _save_model(self):
        try:
            body = self._body()
            modele = modeles.enregistrer(body.get("moteur", ""), body.get("modele", ""), self.server.env_path,
                                         str(body.get("role") or "pilote"))
        except (ValueError, TypeError, OSError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(200, {"modele": modele, "providers": providers_status()})

    # --- Secrets déclarés dans les cas ({secret:NOM}) ----------------------------------------------------

    def _save_secret(self):
        """Le testeur donne sa valeur à un secret depuis la page. Elle va dans le .env et n'est jamais renvoyée."""
        try:
            body = self._body()
            variable = coffre.enregistrer(body.get("nom", ""), body.get("valeur"), self.server.env_path)
        except (ValueError, TypeError, OSError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(200, {"variable": variable})

    # --- Smoke test et test de tension ------------------------------------------------------------------

    def _start_smoke(self):
        try:
            body = self._body()
            occupe = self.server.occupe()
            if occupe:
                return self._json(409, {"error": occupe})
            job = self.server.smoke.start(str(body.get("url") or ""), body.get("max_pages", 25),
                                          self._identifiants(body),
                                          str(body.get("squash_projet") or "") or None, bool(body.get("fenetre")))
        except SmokeBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, job.resume())

    @staticmethod
    def _identifiants(body: dict) -> str | None:
        identifiant = str(body.get("identifiant") or "").strip()
        mot_de_passe = str(body.get("mot_de_passe") or "")
        if bool(identifiant) != bool(mot_de_passe):
            raise ValueError("Indiquez l'identifiant et le mot de passe de test, ou aucun des deux.")
        return f"{identifiant}:{mot_de_passe}" if identifiant else None

    def _start_tension(self):
        try:
            body = self._body()
            occupe = self.server.occupe()
            if occupe:
                return self._json(409, {"error": occupe})
            pages = [ligne.strip() for ligne in str(body.get("pages") or "").splitlines() if ligne.strip()]
            job = self.server.tension.start(str(body.get("url") or ""), body.get("utilisateurs", 100),
                                            body.get("duree", 15), pages or None, self._identifiants(body),
                                            str(body.get("autorise_par") or "") or None)
        except SmokeBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, job.resume())

    def _start_audit(self):
        try:
            body = self._body()
            occupe = self.server.occupe()
            if occupe:
                return self._json(409, {"error": occupe})
            controles = body.get("controles")
            if controles is not None and not isinstance(controles, list):
                raise ValueError("Liste de contrôles attendue.")
            pages = [ligne.strip() for ligne in str(body.get("pages") or "").splitlines() if ligne.strip()]
            job = self.server.audit.start(str(body.get("url") or ""), [str(x) for x in controles] if controles is not None else None,
                                          body.get("max_pages", 5), pages or None, self._identifiants(body),
                                          str(body.get("reference") or "") or None, bool(body.get("fenetre")))
        except SmokeBusy as exc:
            return self._json(409, {"error": str(exc)})
        except (ValueError, TypeError, OSError) as exc:
            return self._json(400, {"error": str(exc)})
        self._json(201, job.resume())

    def _smoke_status(self, job_id: str, tests: SmokeManager | None = None):
        job = (tests or self.server.smoke).jobs.get(job_id)
        if job is None:
            return self._json(404, {"error": "Test inconnu."})
        self._json(200, job.resume())

    def _stop_smoke(self, job_id: str, tests: SmokeManager | None = None):
        self._vider()
        job = (tests or self.server.smoke).jobs.get(job_id)
        if job is None:
            return self._json(404, {"error": "Test inconnu."})
        job.arret.set()
        self._json(202, {"arret": True})

    def _smoke_file(self, job_id: str, relatif: str, tests: SmokeManager | None = None):
        chemin = (tests or self.server.smoke).fichier(job_id, relatif)
        if chemin is None:
            return self._json(404, {"error": "Fichier introuvable."})
        self._send_file(chemin, SMOKE_TYPES[chemin.suffix], telechargement=chemin.suffix == ".xlsx")

    # --- Réponses ----------------------------------------------------------------

    def _send_file(self, path: Path, content_type: str, cache: bool = False, telechargement: bool = False,
                   politique: str = CSP):
        try:
            data = path.read_bytes()
        except OSError:
            return self._json(404, {"error": "Fichier introuvable."})
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if telechargement:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", politique)
            self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def _prendre(self, verrou) -> bool:
        """Prend un verrou pour cette demande, sans attendre : une conversation à la fois, une proposition à la fois."""
        if not verrou.acquire(blocking=False):
            return False
        self._tenu = verrou
        return True

    def _rendre(self) -> None:
        """Rend le verrou de cette demande, une seule fois."""
        tenu, self._tenu = self._tenu, None
        if tenu is not None:
            tenu.release()

    def _json(self, status: int, payload: dict):
        # Le verrou est rendu avant l'envoi : sinon la demande suivante, partie dès la réponse reçue, serait refusée à tort
        self._rendre()
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)
