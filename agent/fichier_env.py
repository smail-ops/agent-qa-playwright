"""Le fichier .env : une seule porte pour l'écrire.

Il garde les clés d'API, les mots de passe de test, le prénom du testeur et les modèles choisis. Trois endroits
le relisaient puis l'écrasaient, chacun de son côté. Une mission qui range un mot de passe pendant qu'un réglage
s'enregistre pouvait en perdre une ligne ; un essai avec cinq écritures en même temps a laissé un fichier illisible.

Ici :

- un verrou : dans ce programme, un seul changement à la fois, lecture comprise ;
- une écriture d'un seul geste : le nouveau contenu est écrit à côté, puis prend la place de l'ancien. Un lecteur
  voit l'ancien fichier ou le nouveau, jamais la moitié, et une écriture qui échoue laisse l'ancien entier ;
- sur macOS et Linux, un fichier lisible par son seul propriétaire.

Le verrou ne vaut que dans un programme. Alfred et une campagne lancée à côté peuvent encore écrire au même instant :
le dernier l'emporte pour sa ligne, mais le fichier reste entier.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

_VERROU = threading.RLock()
ESSAIS = 20  # sous Windows, un antivirus ou la synchronisation du dossier tient parfois le fichier un instant
PAUSE_S = 0.05


def _ecrire(cible: Path, texte: str) -> None:
    """Écrit le texte dans un fichier provisoire du même dossier, puis lui fait prendre la place de la cible.

    mkstemp crée ce fichier lisible par son seul propriétaire (macOS, Linux) : le .env le devient en prenant sa place.
    """
    descripteur, provisoire = tempfile.mkstemp(prefix=".env-", suffix=".provisoire", dir=str(cible.parent))
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:  # fins de ligne du système, comme avant
            fichier.write(texte)
            fichier.flush()
            os.fsync(fichier.fileno())
        for essai in range(1, ESSAIS + 1):
            try:
                os.replace(provisoire, cible)
                return
            except PermissionError:
                if essai == ESSAIS:
                    raise
                time.sleep(PAUSE_S)
    except BaseException:
        try:
            os.unlink(provisoire)
        except OSError:
            pass
        raise


def changer(env_path: Path | str, changement: Callable[[str], str]) -> bool:
    """Applique un changement au fichier .env : changement(contenu actuel) rend le nouveau contenu.

    Vrai si le fichier a été écrit, faux s'il n'y avait rien à changer (un fichier absent n'est alors pas créé).
    Lève OSError, avec un message à montrer au testeur, si le fichier ne peut pas être lu ou écrit : rien n'a changé.
    """
    env_path = Path(env_path)
    with _VERROU:
        try:
            cible = Path(os.path.realpath(env_path))  # un .env relié par un lien : le vrai fichier change, le lien reste
            avant = cible.read_text(encoding="utf-8") if cible.exists() else ""
        except (OSError, UnicodeDecodeError) as erreur:
            raise OSError(f"Le fichier .env n'a pas pu être lu ({erreur}). Rien n'a changé.") from erreur
        apres = changement(avant)
        if apres == avant:
            return False
        try:
            _ecrire(cible, apres)
        except OSError as erreur:
            raise OSError(f"Le fichier .env n'a pas pu être écrit ({erreur}). Rien n'a changé.") from erreur
        return True


def definir(env_path: Path | str, cle: str, valeur: str | None) -> bool:
    """Donne sa valeur à une ligne « CLE=valeur », sans toucher aux autres lignes. valeur None : la ligne disparaît."""
    def changement(avant: str) -> str:
        lignes = [ligne for ligne in avant.splitlines() if not ligne.startswith(f"{cle}=")]
        if valeur is not None:
            lignes.append(f"{cle}={valeur}")
        return "\n".join(lignes) + "\n" if lignes else ""

    return changer(env_path, changement)
