"""Smoke test lancé depuis l'interface : un test à la fois, suivi en direct, rapport servi par Alfred.

Le moteur est dans agent/smoke.py. Ici : le fil d'exécution, l'état lu par la page (pages
vérifiées, journal, verdict) et les fichiers produits, sans jamais sortir du dossier du test.
Le mot de passe de test reste en mémoire le temps du test : il n'est ni écrit, ni renvoyé à la page.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from agent import smoke as moteur

MAX_JOURNAL = 200
TYPES = {".html": "text/html; charset=utf-8", ".jpg": "image/jpeg", ".json": "application/json; charset=utf-8",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
_NOM_DOSSIER = re.compile(r"\d{8}-\d{6}")


class SmokeBusy(Exception):
    """Un smoke test tourne déjà."""


class SmokeJob:
    def __init__(self, url: str, max_pages: int):
        self.url = url
        self.max_pages = max_pages
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.statut = "en_cours"  # en_cours, termine, arrete, erreur
        self.journal: list[str] = []
        self.outils = None
        self.resultat: dict | None = None
        self.erreur = ""
        self.dossier: Path | None = None
        self.arret = threading.Event()
        self.debut = time.monotonic()
        self.fin: float | None = None

    @property
    def fini(self) -> bool:
        return self.statut != "en_cours"

    def noter(self, ligne: str) -> None:
        self.journal.append(str(ligne).strip())
        del self.journal[:-MAX_JOURNAL]

    def resume(self) -> dict:
        pages = dict(self.outils.pages) if self.outils else {}
        donnees = {
            "id": self.id, "url": self.url, "statut": self.statut, "max_pages": self.max_pages,
            "pages_verifiees": len(pages), "derniere_page": next(reversed(pages), None) if pages else None,
            "anomalies": sum(len(p.get("anomalies", [])) for p in pages.values()),
            "journal": self.journal[-12:], "erreur": self.erreur,
            "duree_s": round((self.fin or time.monotonic()) - self.debut),
        }
        if self.resultat:
            bilan = self.resultat["bilan"]
            donnees.update({
                "verdict": bilan["verdict"], "phrase": self.resultat["phrase"], "synthese": self.resultat["synthese"],
                "bilan": {cle: bilan[cle] for cle in ("pages_testees", "pages_conformes", "taux_reussite", "anomalies")},
                "modele": self.resultat["modele"],
                "fichiers": {nom: f"/smoke/{self.id}/{fichier}" for nom, fichier in self.resultat["fichiers"].items()},
            })
        return donnees


class SmokeManager:
    """Un smoke test à la fois, et les derniers tests de la session pour servir leurs fichiers."""

    def __init__(self, reports_dir: Path, runner=None, client_factory=None):
        self.dossier = Path(reports_dir) / "smoke"
        self.runner = runner or moteur.executer_smoke
        self.client_factory = client_factory or moteur.ClientHTTP
        self.jobs: dict[str, SmokeJob] = {}
        self.current: SmokeJob | None = None
        self.verrou = threading.Lock()

    def en_cours(self) -> bool:
        return self.current is not None and not self.current.fini

    def arreter(self) -> None:
        if self.en_cours():
            self.current.arret.set()

    def start(self, url: str, max_pages: int = 25, identifiants: str | None = None,
              squash_projet: str | None = None, visible: bool = False) -> SmokeJob:
        url = (url or "").strip()
        if not re.match(r"^https?://[^/\s]+", url):
            raise ValueError("L'adresse à tester doit commencer par http:// ou https://.")
        try:
            max_pages = max(1, min(int(max_pages), 200))
        except (TypeError, ValueError):
            raise ValueError("Le nombre de pages doit être un nombre entre 1 et 200.") from None
        if identifiants and ":" not in identifiants:
            raise ValueError("Identifiants attendus : un identifiant et un mot de passe.")
        squash_projet = " ".join(str(squash_projet or "").split()) or None
        client = self.client_factory()  # sans clé d'API : ValueError, avant de lancer quoi que ce soit
        with self.verrou:
            if self.en_cours():
                raise SmokeBusy("Un smoke test est déjà en cours : attendez la fin ou arrêtez-le.")
            job = SmokeJob(url, max_pages)
            while job.id in self.jobs:  # deux tests dans la même seconde
                job.id += "b"
            self.jobs[job.id] = job
            self.current = job
        threading.Thread(target=self._executer, args=(job, client, identifiants, squash_projet, visible),
                         name=f"smoke-{job.id}", daemon=True).start()
        return job

    def _executer(self, job: SmokeJob, client, identifiants, squash_projet, visible) -> None:
        def suivi(outils):
            job.outils = outils
        try:
            job.resultat = self.runner(job.url, job.max_pages, identifiants=identifiants, squash_projet=squash_projet,
                                       visible=visible, client=client, dossier_rapports=self.dossier,
                                       journal=job.noter, arret=job.arret, suivi=suivi)
            job.dossier = Path(job.resultat["dossier"])
            job.statut = "termine"
        except moteur.ArretDemande as exc:
            job.statut, job.erreur = "arrete", str(exc)
        except Exception as exc:  # erreur d'API, navigateur absent... : la page affiche la phrase
            job.statut, job.erreur = "erreur", _phrase_erreur(exc)
        finally:
            job.fin = time.monotonic()
            job.noter({"termine": "Test terminé.", "arrete": "Test arrêté.", "erreur": f"Erreur : {job.erreur}"}
                      .get(job.statut, ""))

    def fichier(self, job_id: str, relatif: str) -> Path | None:
        """Un fichier produit par ce test (rapport, capture, import Squash, données), ou None."""
        job = self.jobs.get(job_id)
        if job is None or job.dossier is None:
            return None
        racine = job.dossier.resolve()
        chemin = (racine / relatif).resolve()
        if not chemin.is_relative_to(racine) or chemin.suffix not in TYPES or not chemin.is_file():
            return None
        return chemin


def _phrase_erreur(exc: Exception) -> str:
    texte = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    if "Executable doesn't exist" in str(exc) or "msedge" in str(exc):
        return "Aucun navigateur disponible : lancez python -m playwright install chromium, puis relancez le test."
    return texte[:300]
