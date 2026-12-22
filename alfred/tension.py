"""Test de tension lancé depuis l'interface : un à la fois, suivi palier par palier, rapport servi par Alfred.

Le moteur est dans agent/tension.py. Le mot de passe de test reste en mémoire le temps du test :
il n'est ni écrit, ni renvoyé à la page.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from agent import tension as moteur

from .smoke import SmokeBusy, SmokeManager


class TensionJob:
    def __init__(self, url: str, utilisateurs: int, duree_s: int):
        self.url, self.utilisateurs = url, utilisateurs
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.statut = "en_cours"  # en_cours, termine, erreur
        self.etat = moteur.Etat(moteur.paliers_pour(utilisateurs), duree_s)
        self.journal: list[str] = []
        self.resultat: dict | None = None
        self.erreur = ""
        self.dossier: Path | None = None
        self.arret = threading.Event()
        self.debut = time.monotonic()
        self.fin: float | None = None

    @property
    def fini(self) -> bool:
        return self.statut != "en_cours"

    def resume(self) -> dict:
        etat = self.etat
        donnees = {
            "id": self.id, "url": self.url, "statut": self.statut, "phase": etat.phase, "actifs": etat.actifs,
            "demandes": etat.demandes, "paliers_prevus": etat.paliers_prevus, "paliers": list(etat.termines),
            "en_direct": etat.en_direct, "pages": etat.pages, "erreur": self.erreur, "arret": self.arret.is_set(),
            "duree_s": round((self.fin or time.monotonic()) - self.debut),
            "duree_prevue_s": len(etat.paliers_prevus) * etat.duree_s,
        }
        if self.resultat:
            donnees.update({
                "verdict": self.resultat["bilan"]["verdict"], "phrase": self.resultat["phrase"],
                "synthese": self.resultat["synthese"], "paliers": self.resultat["paliers"],
                "fichiers": {nom: f"/tension/{self.id}/{fichier}" for nom, fichier in self.resultat["fichiers"].items()},
            })
        return donnees


class TensionManager(SmokeManager):
    """Même fonctionnement que le smoke test : un à la fois, fichiers servis sans sortir du dossier du test."""

    def __init__(self, reports_dir: Path, runner=None):
        super().__init__(reports_dir)
        self.dossier = Path(reports_dir) / "tension"
        self.runner = runner or moteur.executer_tension

    def start(self, url: str, utilisateurs=moteur.MAX_UTILISATEURS, duree_s=moteur.DUREE_PALIER_S,
              pages: list[str] | None = None, identifiants: str | None = None, autorise_par: str | None = None) -> TensionJob:
        url, utilisateurs, duree_s, autorise_par = moteur.verifier_demande(url, utilisateurs, duree_s, autorise_par)
        with self.verrou:
            if self.en_cours():
                raise SmokeBusy("Un test de tension est déjà en cours : attendez la fin ou arrêtez-le.")
            job = TensionJob(url, utilisateurs, duree_s)
            while job.id in self.jobs:
                job.id += "b"
            self.jobs[job.id] = job
            self.current = job
        threading.Thread(target=self._executer, name=f"tension-{job.id}", daemon=True,
                         args=(job, utilisateurs, duree_s, pages, identifiants, autorise_par)).start()
        return job

    def _executer(self, job, utilisateurs, duree_s, pages, identifiants, autorise_par) -> None:
        def suivi(etat):
            job.etat = etat
        try:
            job.resultat = self.runner(job.url, utilisateurs, duree_s, pages=pages, identifiants=identifiants,
                                       autorise_par=autorise_par, dossier_rapports=self.dossier,
                                       journal=job.journal.append, arret=job.arret, suivi=suivi)
            job.dossier = Path(job.resultat["dossier"])
            job.statut = "termine"
        except Exception as exc:  # page de départ en erreur, disque plein... : la page affiche la phrase
            job.statut, job.erreur = "erreur", str(exc).strip()[:300] or exc.__class__.__name__
        finally:
            job.fin = time.monotonic()
