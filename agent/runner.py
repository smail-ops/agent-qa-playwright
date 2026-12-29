"""La boucle de l'agent : observer la page, demander une action au modèle, l'exécuter.

    navigateur (Playwright)  --- état de la page --->  modèle (Gemini ou Claude)
    navigateur (Playwright)  <--- action en JSON ----  modèle (Gemini ou Claude)

On recommence jusqu'à ce que le modèle termine le test (finish), ou qu'une
limite soit atteinte (nombre d'actions, erreurs à la suite).

Si le parcours de ce cas de test est déjà en mémoire (voir memoire.py), il est
d'abord rejoué sans le modèle. Le modèle ne prend la main que si le site a
changé (auto-réparation).

Un bandeau de cookies qui couvre la page est accepté par le programme, sans le
modèle, avant qu'il ne regarde la page (voir cookies.py).

« {unique} » dans le cas de test devient une valeur propre à l'exécution, que
le modèle lit comme une donnée de test ordinaire (voir donnees.py).

Une interface (Alfred) peut suivre l'exécution en direct grâce à on_event,
et demander l'arrêt grâce à stop_event.
"""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from . import blancs, cookies, site
from .actions import Action, parse_action
from .bornes import Bornes
from .coffre import Coffre, repere_sans_valeur
from .browser import (DATA_DIR, ActionResult, Observation, execute, observe, open_closed_shadows, step_screenshot, vision_screenshot,
                      watch_clicks)
from .donnees import contient, remplacer, remplacer_action, valeur_unique
from .memoire import Memory, replay_action
from . import couverture
from . import oracle as _oracle  # l'agent a un réglage « oracle » : le module porte un autre nom ici
from .prompts import build_user_message, system_prompt
from .providers import Provider, ProviderError, RateLimitError, RefusalError
from .testcase import Attendu, TestCase, resultats_attendus


@dataclass
class Step:
    """Une étape du test, telle qu'elle apparaîtra dans le rapport."""

    number: int
    action: Action | None  # None si la réponse du modèle était illisible
    result: ActionResult
    screenshot: str | None = None  # chemin relatif au dossier du rapport
    raw: str = ""  # réponse brute du modèle, utile pour comprendre une erreur
    source: str = ""  # « memoire » : rejouée depuis la mémoire ; « programme » : faite sans le modèle (bandeau de cookies)
    # Où le temps est parti, en secondes : la frise du rapport (report_html.py)
    debut_s: float = 0.0  # début de l'étape, depuis le début de l'exécution
    observation_s: float = 0.0  # lecture de la page, avant de demander au modèle
    ia_s: float = 0.0  # attente de la réponse du modèle (0 : mémoire, ou étape faite par le programme)
    action_s: float = 0.0  # l'action dans le navigateur, capture comprise
    vu: str | None = None  # vérification visuelle : la capture qu'Oracle a reçue, données personnelles cachées


@dataclass
class RunResult:
    """Bilan complet d'une exécution."""

    case: TestCase
    provider: str
    model: str
    status: str  # PASS, FAIL ou BLOQUE
    summary: str
    steps: list[Step]
    started_at: datetime
    duration_s: float
    out_dir: Path
    report_path: Path | None = None
    html_path: Path | None = None  # le même rapport en page web, pour un lecteur qui ne code pas (report_html.py)
    script_path: Path | None = None  # test pytest-playwright généré
    robot_path: Path | None = None  # test Robot Framework / SeleniumLibrary généré
    feature_path: Path | None = None  # scénario Gherkin (.feature) généré
    bdd_path: Path | None = None  # le même scénario Gherkin, exécutable avec Robot Framework
    model_calls: int = 0  # réponses demandées au modèle (0 si tout a été rejoué depuis la mémoire)
    memory_replayed: int = 0  # étapes rejouées depuis la mémoire
    healed_at: int | None = None  # étape où le parcours mémorisé ne fonctionnait plus et où le modèle a pris le relais
    # Le parcours mémorisé fonctionnait, mais ne prouvait pas tous les résultats attendus : le modèle l'a complété
    # (à partir de l'étape healed_at). Le site n'a pas changé.
    incomplet: bool = False
    memory_saved: bool = False  # parcours réussi enregistré (ou mis à jour) dans la mémoire
    final_page: Observation | None = None  # état de la page à la fin d'un test non réussi, pour l'analyse de l'échec
    browser: str = ""  # navigateur utilisé, repris dans la fiche d'anomalie
    anomaly_path: Path | None = None  # fiche d'anomalie (test en échec ou bloqué)
    anomaly_html_path: Path | None = None  # la même fiche en page, à lire dans Alfred ou dans un navigateur
    diagnosis: dict | None = None  # analyse de l'échec par le modèle : nature, gravité, explication
    closed_shadow: bool = False  # la page avait des composants web fermés, ouverts pour le test
    coffre: Coffre | None = None  # mots de passe du cas : les étapes ne gardent que leur repère
    secrets: dict | None = None  # repère -> variable du fichier .env, pour les tests générés
    unique: str | None = None  # valeur de {unique} pour cette exécution (voir donnees.py)
    # quota_jour, quota, modele, refus, arret, session, secret, blancs, repere ou site : l'exécution n'a pas pu conclure
    interruption: str | None = None
    navigateur: str = "chromium"  # chromium, firefox ou webkit
    appareil: str | None = None  # téléphone ou tablette émulé, par exemple « iPhone 15 »
    langue: str = ""  # la langue demandée au site (« fr-FR ») : vide pour une exécution qui ne l'a pas notée
    session_saved: Path | None = None  # fichier de la session enregistrée (ligne « Enregistrer la session »)
    ads_blocked: int = 0  # requêtes de régies publicitaires bloquées (une publicité plein écran couvrirait la page)
    conclusion: dict | None = None  # temps de la dernière réponse du modèle (finish) : debut_s, observation_s, ia_s
    api_calls: list | None = None  # appels d'API faits par la page (fetch, XMLHttpRequest), voir postman.py
    postman_path: Path | None = None  # collection Postman de ces appels
    postman_env_path: Path | None = None  # son environnement ({{baseUrl}}, variables secrètes vides)
    regards: list | None = None  # numéros des étapes où Oracle a regardé l'écran : une capture est partie à l'IA
    oracle: str = ""  # le modèle qui a regardé, par exemple « claude (claude-sonnet-5-6) »
    solutions: list | None = None  # ce qui a été réglé avant ce test : session enregistrée d'abord, solution appliquée
    # interruption « modele » : cle, credit, modele_inconnu, reseau, delai, surcharge ou autre ;
    # interruption « site » (le site ne s'est pas ouvert, voir site.py) : refus, nom, hors_ligne, delai, certificat, https ou autre
    panne: str | None = None
    reglages: dict | None = None  # avec quoi le test a été lancé : max_steps, pause_s, headed, use_memory, oracle
    proposees: list | None = None  # solutions proposées après un blocage ou un échec (solutions.py)
    # Les résultats attendus tels que l'agent les a lus (mots de passe remplacés par leur repère, {unique} par sa valeur) :
    # ce que le verdict devait prouver. couverture.bilan(run.attendus, run.steps) dit où en est chacun.
    attendus: list | None = None
    texte_lu: str = ""  # le cas tel que l'agent l'a lu : il dit si un texte cherché en vain vient du cas ou a été deviné

    @property
    def checks(self) -> list[Step]:
        return [s for s in self.steps if s.result.check is not None]


def _a_prouver(ligne: couverture.Ligne) -> str:
    """« 2 (Le texte « Site local » s'affiche) ». Pour un résultat prouvé en partie, avec le texte qui manque."""
    court = ligne.attendu.court()
    return f"{court[:-1]} : il manque {couverture.cite_et(ligne.manque)})" if ligne.manque else court


def non_verifies(manque: list[couverture.Ligne]) -> str:
    """La conclusion d'un test que le modèle a déclaré réussi sans prouver chaque résultat attendu."""
    cites = " ; ".join(_a_prouver(ligne) for ligne in manque)
    if len(manque) == 1:
        return f"Résultat attendu non vérifié : {cites}. Le modèle a conclu PASS sans le prouver : test non concluant."
    return f"Résultats attendus non vérifiés : {cites}. Le modèle a conclu PASS sans les prouver : test non concluant."


def refus_de_conclure(manque: list[couverture.Ligne]) -> ActionResult:
    """Le modèle conclut PASS trop tôt. Le constat (quels résultats restent à prouver) va dans le rapport ;
    la consigne (comment les prouver) n'est lue que par le modèle."""
    cites = [f"le résultat {_a_prouver(manque[0])}"] + [f"le {_a_prouver(ligne)}" for ligne in manque[1:]]
    liste = cites[0] if len(cites) == 1 else f"{', '.join(cites[:-1])} et {cites[-1]}"
    return ActionResult(
        False, f"Conclusion PASS refusée : il reste à prouver {liste}.",
        conseil=(f"Vérifie-{'le' if len(manque) == 1 else 'les'} avant de conclure : pour un résultat sans texte entre "
                 "guillemets, ajoute \"resultat\": son numéro à ta vérification. Si l'un d'eux est faux, conclus FAIL ; "
                 "s'il est invérifiable, BLOQUE."))


REFUS_D_ECHEC = "Conclusion FAIL refusée : chaque résultat attendu est prouvé, et aucune de leurs vérifications n'a échoué."
PROUVER_L_ECHEC = ("Si un résultat attendu n'est pas obtenu, refais sa vérification : elle échouera, et l'échec sera prouvé. "
                   "Sinon, conclus PASS.")


def echec_contredit(summary: str) -> str:
    """La conclusion d'un test que le modèle déclare en échec alors que tout ce que le cas attend est prouvé."""
    debut = ("Test non concluant : l'IA conclut à un échec, alors que chaque résultat attendu est prouvé et qu'aucune de "
             "leurs vérifications n'a échoué. À trancher par le testeur.")
    return f"{debut} Ce que dit l'IA : {summary}" if summary.strip() else debut


def _hors_cas(etapes: list[int]) -> str:
    """Ce que le lecteur lit quand un « Réussi » contient une vérification fausse qui ne comptait pas."""
    if len(etapes) == 1:
        return (f"Une vérification qui ne porte sur aucun résultat attendu a échoué (étape {etapes[0]}) : "
                "elle ne compte pas dans le verdict.")
    numeros = ", ".join(str(numero) for numero in etapes[:-1]) + f" et {etapes[-1]}"
    return (f"Des vérifications qui ne portent sur aucun résultat attendu ont échoué (étapes {numeros}) : "
            "elles ne comptent pas dans le verdict.")


def final_status(declared: str, summary: str, steps: list[Step], attendus: list[Attendu] = (), cas: str = "") -> tuple[str, str]:
    """Le statut final s'appuie sur les vérifications réelles, pas seulement sur l'avis du modèle.

    attendus : les résultats attendus du cas. Un PASS demande une preuve pour chacun (couverture.py) : une vérification
    vraie mais sans rapport ne suffit plus. Un FAIL demande qu'un résultat attendu ait été trouvé faux : une
    vérification fausse sans rapport (un texte que le modèle a inventé) ne condamne plus le cas, et un FAIL conclu
    alors que tout est prouvé n'est pas un échec, mais un test à trancher.
    cas : le texte du cas, tel que le modèle l'a lu (couverture._devine).
    Un cas sans résultats attendus garde l'ancienne règle : toute vérification fausse est un échec.
    """
    attendus = list(attendus)
    checks = [s.result.check for s in steps if s.result.check is not None]
    lignes = couverture.bilan(attendus, steps, cas)
    if attendus:
        en_echec = any(ligne.etat == couverture.EN_ECHEC for ligne in lignes)
    else:
        en_echec = any(check is False for check in checks)
    if en_echec:
        if declared == "FAIL":
            return "FAIL", summary
        return "FAIL", f"Au moins une vérification a échoué. {summary}".strip()
    if declared == "FAIL" and lignes and all(ligne.etat == couverture.VERIFIE for ligne in lignes):
        return "BLOQUE", echec_contredit(summary)
    manque = [ligne for ligne in lignes if ligne.etat == couverture.NON_VERIFIE] if declared == "PASS" else []
    if manque:
        return "BLOQUE", non_verifies(manque)
    if declared == "PASS" and not checks:
        return "BLOQUE", "Le modèle a conclu PASS sans aucune vérification : test non concluant."
    if declared == "PASS":
        ignorees = couverture.hors_cas(attendus, steps, cas)
        if ignorees:  # le rapport montre une vérification en échec dans un test réussi : le lecteur sait pourquoi
            summary = f"{summary} {_hors_cas(ignorees)}".strip()
    visual = [s.result.by_ai for s in steps if s.result.check is not None]
    if declared == "PASS" and visual and all(visual):  # aucune mesure : seulement l'avis du modèle sur des captures
        return "PASS", f"PASS fondé uniquement sur l'avis visuel de l'IA, à confirmer. {summary}".strip()
    return declared, summary


def _lieu(page: Page, action: Action, observation: Observation | None) -> str:
    """L'adresse du document que l'action vise : le cadre (iframe) de son élément, sinon la page.

    Un cadre sans adresse à lui (srcdoc, about:blank) est écrit par le document qui le contient : c'est le sien.
    """
    frame = observation.frames.get(action.args.get("ref")) if observation is not None else None
    while frame is not None and frame.url in ("about:srcdoc", "about:blank") and frame.parent_frame is not None:
        frame = frame.parent_frame
    return frame.url if frame is not None else page.url


def interruption_of(exc: ProviderError) -> str:
    """Pourquoi le modèle n'a pas répondu : quota_jour (il revient demain), quota (dans quelques minutes), refus ou modele.

    no_free_quota (aucun quota gratuit pour ce modèle) compte comme quota_jour : attendre ne suffira pas.
    refus : le modèle a décliné la demande. Attendre ne changera rien non plus, mais un autre modèle peut répondre.
    """
    if isinstance(exc, RateLimitError):
        return "quota_jour" if exc.daily or exc.no_free_quota else "quota"
    return "refus" if isinstance(exc, RefusalError) else "modele"


STOPPED_SUMMARY = "Mission arrêtée à la demande de l'utilisateur."
REPERE_SANS_VALEUR = "Saisie refusée : « {repere} » est un repère, et ce cas ne donne aucune valeur à mettre à sa place."
SANS_VALEUR = ("Le cas ne donne pas la valeur à saisir : l'agent a voulu taper le repère « {repere} », que rien ne remplace. "
               "Écrivez la valeur dans l'étape, sous la forme {{secret:NOM}} pour un mot de passe, puis relancez.")
# Un PASS conclu trop tôt est refusé, et le modèle apprend quels résultats restent à prouver. Il a ce nombre de rappels :
# au-delà, le test n'est pas concluant.
MAX_REFUS_DE_CONCLURE = 2
MEMOIRE_INCOMPLETE = "le parcours en mémoire ne prouve pas tous les résultats attendus"
MEMORY_SUMMARY = "Parcours rejoué depuis la mémoire, sans appel au modèle."
REPLAY_PAUSE_S = 0.4  # pendant le rejeu, juste assez pour suivre les étapes à l'écran
DEFAULT_WAIT_S = 20.0  # pause quand l'API signale une limite sans dire combien de temps attendre
MAX_WAIT_S = 90.0  # au-delà, attendre ne sert à rien : l'agent s'arrête avec un message clair


class Agent:
    """Exécute un cas de test avec un fournisseur de modèle donné."""

    def __init__(
        self,
        provider: Provider,
        max_steps: int = 20,
        pause_s: float = 0.0,
        max_errors: int = 3,
        on_event: Callable[[str, dict], None] | None = None,
        stop_event: threading.Event | None = None,
        max_waits: int = 3,
        memory: Memory | None = None,
        accept_cookies: bool = True,
        oracle: bool = True,
    ):
        self.provider = provider
        self.max_steps = max_steps
        self.pause_s = pause_s
        self.max_errors = max_errors
        self.max_waits = max_waits  # pauses successives acceptées quand le quota par minute est atteint
        self.on_event = on_event  # appelée à chaque phase (observe, think, act) et à chaque étape
        self.stop_event = stop_event  # arrêt demandé depuis l'interface
        self.memory = memory  # parcours réussis, rejoués sans le modèle
        self.accept_cookies = accept_cookies  # bandeau de cookies accepté par le programme (sauf cas qui en parle)
        self._cookies_on = accept_cookies
        # Oracle, l'agent de vision : il regarde l'écran quand un résultat se vérifie à l'œil (False : aucune capture ne part)
        self.oracle = oracle
        self._oeil: Provider | None = None  # le modèle d'Oracle, choisi au premier regard
        self._regards: list[int] = []
        self.system_prompt = system_prompt(oracle)
        self.model_calls = 0
        self.page: Page | None = None  # onglet où agit l'agent : il change quand un clic ouvre un nouvel onglet
        self._closed_shadows = 0
        self.coffre = Coffre()  # mots de passe du cas de test en cours
        self.bornes = Bornes()  # sites du cas de test en cours : l'agent n'en sort pas (bornes.py)
        self._depart = time.monotonic()  # début de l'exécution en cours : les étapes notent leur temps depuis là
        self.unique: str | None = None  # valeur de {unique} pour l'exécution en cours
        self.blocked: str | None = None  # raison connue avant de commencer (session absente) : BLOQUÉ dès l'ouverture
        self._sans_valeur = ""  # le repère que la dernière saisie voulait taper, et que rien ne remplace
        self.interruption: str | None = None
        self.panne: str | None = None
        self.case: TestCase | None = None  # le cas en cours, avec la valeur de {unique} de cette exécution
        self.attendus: list[Attendu] = []  # ce que le verdict doit prouver, et le cas tel que le modèle le lit
        self.texte_lu = ""

    def _emit(self, kind: str, **data) -> None:
        if self.on_event is not None:
            self.on_event(kind, data)

    def _add(self, steps: list[Step], step: Step) -> Step:
        steps.append(step)
        self._emit("step", step=step)
        return step

    def _stop_requested(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    def _sleep(self, seconds: float) -> None:
        if self.stop_event is not None:
            self.stop_event.wait(seconds)  # un arrêt demandé interrompt l'attente
        else:
            time.sleep(seconds)

    def _pause(self) -> None:
        self._sleep(self.pause_s)

    def _ask_model(self, user_message: str, observation: Observation) -> str:
        """Interroge le modèle. Quota par minute atteint : patiente le temps indiqué par l'API, puis réessaie.

        Le quota du jour, lui, ne revient pas en quelques secondes : l'erreur remonte tout de suite.
        """
        waits = 0
        while True:
            try:
                raw = self.provider.next_action(self.system_prompt, user_message, observation)
                self.model_calls += 1
                return raw
            except RateLimitError as exc:
                delay = exc.retry_after if exc.retry_after is not None else DEFAULT_WAIT_S
                if exc.daily or exc.no_free_quota or waits >= self.max_waits or delay > MAX_WAIT_S:
                    raise
                waits += 1
                self._emit("wait", seconds=round(delay, 1), attempt=waits, max_attempts=self.max_waits)
                self._sleep(delay)
                if self._stop_requested():
                    raise

    def _observe(self, page: Page) -> Observation:
        observation = observe(page)
        self._closed_shadows = max(self._closed_shadows, observation.closed_shadows)
        return observation

    def _repere_sans_valeur(self, action: Action) -> str:
        """Le repère qu'une saisie laisserait tel quel dans la page : aucun mot de passe du cas ne le remplace."""
        texte = action.args.get("text") if action.name == "fill" else None
        if not isinstance(texte, str):
            return ""
        reste = self.coffre.reveal_action(action).args["text"]
        trous = blancs.trouver(reste)
        return repere_sans_valeur(reste) or (trous[0] if trous else "")

    def _refus_du_repere(self, repere: str) -> str:
        if not self.coffre.secrets:
            return REPERE_SANS_VALEUR.format(repere=repere)
        return f"Saisie refusée : « {repere} » n'est pas un repère de ce cas. Ses repères : {', '.join(self.coffre.secrets)}."

    def _do(self, page: Page, action: Action, observation: Observation | None, out_dir: Path, number: int, raw: str = "",
            source: str = "", temps: dict | None = None) -> Step:
        """temps : ce que l'étape a déjà pris avant l'action (debut_s, observation_s, ia_s), voir _temps."""
        debut = time.monotonic()
        # {unique} recopié tel quel (par le modèle, ou par la mémoire) : la valeur de cette exécution
        action = remplacer_action(action, self.unique)
        # L'étape garde le repère « [mot de passe] » ; seule l'action exécutée porte le vrai mot de passe
        action = self.coffre.hide_action(action)
        action = self._exiger_un_titre(action)
        self._emit("phase", phase="act", number=number, action=action, observation=observation)
        # Une adresse, une saisie ou un fichier joint hors des sites du cas : le programme refuse, quoi que le
        # modèle (ou la page qu'il lit) ait demandé
        refus = self.bornes.refus(action, _lieu(page, action, observation))
        # Un repère que rien ne remplace (« [mot de passe] » quand le cas n'en donne aucun, un blanc entre chevrons) :
        # le taper tel quel ferait échouer la connexion, et le verdict accuserait l'application
        self._sans_valeur = "" if refus else self._repere_sans_valeur(action)
        vu, regard_s = None, 0.0
        if refus:
            result = ActionResult(False, refus)
        elif self._sans_valeur:
            result = ActionResult(False, self._refus_du_repere(self._sans_valeur))
        elif action.name == "check_visual":  # ce qui se vérifie à l'œil : Oracle regarde, le programme note son avis
            avant = time.monotonic()
            result, vu = self._regard(page, action, observation, out_dir, number)
            regard_s = time.monotonic() - avant
        else:
            result = execute(page, self.coffre.reveal_action(action), observation)
        # Comme l'action, le résultat ne garde que le repère : une vérification qui porte sur le mot de passe
        # (« le champ affiche le mot de passe saisi ») ne l'écrit ni dans le rapport, ni dans les tests générés
        result.detail = self.coffre.hide(result.detail)
        if isinstance(result.value, str):
            result.value = self.coffre.hide(result.value)
        if result.dialog is not None:  # le message d'une fenêtre JavaScript ouverte par l'action
            result.dialog = {**result.dialog, "message": self.coffre.hide(str(result.dialog["message"]))}
        if result.page is not None:  # nouvel onglet, ou retour à un autre onglet : l'agent continue là
            self.page = page = result.page
        self._redire(action, result, number)
        if action.name == "upload" and result.ok:  # le fichier accompagne les tests générés, qui le joignent aussi
            try:
                shutil.copyfile(DATA_DIR / action.args["file"], out_dir / action.args["file"])
            except OSError:
                pass
        screenshot = f"captures/etape-{number:02d}.png"
        try:  # après une vérification, la capture montre ce qui a été vérifié, surligné
            step_screenshot(page, out_dir / screenshot, action, result, observation, list(self.coffre.secrets.values()))
        except PlaywrightError:
            screenshot = None
        temps = dict(temps or {"debut_s": debut - self._depart})
        temps["ia_s"] = temps.get("ia_s", 0.0) + regard_s  # le regard d'Oracle est du temps d'IA, pas de navigateur
        return Step(number, action, result, screenshot, raw, source, action_s=time.monotonic() - debut - regard_s, vu=vu,
                    **temps)

    def _redire(self, action: Action, result: ActionResult, number: int) -> None:
        """Le modèle dit quel résultat attendu sa vérification prouve (« resultat »). Si ce numéro n'existe pas, ou si la
        vérification ne dit rien de ce résultat (vraie, elle ne le prouve pas ; fausse, elle ne le met pas en échec), le
        programme l'écrit à la suite du résultat de l'action : le modèle le lit au tour suivant et peut se corriger, et
        le rapport le garde. Ce qu'il doit faire à la place (result.conseil) n'est écrit que pour lui."""
        if result.check is None or not self.attendus:
            return
        essai = Step(number, action, result)
        vise = couverture.numero_vise(essai)
        remarque, conseil = couverture.inconnu(self.attendus, essai), ""
        if remarque is None and vise is not None:
            vise_ = self.attendus[vise - 1]
            remarque, conseil = couverture.objection(vise_, essai, self.texte_lu), couverture.conseil(vise_, essai, self.texte_lu)
        if remarque:
            result.detail, result.conseil = f"{result.detail.rstrip('.')}. {remarque}", conseil

    def _regard(self, page: Page, action: Action, observation: Observation | None, out_dir: Path,
                number: int) -> tuple[ActionResult, str | None]:
        """Une vérification visuelle : le programme prend la capture, Oracle la regarde. Renvoie (résultat, capture vue).

        Oracle n'a pas de mains : de sa réponse, le programme ne garde que « conforme » et un constat (voir oracle.py).
        """
        if not self.oracle:
            return ActionResult(False, _oracle.INTERDIT), None
        if len(self._regards) >= _oracle.MAX_REGARDS:
            return ActionResult(False, _oracle.LIMITE), None
        try:
            if self._oeil is None:
                self._oeil = _oracle.fournisseur(self.provider)
            capture = vision_screenshot(page, observation or self._observe(page), self.case.text,
                                        list(self.coffre.secrets.values()), entiere=_oracle.hauteur_de_capture(page) is not None)
        except (PlaywrightError, ProviderError) as exc:
            return ActionResult(False, f"{_oracle.NOM} n'a pas pu regarder l'écran : {str(exc).splitlines()[0][:160]}"), None
        vu = f"captures/etape-{number:02d}-oracle.jpg"  # ce qui part à l'IA est gardé avec le rapport
        try:
            (out_dir / vu).write_bytes(capture)
        except OSError:
            vu = None
        self._regards.append(number)
        self._emit("oracle", number=number, expected=action.args["expected"], model=_oracle.libelle(self._oeil))
        try:
            regard = _oracle.regarder(self._oeil, capture, self.coffre.hide(action.args["expected"]), self._sleep)
        except _oracle.OracleError as exc:  # il a répondu, mais pas dans la forme attendue
            self.model_calls += 1
            return ActionResult(False, f"Réponse d'{_oracle.NOM} inutilisable : {exc}"), vu
        except ProviderError as exc:
            return ActionResult(False, f"{_oracle.NOM} n'a pas pu répondre : {exc}"), vu
        self.model_calls += 1
        if regard.conforme is None:  # ni réussite ni échec : le pilote peut faire défiler la page et redemander
            return ActionResult(False, f"{_oracle.NOM} ne peut pas trancher : {regard.constat}"), vu
        return ActionResult(True, f"Avis d'{_oracle.NOM} sur la capture d'écran ({regard.verdict}) : {regard.constat}",
                            check=regard.conforme, by_ai=True), vu

    def _manque_pour_conclure(self, action: Action, steps: list[Step]) -> list[couverture.Ligne]:
        """Les résultats attendus sans preuve, quand le modèle conclut PASS et qu'aucun résultat n'a été trouvé faux
        (un échec donne FAIL de toute façon). Vide : la conclusion est recevable, ou ce n'en est pas une."""
        if action.name != "finish" or action.args["status"] != "PASS":
            return []
        lignes = couverture.bilan(self.attendus, steps, self.texte_lu)
        if any(ligne.etat == couverture.EN_ECHEC for ligne in lignes):
            return []
        return [ligne for ligne in lignes if ligne.etat == couverture.NON_VERIFIE]

    def _echec_contredit(self, action: Action, steps: list[Step]) -> bool:
        """Le modèle conclut FAIL alors que chaque résultat attendu est prouvé et qu'aucun n'a été trouvé faux : rien
        de ce que le programme a mesuré ne va dans son sens."""
        if action.name != "finish" or action.args["status"] != "FAIL":
            return False
        lignes = couverture.bilan(self.attendus, steps, self.texte_lu)
        return bool(lignes) and all(ligne.etat == couverture.VERIFIE for ligne in lignes)

    def _temps(self, debut: float, lu: float, repondu: float | None = None) -> dict:
        """Le temps d'une étape avant son action : quand elle a commencé, la lecture de la page, la réponse du modèle."""
        return {"debut_s": debut - self._depart, "observation_s": lu - debut, "ia_s": (repondu - lu) if repondu else 0.0}

    def _exiger_un_titre(self, action: Action) -> Action:
        """« Le titre « X » s'affiche » : le programme demande un vrai titre, quoi qu'en dise le modèle."""
        if action.name != "check_text":
            return action
        args = {nom: valeur for nom, valeur in action.args.items() if nom != "titre"}
        if not args.get("absent") and self.case is not None and self.case.attend_un_titre(args["text"]):
            args["titre"] = True
        return Action(action.name, args, action.reason)

    def _cookies(self, page: Page, steps: list[Step], out_dir: Path, wait_s: float = 0.0) -> None:
        """Un bandeau de cookies couvre la page : le programme l'accepte, sans le modèle (voir cookies.py)."""
        if not self._cookies_on or sum(1 for s in steps if s.action and s.action.name == "cookies") >= cookies.MAX_PER_RUN:
            return
        banner = cookies.find(page, wait_s)
        if banner is None:
            return
        number = len(steps) + 1
        action = Action("cookies", banner.args(), "Bandeau de cookies accepté par le programme, comme le ferait un testeur")
        self._emit("phase", phase="act", number=number, action=action, observation=None)
        debut = time.monotonic()
        result = cookies.accept(page, banner)
        screenshot = f"captures/etape-{number:02d}.png"
        try:
            step_screenshot(page, out_dir / screenshot, secrets=list(self.coffre.secrets.values()))
        except PlaywrightError:
            screenshot = None
        self._add(steps, Step(number, action, result, screenshot, source="programme", debut_s=debut - self._depart,
                              action_s=time.monotonic() - debut))

    def _replay(self, page: Page, plan: dict, steps: list[Step], out_dir: Path) -> tuple[str | None, str, int | None]:
        """Rejoue le parcours mémorisé. Renvoie (statut, conclusion, étape de rupture).

        Statut None : le parcours ne fonctionne plus à partir de l'étape de rupture, le modèle prend le relais.
        """
        self._emit("memory", steps=len(plan["steps"]), saved_at=plan.get("saved_at"))
        for entry in plan["steps"]:
            if self._stop_requested():
                return "BLOQUE", STOPPED_SUMMARY, None
            self._cookies(self.page, steps, out_dir)
            number = len(steps) + 1
            self._emit("phase", phase="observe", number=number)
            debut = time.monotonic()
            observation = self._observe(self.page)
            action, problem = replay_action(entry, observation)
            if action is None:
                self._emit("heal", number=number, reason=problem)
                return None, "", number
            step = self._add(steps, self._do(self.page, action, observation, out_dir, number, source="memoire",
                                             temps=self._temps(debut, time.monotonic())))
            if not step.result.ok:  # l'action n'a pas abouti : le site a changé
                self._emit("heal", number=number, reason=step.result.detail)
                return None, "", number
            if self.pause_s:
                self._sleep(min(self.pause_s, REPLAY_PAUSE_S))
        return "PASS", MEMORY_SUMMARY, None

    def run(self, page: Page, case: TestCase, out_dir: Path) -> RunResult:
        self.model_calls, self.page, self._closed_shadows, self.interruption, self.panne = 0, page, 0, None, None
        self._regards, self._oeil = [], None
        # {unique} : une valeur propre à cette exécution. Le modèle lit le cas avec cette valeur (model_case) ;
        # la mémoire et les tests générés, eux, gardent {unique} (case reste le cas tel qu'il est écrit).
        self.unique = valeur_unique() if contient(case.text) or contient(case.url) else None
        model_case = replace(case, url=remplacer(case.url, self.unique), text=remplacer(case.text, self.unique))
        self.case, self.coffre = model_case, Coffre.du_cas(model_case)
        # Ce que le verdict devra prouver. Lus comme le modèle lit le cas : un mot de passe cité y est son repère
        self.texte_lu = self.coffre.hide(model_case.text)
        self.attendus = resultats_attendus(self.texte_lu)
        self.bornes = Bornes.du_cas(model_case)
        open_closed_shadows(page.context)  # avant toute page : les composants fermés seront créés ouverts
        watch_clicks(page.context)  # et les éléments qui écoutent le clic seront repérés
        out_dir = Path(out_dir)
        (out_dir / "captures").mkdir(parents=True, exist_ok=True)
        started_at, start = datetime.now(), time.monotonic()
        self._depart, conclusion = start, None

        # Première étape : ouvrir l'URL du cas de test, sans solliciter le modèle.
        opening = Action("goto", {"url": model_case.url}, "Ouverture de l'URL indiquée dans le cas de test")
        steps: list[Step] = []
        ouverture = self._add(steps, self._do(page, opening, None, out_dir, number=1)).result
        # Le site ne s'est pas ouvert (rien n'écoute, nom introuvable, pas de connexion) : il n'y a pas de page à tester
        coupure = site.injoignable(ouverture.ok, ouverture.detail, self.page.url)
        self.bornes.depart(self.page.url)  # là où l'adresse du cas mène d'elle-même (renvoi vers la page de connexion)
        # Le bandeau de cookies s'affiche souvent juste après la page : on l'attend s'il y a un outil de consentement
        self._cookies_on = self.accept_cookies and cookies.wanted(case.text)
        if coupure is None:
            self._cookies(self.page, steps, out_dir, cookies.WAIT_S)

        status, summary, errors, healed_at, refus, incomplet = None, "", 0, None, 0, False
        trous = blancs.trouver(model_case.text)
        if trous:  # un cas à trous (« <mot de passe> », « <bouton de création> ») : rien à jouer tant qu'il n'est pas complété
            status, summary, self.interruption = "BLOQUE", blancs.phrase(trous), "blancs"
        elif self.blocked:  # la session que le cas reprend n'a pas encore été enregistrée
            status, summary, self.interruption = "BLOQUE", self.blocked, "session"
        elif self.coffre.manquants:  # un secret déclaré ({secret:NOM}) sans valeur : rien à taper à sa place
            status, summary, self.interruption = "BLOQUE", self.coffre.manque(), "secret"
        elif coupure is not None:  # ni mémoire rejouée, ni modèle appelé : leurs actions échoueraient sur une page vide
            status, summary = "BLOQUE", site.resume(coupure, model_case.url, ouverture.detail)
            self.interruption, self.panne = "site", coupure
        plan = self.memory.load(case) if self.memory is not None and status is None else None
        if plan is not None:
            status, summary, healed_at = self._replay(self.page, plan, steps, out_dir)
            # Un parcours gardé par une version d'avant, ou pour un cas dont une ligne ne se recoupe pas : rejoué en
            # entier, il ne prouve pas tout. Le modèle reprend la main pour ce qui manque, et la mémoire sera mise à jour.
            if status == "PASS" and final_status(status, summary, steps, self.attendus, self.texte_lu)[0] == "BLOQUE":
                status, summary, healed_at, incomplet = None, "", len(steps) + 1, True
                self._emit("heal", number=healed_at, reason=MEMOIRE_INCOMPLETE, incomplet=True)
        replayed = sum(1 for s in steps if s.source == "memoire")

        while status is None:
            free = replayed + sum(1 for s in steps if s.source == "programme")  # étapes faites sans le modèle
            if self._stop_requested():
                status, summary, self.interruption = "BLOQUE", STOPPED_SUMMARY, "arret"
                break
            if len(steps) - free >= self.max_steps:  # les étapes faites sans le modèle ne comptent pas
                status, summary = "BLOQUE", f"Nombre maximal d'actions atteint ({self.max_steps})."
                break
            self._cookies(self.page, steps, out_dir)
            self._emit("phase", phase="observe", number=len(steps) + 1)
            debut = time.monotonic()
            observation = self._observe(self.page)
            user_message = build_user_message(model_case, steps, observation)
            self._emit("phase", phase="think", number=len(steps) + 1)
            lu = time.monotonic()
            try:
                raw = self._ask_model(user_message, observation)
            except ProviderError as exc:
                if self._stop_requested():
                    status, summary, self.interruption = "BLOQUE", STOPPED_SUMMARY, "arret"
                else:
                    status, summary = "BLOQUE", f"Le modèle n'a pas pu répondre : {exc}"
                    self.interruption = interruption_of(exc)
                    self.panne = exc.genre if self.interruption == "modele" else None  # ce qui a manqué (solutions.py)
                break

            temps = self._temps(debut, lu, time.monotonic())
            try:
                action = parse_action(raw)
            except ValueError as exc:
                self._add(steps, Step(len(steps) + 1, None, ActionResult(False, f"Réponse illisible : {exc}"), raw=raw, **temps))
                errors += 1
            else:
                # PASS conclu alors qu'un résultat attendu n'a aucune preuve : le programme refuse et dit lesquels.
                # Le modèle peut les vérifier ; s'il insiste, le test n'est pas concluant (final_status).
                manque = self._manque_pour_conclure(action, steps) if refus < MAX_REFUS_DE_CONCLURE else []
                # FAIL conclu alors que tout est prouvé et que rien n'a échoué : refusé de la même façon. Le modèle
                # prouve l'échec en refaisant la vérification du résultat qui manque, ou se reprend.
                contredit = refus < MAX_REFUS_DE_CONCLURE and self._echec_contredit(action, steps)
                if action.name == "finish" and not manque and not contredit:
                    status, summary, conclusion = action.args["status"], action.args.get("summary", ""), temps
                    break
                if manque:
                    refus += 1
                    step = self._add(steps, Step(len(steps) + 1, action, refus_de_conclure(manque), raw=raw, **temps))
                elif contredit:
                    refus += 1
                    step = self._add(steps, Step(len(steps) + 1, action, ActionResult(False, REFUS_D_ECHEC, conseil=PROUVER_L_ECHEC),
                                                 raw=raw, **temps))
                else:
                    step = self._add(steps, self._do(self.page, action, observation, out_dir, number=len(steps) + 1,
                                                     raw=raw, temps=temps))
                errors = 0 if step.result.ok else errors + 1
                if self._sans_valeur and not self.coffre.secrets:  # le cas ne donne rien à taper : insister ne mène nulle part
                    status, summary, self.interruption = "BLOQUE", SANS_VALEUR.format(repere=self._sans_valeur), "repere"
                    break

            if errors >= self.max_errors:
                status, summary = "BLOQUE", f"{self.max_errors} erreurs de suite : l'agent s'arrête."
            elif self.pause_s:
                self._pause()

        status, summary = final_status(status, summary, steps, self.attendus, self.texte_lu)
        if status == "BLOQUE" and summary == STOPPED_SUMMARY:  # arrêt demandé, pendant le rejeu de la mémoire compris
            self.interruption = "arret"
        final_page = None
        if status != "PASS":  # la page telle qu'elle est restée, pour comprendre l'échec
            try:
                final_page = self._observe(self.page)
            except PlaywrightError:
                final_page = None
        saved = False
        visual = any(s.action is not None and s.action.name == "check_visual" for s in steps)
        if self.memory is not None and status == "PASS" and not visual:  # parcours réussis et vérifiables sans IA
            try:
                self.memory.save(case, steps, f"{self.provider.name} ({self.provider.model})", summary, unique=self.unique)
                saved = True
            except OSError:  # disque plein, dossier protégé : le test a réussi, seule la mémoire manque
                saved = False
        return RunResult(
            case=case,
            provider=self.provider.name,
            model=self.provider.model,
            status=status,
            summary=summary,
            steps=steps,
            started_at=started_at,
            duration_s=time.monotonic() - start,
            out_dir=out_dir,
            model_calls=self.model_calls,
            memory_replayed=replayed,
            healed_at=healed_at,
            incomplet=incomplet,
            memory_saved=saved,
            final_page=final_page,
            closed_shadow=self._closed_shadows > 0,
            coffre=self.coffre,
            unique=self.unique,
            interruption=self.interruption,
            panne=self.panne,
            conclusion=conclusion,
            regards=list(self._regards),
            oracle=_oracle.libelle(self._oeil) if self._regards and self._oeil is not None else "",
            attendus=list(self.attendus),
            texte_lu=self.texte_lu,
        )
