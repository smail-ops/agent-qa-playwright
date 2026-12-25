"""Relancer Alfred sans terminal : le veilleur.

`python -m alfred` (Alfred.bat, Alfred.app) lance d'abord ce petit programme, le veilleur, qui lance Alfred à son
tour et attend. Quand la page demande un redémarrage (bouton « Redémarrer », après une mise à jour), Alfred
s'arrête avec le code CODE_RELANCE : le veilleur le relance aussitôt, avec les mêmes options, et le nouvel Alfred
charge le code qui est sur le disque. Tout autre arrêt (bouton Quitter, Ctrl + C, erreur) arrête aussi le veilleur.

    terminal ── veilleur (python -m alfred) ── Alfred (python -m alfred --enfant ...)
                     │  code 75 : relancer          │  la page : POST /api/redemarrer
                     └──────────────────────────────┘

Ce que le veilleur ne fait pas : il ne lance que ce programme, avec les options de son propre lancement ; il ne
lit rien de ce que la page envoie. Il marque l'environnement d'Alfred, et un programme marqué ne lance jamais de
veilleur : un par lancement, pas de cascade. Et il n'a pas de vie propre : il tient l'entrée d'Alfred, donc si le
veilleur disparaît (fenêtre fermée, processus tué), Alfred le voit et s'arrête proprement. Personne ne reste à
tourner.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import BinaryIO

CODE_RELANCE = 75  # code de sortie d'Alfred quand la page a demandé un redémarrage
ENFANT = "--enfant"  # posé par le veilleur : ce processus est Alfred lui-même, et il sait qu'on le relancera
MARQUE = "ALFRED_SOUS_VEILLEUR"  # posée dans l'environnement d'Alfred : un veilleur le tient déjà, il n'en lancera pas d'autre
# La page est déjà ouverte : ni nouvel onglet, ni nouvelle salutation. L'ancien Alfred libère son port en s'arrêtant.
OPTIONS_DE_RELANCE = ("--no-browser", "--silencieux", "--apres-relance")


def arguments_de_relance(arguments: list[str]) -> list[str]:
    """Les options du premier lancement, plus celles d'une relance (une seule fois chacune)."""
    return list(arguments) + [option for option in OPTIONS_DE_RELANCE if option not in arguments]


def commande(arguments: list[str]) -> list[str]:
    """Ce que le veilleur lance : ce même programme, avec le même Python, et rien d'autre."""
    return [sys.executable, "-m", "alfred", ENFANT, *arguments]


def attendre(processus) -> int:
    """Le code de sortie d'Alfred. Ctrl + C arrive aux deux programmes : Alfred finit son rapport, le veilleur l'attend."""
    while True:
        try:
            return processus.wait()
        except KeyboardInterrupt:
            continue


def lancer_alfred(arguments: list[str]) -> int:
    """Lance Alfred et attend sa fin. Son entrée est un tuyau que le veilleur garde ouvert (voir veiller_le_parent)."""
    processus = subprocess.Popen(commande(arguments), stdin=subprocess.PIPE, env={**os.environ, MARQUE: "1"})
    return attendre(processus)


def sous_veilleur() -> bool:
    """Ce programme a-t-il été lancé par un veilleur ? Alors il n'en lance pas un autre : jamais de veilleurs en cascade."""
    return bool(os.environ.get(MARQUE))


def superviser(arguments: list[str], lancer: Callable[[list[str]], int] = lancer_alfred) -> int:
    """Lance Alfred, et le relance tant qu'il le demande. Renvoie le code de son dernier arrêt."""
    arguments = list(arguments)
    while True:
        code = lancer(arguments)
        if code != CODE_RELANCE:
            return code
        arguments = arguments_de_relance(arguments)


def veiller_le_parent(arreter: Callable[[], None], entree: BinaryIO | None = None) -> threading.Thread:
    """Dans Alfred : arrêter proprement si le veilleur disparaît. Son tuyau se ferme alors, et la lecture se termine."""

    def lire() -> None:
        try:
            if entree is not None:
                morceau = lambda: entree.read(4096)  # noqa: E731
            else:
                # L'entrée du programme, lue par son descripteur : un fil endormi dans sys.stdin.buffer garde son verrou,
                # et Python s'arrête alors sur une erreur fatale au lieu de rendre son code de sortie (le code de relance)
                descripteur = sys.stdin.fileno()
                morceau = lambda: os.read(descripteur, 4096)  # noqa: E731
            while morceau():
                pass  # le veilleur n'écrit rien : seule la fermeture compte
        except (OSError, ValueError, AttributeError):
            pass
        arreter()

    fil = threading.Thread(target=lire, name="veilleur", daemon=True)
    fil.start()
    return fil
