"""Choix du modèle de chaque moteur, depuis l'interface : enregistré dans le fichier .env de l'ordinateur.

CLAUDE_MODEL et GEMINI_MODEL sont lus à chaque mission (agent/providers.py) et à chaque smoke test :
le nouveau choix vaut dès la mission suivante, sans relancer Alfred.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from agent.oracle import MODELES as CLES_ORACLE  # CLAUDE_ORACLE_MODEL, GEMINI_ORACLE_MODEL

CLES = {"claude": "CLAUDE_MODEL", "gemini": "GEMINI_MODEL"}
NOM = re.compile(r"[a-z0-9][a-z0-9.\-]{2,63}")

# Proposés dans la liste ; le modèle déjà enregistré y est ajouté s'il n'y figure pas.
SUGGESTIONS = {
    "claude": [
        {"id": "claude-haiku-5-5", "libelle": "Haiku 5.5 (économique)"},
        {"id": "claude-sonnet-5-6", "libelle": "Sonnet 5.6 (plus fin)"},
        {"id": "claude-opus-5-6", "libelle": "Opus 5.6 (puissant)"},
        {"id": "claude-fable-5-2", "libelle": "Fable 5.2 (le plus puissant, cher)"},
        {"id": "claude-sonnet-5-5", "libelle": "Sonnet 5.5 (précédent)"},
        {"id": "claude-opus-5-5", "libelle": "Opus 5.5 (précédent)"},
    ],
    "gemini": [
        {"id": "gemini-flash-latest", "libelle": "Gemini Flash (gratuit)"},
        {"id": "gemini-flash-lite-latest", "libelle": "Flash-Lite (plus léger)"},
        {"id": "gemini-pro-latest", "libelle": "Gemini Pro (plus fin)"},
    ],
}


def enregistrer(moteur: str, modele: str, env_path: Path, role: str = "pilote") -> str:
    """Enregistre le modèle du moteur dans le .env, sans toucher aux autres lignes (clés d'API comprises).

    role « oracle » : le modèle de l'agent de vision. Un nom vide veut dire « le même que le pilote » : sa ligne disparaît.
    """
    if role not in ("pilote", "oracle"):
        raise ValueError("Rôle inconnu : pilote ou oracle.")
    cle = (CLES if role == "pilote" else CLES_ORACLE).get(str(moteur))
    if cle is None:
        raise ValueError("Moteur inconnu : choisissez Claude ou Gemini.")
    modele = str(modele).strip()
    comme_le_pilote = role == "oracle" and not modele
    if not comme_le_pilote and not NOM.fullmatch(modele):
        raise ValueError("Nom de modèle invalide : lettres minuscules, chiffres, points et tirets.")
    lignes = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    lignes = [ligne for ligne in lignes if not ligne.startswith(f"{cle}=")]
    if comme_le_pilote:
        os.environ.pop(cle, None)
    else:
        lignes.append(f"{cle}={modele}")
        os.environ[cle] = modele
    env_path.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return modele
