"""Missions d'Alfred : une mission est une exécution d'un cas de test.

La mission tourne dans un fil d'exécution à part (le navigateur Playwright y
reste du début à la fin). Chaque événement de l'agent est converti en un petit
dictionnaire JSON et ajouté à la liste des événements de la mission ; la page
web les reçoit en direct par un flux Server-Sent Events, et une page rechargée
peut tout relire depuis le début.

Une série enchaîne plusieurs missions, l'une après l'autre : c'est la relance
des tests en échec (« relance les tests en échec »). Le verdict de chaque
mission donne l'identifiant de la suivante, que la page suit à son tour. Le test de
stabilité est une série aussi : le même cas, joué plusieurs fois. Une chasse de
Batrang aussi : chaque variante est une mission, rangée dans le dossier de la chasse.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from agent import batrang
from agent.anomalie import GRAVITES, NATURES
from agent.execution import memory_for, new_out_dir, run_case
from agent.memoire import Memory
from agent.navigateur import libelle
from agent.providers import Provider, moteurs_prets
from agent.report import memory_note
from agent.runner import STOPPED_SUMMARY, RunResult, Step
from agent.solutions import pour_une_panne
from agent.testcase import TestCase

from . import narration, stabilite

PROVIDER_LABELS = {"gemini": "Gemini", "claude": "Claude", "scripted": "la démo sans IA"}
MAX_SERIES = 20  # missions d'une série au plus


class MissionBusy(Exception):
    """Une mission est déjà en cours."""


def failed_cases(cases: list[dict], results: list[dict]) -> list[dict]:
    """Les cas dont la dernière exécution n'a pas réussi : un échec, ou un blocage qui n'est pas un arrêt demandé.

    cases : la liste des cas d'Alfred (titre compris) ; results : les resultat.json, du plus récent au plus ancien.
    """
    latest: dict[str, dict] = {}
    for result in results:
        latest.setdefault(str(result.get("titre") or ""), result)
    failed = []
    for case in cases:
        result = latest.get(case["title"])
        if result is None or result.get("statut") not in ("FAIL", "BLOQUE"):
            continue
        if result.get("interruption") == "arret" or result.get("conclusion") == STOPPED_SUMMARY:
            continue  # arrêtée à la demande du testeur : ce n'est pas un test en échec
        failed.append(case)
    return failed


@dataclass
class Serie:
    """Plusieurs missions l'une après l'autre : la relance des tests en échec, ou un cas joué plusieurs fois."""

    total: int
    stop: threading.Event = field(default_factory=threading.Event)
    results: list[tuple[str, str]] = field(default_factory=list)  # (cas, statut) de chaque mission terminée
    mode: str = "relance"  # relance, stabilite, prerequis ou batrang
    passages: list[dict] = field(default_factory=list)  # test de stabilité : ce qu'a donné chaque passage
    # prerequis : le cas demandé reprend une session qui manque ; le cas qui l'enregistre est joué d'abord
    session: str = ""
    prealable: str = ""  # titre du cas joué d'abord
    demande: str = ""  # titre du cas demandé
    # batrang : la chasse (agent.batrang.Chasse) dont chaque mission joue une variante
    chasse: batrang.Chasse | None = None
    # batrang, pour un rejeu : son résultat a-t-il pu être noté dans la chasse d'origine ? None tant qu'il n'est pas fini
    rejeu_note: bool | None = None


@dataclass
class Options:
    """Réglages communs aux missions : fenêtre, pause, mémoire, navigateur, appareil et Oracle."""

    headed: bool = False
    pause_s: float = 0.0
    use_memory: bool = True
    navigateur: str = "chromium"
    appareil: str | None = None
    oracle: bool = True  # l'agent de vision regarde l'écran quand il le faut (False : aucune capture ne part à l'IA)
    max_steps: int | None = None  # None : le réglage d'Alfred ; un nombre : celui d'une solution appliquée
    chaine: tuple = ()  # les solutions appliquées, de relance en relance, pour arriver à cette mission


class Mission:
    def __init__(self, case: TestCase, provider: Provider, out_dir: Path, headed: bool, pause_s: float, max_steps: int,
                 memory: Memory | None = None, navigateur: str = "chromium",
                 appareil: str | None = None, serie: Serie | None = None, position: int = 0, oracle: bool = True,
                 identifiant: str | None = None):
        self.id = identifiant or out_dir.name  # une variante de Batrang porte le nom de sa chasse : deux chasses, deux « V1 »
        self.passage: batrang.Passage | None = None  # la variante de Batrang que joue cette mission
        self.oracle = oracle  # Oracle peut regarder l'écran pour une vérification visuelle
        self.case = case
        self.provider = provider
        self.out_dir = out_dir
        self.headed = headed
        self.pause_s = pause_s
        self.max_steps = max_steps
        self.memory = memory  # parcours mémorisés, ou None pour tout faire avec le modèle
        self.navigateur = navigateur  # chromium, firefox ou webkit
        self.appareil = appareil  # téléphone ou tablette émulé
        self.serie = serie  # relance des tests en échec : la série dont la mission fait partie
        self.position = position  # rang de la mission dans sa série, à partir de 1
        self.chaine: list = []  # les solutions appliquées pour arriver à cette mission : elles ne sont pas reproposées
        self.proposees: list = []  # les solutions proposées à la fin de la mission (agent/solutions.py)
        self.appliquees: set[str] = set()  # celles que le testeur a déjà appliquées : une solution ne joue qu'une fois
        self.stop_event = threading.Event()
        self.events: list[dict] = []
        self.finished = False
        self._cond = threading.Condition()

    def url(self, relative: str | Path) -> str:
        """Adresse d'un fichier de la mission (capture, rapport, test généré)."""
        return f"/missions/{self.id}/{Path(relative).as_posix()}"

    def emit(self, kind: str, **data) -> None:
        with self._cond:
            self.events.append({"id": len(self.events), "type": kind, "t": round(time.time(), 3), **data})
            self._cond.notify_all()

    def finish(self) -> None:
        with self._cond:
            self.finished = True
            self._cond.notify_all()

    def events_after(self, index: int, timeout: float) -> tuple[list[dict], bool]:
        """Événements à partir de index ; attend au plus timeout secondes s'il n'y en a pas."""
        with self._cond:
            if index >= len(self.events) and not self.finished:
                self._cond.wait(timeout)
            return self.events[index:], self.finished

    def summary(self) -> dict:
        return {"id": self.id, "title": self.case.title, "running": not self.finished}


class MissionManager:
    """Lance les missions, une à la fois, et garde celles de la session."""

    def __init__(self, reports_dir: Path, max_steps: int = 20, memory_dir: Path | None = None, env_path: Path | str = ".env"):
        self.reports_dir = Path(reports_dir)
        self.env_path = Path(env_path)  # les mots de passe des tests générés y sont rangés
        self.max_steps = max_steps
        self.memory_dir = Path(memory_dir) if memory_dir is not None else self.reports_dir.parent / "memoire"
        self.missions: dict[str, Mission] = {}
        self.current: Mission | None = None
        self._lock = threading.Lock()

    @property
    def sessions_dir(self) -> Path:
        """Les sessions enregistrées (cas qui commencent déjà connectés), à côté des rapports."""
        return self.reports_dir.parent / "sessions"

    def _busy(self) -> None:
        if self.current is not None and not self.current.finished:
            raise MissionBusy("Une mission est déjà en cours : attendez sa fin ou arrêtez-la.")

    def _create(self, case: TestCase, provider: Provider, options: Options, serie: Serie | None = None,
                position: int = 0) -> Mission:
        """Une mission prête à partir, son dossier réservé ; elle devient la mission en cours (verrou pris)."""
        memory = memory_for(provider, self.memory_dir) if options.use_memory else None
        chasse = serie.chasse if serie is not None else None
        passage, identifiant = None, None
        if chasse is not None:  # une variante : dans le dossier de sa chasse, sans mémoire (elle se joue une fois, avec le modèle)
            passage, memory = chasse.passages[position - 1], None
            out_dir, identifiant = batrang.partir(chasse, passage), f"{chasse.dossier.name}.V{passage.numero}"
        else:
            out_dir = new_out_dir(self.reports_dir, case)
        mission = Mission(case, provider, out_dir, options.headed, options.pause_s,
                          options.max_steps or self.max_steps, memory, options.navigateur, options.appareil, serie, position,
                          oracle=options.oracle, identifiant=identifiant)
        mission.passage, mission.chaine = passage, list(options.chaine)
        mission.out_dir.mkdir(parents=True)  # réserve le nom du dossier
        self.missions[mission.id] = mission
        self.current = mission
        return mission

    def start(self, case: TestCase, provider: Provider, headed: bool = False, pause_s: float = 0.0,
              use_memory: bool = True, navigateur: str = "chromium",
              appareil: str | None = None, oracle: bool = True, max_steps: int | None = None, chaine: tuple = ()) -> Mission:
        """max_steps et chaine : la relance qui applique une solution (voir agent/solutions.py)."""
        options = Options(headed, pause_s, use_memory, navigateur, appareil, oracle, max_steps, tuple(chaine))
        with self._lock:
            self._busy()
            mission = self._create(case, provider, options)
        threading.Thread(target=self._run, args=(mission,), name=f"mission-{mission.id}", daemon=True).start()
        return mission

    def start_series(self, items: list[tuple[TestCase, Provider]], options: Options, mode: str = "relance",
                     session: str = "") -> Mission:
        """Lance les missions l'une après l'autre (au plus MAX_SERIES). Renvoie la première, déjà partie.

        mode « prerequis » : deux missions, le cas qui enregistre la session manquante, puis le cas demandé.
        """
        items = items[:MAX_SERIES]
        if not items:
            raise ValueError("Aucun cas à relancer.")
        with self._lock:
            self._busy()
            serie = Serie(len(items), mode=mode, session=session, prealable=items[0][0].title, demande=items[-1][0].title)
            first = self._create(*items[0], options, serie, 1)
        threading.Thread(target=self._run_series, args=(first, items, options), name=f"serie-{first.id}",
                         daemon=True).start()
        return first

    def start_chasse(self, source: TestCase, variantes: list[batrang.Variante], providers: list[Provider], options: Options,
                     ecartees: list[str] | None = None, numeros: list[int] | None = None,
                     rejeu_de: dict | None = None) -> Mission:
        """Batrang : chaque variante est une mission, suivie en direct comme les autres. Renvoie la première, déjà partie.

        Les exécutions vont dans le dossier de la chasse (rapports/batrang/...), à l'écart des résultats du testeur :
        ni mémoire, ni mot de passe rangé dans le fichier .env. providers : un moteur par variante.
        rejeu_de : le testeur rejoue une variante d'une chasse déjà jouée (voir batrang.Chasse.rejeu_de) ; ce que donne
        ce rejeu est noté dans la chasse d'origine, où la décision se prend.
        """
        if not variantes or len(providers) != len(variantes):
            raise ValueError("Aucune variante à jouer.")
        with self._lock:
            self._busy()
            chasse = batrang.ouvrir(source, variantes, providers[0], self.reports_dir, ecartees, numeros, rejeu_de)
            serie = Serie(len(variantes), mode="batrang", demande=source.title, chasse=chasse)
            items = [(batrang.cas_du_passage(source, passage), provider) for passage, provider in zip(chasse.passages, providers)]
            first = self._create(*items[0], options, serie, 1)
        threading.Thread(target=self._run_series, args=(first, items, options), name=f"batrang-{first.id}", daemon=True).start()
        return first

    def _run_series(self, mission: Mission, items: list[tuple[TestCase, Provider]], options: Options) -> None:
        serie, index = mission.serie, 0

        def following() -> Mission | None:  # appelée juste avant le verdict : la page saura quelle mission suivre
            nonlocal index
            index += 1
            if index >= len(items) or serie.stop.is_set():
                return None
            with self._lock:
                return self._create(*items[index], options, serie, index + 1)

        while mission is not None:
            mission = self._run(mission, following)

    def _run(self, mission: Mission, following=None) -> Mission | None:
        """Exécute une mission ; dans une série, renvoie la suivante (déjà réservée), ou None."""
        provider_label = PROVIDER_LABELS.get(mission.provider.name, mission.provider.name)
        say = narration.start_speech(mission.case.title, provider_label)
        start = {}
        if mission.serie is not None:  # relance des tests en échec : « Test 2 sur 3. »
            start["serie"] = {"position": mission.position, "total": mission.serie.total}
            if mission.serie.mode != "relance":
                start["serie"]["mode"] = mission.serie.mode
            if mission.serie.mode == "prerequis":  # la solution est déjà annoncée : pas de « Test 1 sur 2 »
                serie = mission.serie
                start["serie"].update(session=serie.session, pour=serie.demande,
                                      note=narration.prerequisite_note(serie.session, serie.prealable, serie.demande, mission.position))
            elif mission.passage is not None:  # Batrang : « Variante 2 sur 3 », pas « Je lance CT-11 V2... »
                passage, total = mission.passage, mission.serie.total
                nom = f"V{passage.numero} {passage.variante.titre}"
                if mission.serie.chasse.rejeu_de:  # le rejeu d'un bug à confirmer : une seule variante, déjà connue du testeur
                    start["serie"]["note"] = narration.replay_note(nom, passage.variante.technique)
                    say = narration.replay_start_speech(passage.variante.titre)
                else:
                    start["serie"]["note"] = narration.variant_note(mission.position, total, nom, passage.variante.technique)
                    say = narration.variant_start_speech(mission.position, total, passage.variante.titre)
            else:
                say = narration.series_start_speech(mission.position, mission.serie.total) + " " + say
        elif mission.chaine:  # le testeur a appliqué une solution : le journal le dit avant la première étape
            start["note"] = narration.solution_note(mission.chaine[-1])
        mission.emit(
            "start",
            title=mission.case.title,
            url=mission.case.url,
            provider=mission.provider.name,
            model=mission.provider.model,
            max_steps=mission.max_steps,
            navigateur=mission.navigateur,
            appareil=mission.appareil,
            navigateur_libelle=libelle(mission.navigateur, "", mission.appareil),
            say=say,
            **start,
        )
        following_mission = None
        try:
            result = run_case(
                mission.case,
                mission.provider,
                mission.out_dir,
                headed=mission.headed,
                max_steps=mission.max_steps,
                pause_s=mission.pause_s,
                on_event=lambda kind, data: self._relay(mission, kind, data),
                stop_event=mission.stop_event,
                memory=mission.memory,
                env_path=None if mission.passage is not None else self.env_path,  # une variante n'écrit rien dans le .env
                navigateur=mission.navigateur,
                appareil=mission.appareil,
                sessions_dir=self.sessions_dir,
                oracle=mission.oracle,
                solutions=self._solutions(mission),
                deja=[solution.code for solution in mission.chaine],
                moteurs=moteurs_prets(),
            )
        except Exception as exc:  # navigateur absent, erreur inattendue... : la page doit le savoir
            message = f"{type(exc).__name__} : {exc}".strip()
            if self._propose(mission):
                mission.proposees = pour_une_panne(message, mission.navigateur, [solution.code for solution in mission.chaine])
            if mission.serie is not None:
                mission.serie.results.append((mission.case.title, "ERREUR"))
                mission.serie.passages.append({"statut": "ERREUR", "utile": False, "duree_s": 0, "lieu": message[:160], "repare": False})
                if mission.serie.mode == "stabilite":  # navigateur absent... : les passages suivants échoueraient aussi
                    mission.serie.stop.set()
                if mission.passage is not None:  # Batrang : la variante n'a rien prouvé, les suivantes échoueraient aussi
                    self._noter(mission, message=message)
                    mission.serie.stop.set()
            following_mission = following() if following is not None else None
            info = self._series_info(mission, following_mission)
            say = "La mission n'a pas pu se dérouler. Le détail est affiché à l'écran."
            mission.emit("fault", message=message, solutions=[solution.to_dict() for solution in mission.proposees],
                         say=say + (" " + info["serie"].pop("say") if info else ""), **info)
        else:
            if mission.serie is not None:
                mission.serie.results.append((mission.case.title, result.status))
                mission.serie.passages.append(stabilite.passage(result))
                if mission.serie.mode == "stabilite" and result.interruption in ("quota_jour", "session", "refus", "site"):
                    mission.serie.stop.set()  # inutile d'insister : le passage suivant s'arrêterait au même point
                if mission.serie.mode == "prerequis" and mission.position == 1 and result.status != "PASS":
                    mission.serie.stop.set()  # la session n'est pas enregistrée : le cas demandé se bloquerait au même endroit
                # Batrang : le résultat va dans la page de la chasse ; quota épuisé, arrêt demandé : les suivantes ne partent pas
                if mission.passage is not None and self._noter(mission, result):
                    mission.serie.stop.set()
            following_mission = following() if following is not None else None
            if self._propose(mission):
                mission.proposees = list(result.proposees or [])
            done = self._done(mission, result)
            info = self._series_info(mission, following_mission)
            if info:  # la phrase du verdict annonce la suite, ou le bilan de la série
                done["say"] = (done["say"] + " " + info["serie"].pop("say")).strip()
            mission.emit("done", **done, **info)
        finally:
            mission.finish()
        return following_mission

    @staticmethod
    def _noter(mission: Mission, result: RunResult | None = None, message: str = "") -> bool:
        """Batrang : range dans la page de la chasse ce qu'a donné la variante (result), ou pourquoi elle n'a pas pu se jouer.

        Renvoie True s'il est inutile de lancer les variantes suivantes. Page impossible à écrire (disque plein, dossier
        verrouillé) : la chasse s'arrête là, mais le verdict de la variante est quand même annoncé.
        """
        chasse = mission.serie.chasse
        try:
            if result is None:
                batrang.en_panne(chasse, mission.passage, message)
                return True
            return batrang.noter(chasse, mission.passage, result)
        except OSError:
            return True
        finally:
            if chasse.rejeu_de:  # un rejeu : ce qu'il a donné est noté dans la chasse d'origine, où le testeur décide
                mission.serie.rejeu_note = MissionManager._noter_rejeu(chasse)

    @staticmethod
    def _noter_rejeu(rejeu: batrang.Chasse) -> bool:
        """Note le rejeu dans la chasse d'origine, sa voisine dans le dossier des chasses. False si elle n'est plus lisible
        ou plus inscriptible : le rejeu garde sa page, et Alfred le dit."""
        origine = rejeu.rejeu_de
        try:
            batrang.noter_rejeu(rejeu.dossier.parent / origine["chasse"], origine["variante"], rejeu)
        except (ValueError, OSError):
            return False
        return True

    @staticmethod
    def _solutions(mission: Mission) -> list[str]:
        """Ce qui a été réglé avant cette mission : les solutions appliquées par le testeur, et la session qu'Alfred
        a fait enregistrer d'abord. Le rapport en garde la trace."""
        traces = [narration.solution_trace(solution) for solution in mission.chaine]
        serie = mission.serie
        if serie is not None and serie.mode == "prerequis" and mission.position == 2:
            traces.append(narration.prerequisite_trace(serie.session, serie.prealable))
        return traces

    @staticmethod
    def _propose(mission: Mission) -> bool:
        """Des solutions à la fin de cette mission ? Pas au milieu d'une série, qui s'enchaîne toute seule (stabilité,
        relance, chasse de Batrang) : seulement pour une mission seule, ou le cas demandé après son cas préalable."""
        serie = mission.serie
        return serie is None or (serie.mode == "prerequis" and mission.position == 2)

    @staticmethod
    def _series_info(mission: Mission, following: Mission | None) -> dict:
        """Dans une série : la mission suivante, ou le bilan de la série si c'était la dernière."""
        serie = mission.serie
        if serie is None:
            return {}
        info = {"position": mission.position, "total": serie.total, "suivante": following.id if following else None}
        if serie.mode != "relance":
            info["mode"] = serie.mode
        if serie.mode == "batrang":  # entre deux variantes, rien de plus à dire ; après la dernière, le résultat de la chasse
            info["say"] = ""
            if following is None:
                classe, mot, phrase = batrang.conclure(serie.chasse)
                adresse = f"/batrang/{serie.chasse.dossier.name}"
                info["batrang"] = {"classe": classe, "mot": mot, "phrase": phrase, "demo": serie.chasse.demo,
                                   "dossier": serie.chasse.dossier.as_posix()}
                ecrite = (serie.chasse.dossier / batrang.PAGE).is_file()
                if ecrite:  # pas de lien vers une page qui n'a pas pu être écrite
                    info["batrang"].update(page=f"{adresse}/{batrang.PAGE}", texte=f"{adresse}/batrang.md")
                info["say"] = narration.batrang_done_speech(phrase, classe, serie.stop.is_set(), ecrite)
                origine = serie.chasse.rejeu_de
                if origine:  # un rejeu : la page propose de rouvrir la fenêtre des bugs à confirmer, sur sa chasse d'origine
                    etat = serie.chasse.passages[0].etat
                    info["batrang"]["rejeu"] = {"chasse": origine["chasse"], "numero": origine["variante"], "etat": etat,
                                                "note": bool(serie.rejeu_note)}
                    info["say"] = narration.batrang_replay_done_speech(etat, mission.stop_event.is_set(), bool(serie.rejeu_note))
            return {"serie": info}
        if serie.mode == "prerequis":  # ni « test suivant », ni bilan de relance : la solution, puis le verdict du cas demandé
            reussi = bool(serie.results) and serie.results[0][1] == "PASS"
            info["say"] = narration.prerequisite_next_speech(serie.session, serie.prealable, serie.demande, mission.position,
                                                             reussi, following is not None)
            return {"serie": info}
        if following is not None:
            info["say"] = narration.series_next_speech(following.position, serie.total)
        else:
            info["bilan"] = {"lances": len(serie.results), "reussis": sum(1 for _, s in serie.results if s == "PASS")}
            info["say"] = narration.series_done_speech(serie.results, serie.total, serie.stop.is_set())
            if serie.mode == "stabilite":
                info["stabilite"] = stabilite.conclure(serie.passages, serie.total)
                info["say"] = info["stabilite"]["phrase"]
        return {"serie": info}

    def _relay(self, mission: Mission, kind: str, data: dict) -> None:
        """Traduit un événement de l'agent pour la page web."""
        if kind == "phase":
            payload = {"phase": data["phase"], "number": data["number"]}
            action = data.get("action")
            if action is not None:
                element = narration.find_element(action, data.get("observation"))
                target = narration.find_element(action, data.get("observation"), "to")
                payload["label"] = narration.action_label(action, element, target)
                payload["say"] = narration.action_speech(action, element, data["number"])
            mission.emit("phase", **payload)
        elif kind == "step":
            mission.emit("step", **self._step(mission, data["step"]))
        elif kind == "wait":  # quota par minute atteint : l'agent patiente avant de réessayer
            mission.emit("wait", seconds=data["seconds"], attempt=data["attempt"], max_attempts=data["max_attempts"],
                         say=narration.wait_speech(data["seconds"]))
        elif kind == "memory":  # parcours déjà réussi : rejoué sans le modèle
            mission.emit("memory", steps=data["steps"], saved_at=data.get("saved_at"), say=narration.memory_speech(data["steps"]))
        elif kind == "analysis":  # test en échec : le modèle rédige son diagnostic
            mission.emit("analysis", say=narration.analysis_speech())
        elif kind == "oracle":  # un résultat se vérifie à l'œil : l'agent de vision regarde, une capture part à l'IA
            mission.emit("oracle", number=data["number"], model=data["model"], say=narration.oracle_speech())
        elif kind == "heal":  # le site a changé, ou la mémoire ne prouvait pas tout : le modèle reprend la main à cette étape
            label = PROVIDER_LABELS.get(mission.provider.name, mission.provider.name)
            incomplet = bool(data.get("incomplet"))
            mission.emit("heal", number=data["number"], reason=data["reason"], incomplet=incomplet,
                         say=narration.heal_speech(data["number"], label, incomplet))

    @staticmethod
    def _step(mission: Mission, step: Step) -> dict:
        element = step.result.element
        return {
            "number": step.number,
            "action": step.action.name if step.action else None,
            "label": narration.action_label(step.action, element, step.result.target),
            "reason": step.action.reason if step.action else "",
            "ok": step.result.ok,
            "check": step.result.check,
            "detail": step.result.detail,
            "screenshot": mission.url(step.screenshot) if step.screenshot else None,
            "vu": mission.url(step.vu) if step.vu else None,  # la capture que l'IA a reçue (Oracle), données personnelles cachées
            "memory": step.source == "memoire",
            "programme": step.source == "programme",  # bandeau de cookies accepté sans IA
            "say": narration.step_speech(step),
        }

    @staticmethod
    def _done(mission: Mission, result: RunResult) -> dict:
        files = {
            "rapport": result.report_path,
            "rapport_html": result.html_path,  # la page du rapport : c'est elle qu'ouvre « Lire le rapport »
            "pytest": result.script_path,
            "robot": result.robot_path,
            "gherkin": result.feature_path,
            "robot_bdd": result.bdd_path,
            "anomalie": result.anomaly_path,
            "anomalie_html": result.anomaly_html_path,  # la fiche en page : c'est elle qu'ouvre « Fiche d'anomalie »
            "postman": result.postman_path,  # appels d'API de la page, s'il y en a eu
        }
        diagnosis = None
        if result.diagnosis:
            diagnosis = {"nature": NATURES[result.diagnosis["nature"]], "gravite": GRAVITES[result.diagnosis["gravite"]],
                         "titre": result.diagnosis["titre"]}
        stopped = mission.stop_event.is_set()
        say, chasse = narration.done_speech(result, stopped, mission.proposees), {}
        if mission.passage is not None:  # une variante de Batrang : le mot de la chasse, pas « le test a échoué »
            passage, mot = mission.passage, batrang.mot(mission.serie.chasse, mission.passage)
            chasse = {"batrang": {"numero": passage.numero, "etat": passage.etat, "mot": mot, "constat": passage.constat,
                                  "gravite": passage.gravite}}
            say = narration.variant_done_speech(mot, passage.constat, passage.gravite)
        return {
            **chasse,
            "status": result.status,
            "summary": result.summary,
            "duration_s": round(result.duration_s, 1),
            "steps": len(result.steps),
            "checks_ok": sum(1 for s in result.checks if s.result.check),
            "checks_failed": sum(1 for s in result.checks if s.result.check is False),
            "model_calls": None if result.provider == "scripted" else result.model_calls,  # la démo n'appelle aucun modèle
            "memory": memory_note(result),
            "diagnosis": diagnosis,
            "solutions": [solution.to_dict() for solution in mission.proposees],  # ce qu'Alfred propose, sous le verdict
            "folder": mission.out_dir.as_posix(),
            "files": {name: mission.url(path.name) for name, path in files.items() if path is not None},
            "stopped": stopped,
            "say": say,
        }
