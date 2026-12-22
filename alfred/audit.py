"""Audit d'un site lancé depuis l'interface : un à la fois, suivi étape par étape, rapport servi par Alfred.

Le moteur est dans agent/audit.py. Le mot de passe de test reste en mémoire le temps de l'audit :
il n'est ni écrit, ni renvoyé à la page.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from agent import audit as moteur
from agent.smoke import ArretDemande

from .smoke import SmokeBusy, SmokeManager, _phrase_erreur


class AuditJob:
    def __init__(self, url: str):
        self.url = url
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.statut = "en_cours"  # en_cours, termine, arrete, erreur
        self.etat = moteur.Etat()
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
        donnees = {"id": self.id, "url": self.url, "statut": self.statut, "etape": self.etat.etape, "fait": self.etat.fait,
                   "total": self.etat.total, "pages": list(self.etat.pages), "erreur": self.erreur,
                   "duree_s": round((self.fin or time.monotonic()) - self.debut)}
        if self.resultat:
            comparaison = self.resultat["comparaison"]
            donnees.update({
                "verdict": self.resultat["bilan"]["verdict"], "phrase": self.resultat["phrase"], "synthese": self.resultat["synthese"],
                "bulletin": [{**b, "libelle": moteur.CONTROLES[b["controle"]]} for b in self.resultat["bulletin"]],
                "tendance": comparaison["tendance"] if comparaison else None,
                "fichiers": {nom: f"/audit/{self.id}/{fichier}" for nom, fichier in self.resultat["fichiers"].items()},
            })
        return donnees


class AuditManager(SmokeManager):
    """Même fonctionnement que le smoke test : un à la fois, fichiers servis sans sortir du dossier de l'audit."""

    def __init__(self, reports_dir: Path, runner=None):
        super().__init__(reports_dir)
        self.dossier = Path(reports_dir) / "audit"
        self.runner = runner or moteur.executer_audit

    def precedents(self) -> list[dict]:
        return moteur.lister_audits(self.dossier)

    def start(self, url: str, controles: list[str] | None = None, max_pages=5, pages: list[str] | None = None,
              identifiants: str | None = None, reference: str | None = None, visible: bool = False) -> AuditJob:
        url, controles, max_pages = moteur.verifier_demande(url, controles, max_pages, identifiants)
        moteur.trouver_reference(self.dossier, url, reference)  # référence introuvable : dit tout de suite
        with self.verrou:
            if self.en_cours():
                raise SmokeBusy("Un audit est déjà en cours : attendez la fin ou arrêtez-le.")
            job = AuditJob(url)
            while job.id in self.jobs:
                job.id += "b"
            self.jobs[job.id] = job
            self.current = job
        threading.Thread(target=self._executer, name=f"audit-{job.id}", daemon=True,
                         args=(job, controles, max_pages, pages, identifiants, reference, visible)).start()
        return job

    def _executer(self, job, controles, max_pages, pages, identifiants, reference, visible) -> None:
        def suivi(etat):
            job.etat = etat
        try:
            job.resultat = self.runner(job.url, controles, max_pages, pages=pages, identifiants=identifiants, reference=reference,
                                       visible=visible, dossier_rapports=self.dossier, journal=job.journal.append, arret=job.arret, suivi=suivi)
            job.dossier = Path(job.resultat["dossier"])
            job.statut = "termine"
        except ArretDemande as exc:
            job.statut, job.erreur = "arrete", str(exc)
        except Exception as exc:  # navigateur absent, page de départ en erreur... : la page affiche la phrase
            job.statut, job.erreur = "erreur", _phrase_erreur(exc)
        finally:
            job.fin = time.monotonic()
