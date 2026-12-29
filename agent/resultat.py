"""Le résultat d'une exécution, lisible par un programme : resultat.json dans le dossier du rapport.

Alfred s'en sert pour répondre aux questions sur les tests (« quels tests ont
échoué aujourd'hui ? », « pourquoi le dernier test a échoué ? »), et une
intégration continue peut le lire sans analyser le rapport Markdown.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import couverture
from .libelles import action_label

if TYPE_CHECKING:
    from .runner import RunResult, Step

FILE = "resultat.json"
VERSION = 2  # 2 : les étapes, avec leur temps
_FOLDER_DATE = re.compile(r"^(\d{8}-\d{6})_")


def _etat(step: Step) -> str:
    """verifie ou echec pour une vérification ; ok ou erreur pour une action. (etapes y ajoute sans_effet.)"""
    if step.result.check is not None:
        return "verifie" if step.result.check else "echec"
    return "ok" if step.result.ok else "erreur"


def etapes(run: RunResult) -> list[dict]:
    """Chaque étape comme la dirait un testeur, avec son résultat, sa capture et où son temps est parti (en secondes)."""
    from .report import _target  # la cible technique (sélecteur), pour l'annexe du rapport

    ignorees = couverture.sans_effet(run)  # en échec, sans compter dans le verdict : ni un échec, ni une preuve
    cache = run.coffre.hide if run.coffre is not None else str  # jamais un mot de passe du cas, même dans un message d'erreur
    return [{
        "numero": step.number,
        "action": step.action.name if step.action else None,
        "libelle": cache(action_label(step.action, step.result.element, step.result.target)),
        "resultat": "sans_effet" if step.number in ignorees else _etat(step),
        "detail": cache(step.result.detail or ""),
        "raison": cache(step.action.reason if step.action else ""),
        "technique": cache(_target(step).replace("`", "").strip()),
        "capture": step.screenshot,
        "vu": step.vu,  # la capture qu'Oracle a reçue à cette étape, données personnelles cachées (None : aucune n'est partie)
        "source": step.source,  # memoire : rejouée sans IA ; programme : faite par le programme (bandeau de cookies)
        "debut_s": round(step.debut_s, 2), "observation_s": round(step.observation_s, 2),
        "ia_s": round(step.ia_s, 2), "action_s": round(step.action_s, 2),
    } for step in run.steps]


def summary(run: RunResult) -> dict:
    """L'essentiel d'une exécution : statut, conclusion, vérifications en échec, diagnostic, fichiers produits, étapes."""
    files = {
        "rapport": run.report_path, "rapport_html": run.html_path, "pytest": run.script_path, "robot": run.robot_path,
        "gherkin": run.feature_path, "robot_bdd": run.bdd_path, "anomalie": run.anomaly_path,
        "anomalie_html": run.anomaly_html_path,
        "postman": run.postman_path, "postman_environnement": run.postman_env_path,
    }
    return {
        "version": VERSION,
        "titre": run.case.title,
        "url": run.case.url,
        "priorite": run.case.priorite,  # haute, moyenne ou basse, si le cas le dit : pour la synthèse du chef de projet
        "exigence": run.case.exigence,
        "statut": run.status,
        "conclusion": run.summary,
        # Chaque résultat attendu du cas : prouvé, en échec ou non vérifié, à quelles étapes et par quoi (couverture.py)
        "resultats_attendus": [{"numero": ligne.attendu.numero, "texte": ligne.attendu.texte, "etat": ligne.etat,
                                "etapes": ligne.etapes, "preuve": ligne.preuve, "par_ia": ligne.par_ia}
                               for ligne in couverture.du_run(run)],
        "debut": run.started_at.isoformat(timespec="seconds"),
        "duree_s": round(run.duration_s, 1),
        "modele": f"{run.provider} ({run.model})",
        "appels_modele": run.model_calls,
        "etapes_rejouees_depuis_la_memoire": run.memory_replayed,
        # Oracle, l'agent de vision : à quelles étapes une capture est partie à l'IA, et à quel modèle (None : jamais)
        "oracle": {"modele": run.oracle, "etapes": list(run.regards)} if getattr(run, "regards", None) else None,
        "navigateur": run.navigateur,
        "appareil": run.appareil,
        "valeur_unique": run.unique,
        "solutions": list(getattr(run, "solutions", None) or []),  # ce qui a été réglé ou appliqué avant ce test
        # Après un blocage ou un échec : ce qui a coincé et ce qui est proposé (solutions.py)
        "solutions_proposees": [solution.to_dict() for solution in getattr(run, "proposees", None) or []],
        "interruption": run.interruption,  # quota_jour, quota, modele, refus, arret, session, site : à relancer, pas un verdict
        "verifications_reussies": sum(1 for step in run.checks if step.result.check),
        "verifications_echouees": [step.result.detail for step in couverture.echecs(run)],
        "diagnostic": run.diagnosis,
        "fichiers": {name: path.name for name, path in files.items() if path is not None},
        "etapes": etapes(run),
        # La dernière réponse du modèle (sa conclusion) : elle prend du temps sans être une étape
        "conclusion_ia": {nom: round(valeur, 2) for nom, valeur in run.conclusion.items()} if run.conclusion else None,
    }


def write_result(run: RunResult) -> Path:
    path = run.out_dir / FILE
    path.write_text(json.dumps(summary(run), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _from_report(folder: Path) -> dict | None:
    """Rapport d'avant resultat.json : le titre, le statut et la conclusion suffisent."""
    try:
        text = (folder / "rapport.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    title = re.search(r"^# Rapport : (.+)$", text, flags=re.MULTILINE)
    status = re.search(r"^\| Statut \| \*\*\S+ (PASS|FAIL|BLOQU[EÉ])\*\* \|", text, flags=re.MULTILINE)
    if not title or not status:
        return None
    conclusion = re.search(r"^\*\*Conclusion :\*\* (.*)$", text, flags=re.MULTILINE)
    stamp = _FOLDER_DATE.match(folder.name)
    started = datetime.strptime(stamp.group(1), "%Y%m%d-%H%M%S").isoformat() if stamp else ""
    return {"titre": title.group(1).strip(), "statut": status.group(1).replace("É", "E"),
            "conclusion": conclusion.group(1).strip() if conclusion else "", "debut": started}


def read_results(reports_dir: str | Path, limit: int = 15) -> list[dict]:
    """Les dernières exécutions, de la plus récente à la plus ancienne (le nom du dossier commence par la date)."""
    folders = [p for p in Path(reports_dir).glob("*") if p.is_dir() and _FOLDER_DATE.match(p.name)]
    results = []
    for folder in sorted(folders, key=lambda p: p.name, reverse=True):
        try:
            data = json.loads((folder / FILE).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            data = _from_report(folder)
        if isinstance(data, dict) and data.get("titre") and data.get("statut"):
            results.append({**data, "dossier": folder.name})
        if len(results) >= limit:
            break
    return results
