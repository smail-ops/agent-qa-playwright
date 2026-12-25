"""Les bornes de l'agent : ce que le programme refuse, quoi que demande le modèle.

Le modèle lit le texte des pages qu'il teste. Une page piégée, ou seulement bavarde, peut lui dicter
« ouvre cette adresse » ou « ressaisis ton mot de passe ici ». Les consignes le lui interdisent (règle 16),
mais aucune consigne ne garantit qu'il n'obéira pas : c'est le programme qui tient la porte.

Le terrain d'un cas de test, ce sont les sites dont le testeur a écrit l'adresse (l'URL du cas, une adresse
dans une étape), plus celui où l'adresse du cas mène d'elle-même à l'ouverture (une application qui renvoie
tout de suite vers sa page de connexion). Hors de ce terrain :

- le modèle n'ouvre aucune adresse (goto). Un fichier de l'ordinateur (file:), une page interne du navigateur
  (chrome:) ou un script (javascript:) ne s'ouvrent pas non plus, sauf si c'est exactement l'adresse du cas ;
- il ne tape rien (le mot de passe comme le reste) et ne joint aucun fichier. Le document regardé est celui
  du champ : une page du terrain qui affiche le cadre (iframe) d'un autre site ne lui ouvre pas ce cadre.

Un clic du site testé peut mener ailleurs (un lien, un paiement) : l'agent y regarde, vérifie et clique, sans
rien y envoyer de son choix. Les fichiers joints ont en plus leur borne, le dossier donnees_de_test
(actions.py et browser.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .actions import Action
    from .testcase import TestCase

_PORTS = {"http": 80, "https": 443}
# La seule forme rattachée à un site : http(s)://nom:port, puis rien, ou un chemin, des paramètres, une ancre.
# Tout le reste (identifiant avant « @ », barre inversée, espace, lettre hors ASCII) ne l'est pas : un navigateur
# ne lit pas ces adresses comme Python, et l'hôte calculé ici ne serait pas celui qu'il ouvre.
_HTTP = re.compile(r"(https?)://([a-z0-9.-]+)(?::([0-9]*))?(?:[/?#].*)?", re.ASCII | re.IGNORECASE)
_WRITTEN = re.compile(r"(?<![a-z0-9])(?:https?|file)://[^\s«»\"'<>()`]+", re.IGNORECASE)  # une adresse dans le texte d'un cas
_SENDS = ("fill", "press", "upload")  # ce qui envoie au site quelque chose que le modèle a choisi
# Les deux refus de Bornes.refus(), relus par site_refuse() : à garder ensemble
_REFUS = re.compile(r"(?:Adresse|Saisie) refusée : (\S+) n'est pas (?:sur )?un site de ce cas de test")
_HOTE = re.compile(r"[a-z0-9.-]+(?::[0-9]+)?", re.ASCII)


def site(url: str) -> str:
    """Le site d'une adresse http(s) : son hôte sans « www. », avec le port s'il n'est pas celui d'usage.

    Toute autre adresse (file:, about:, ou une adresse http que le motif ne reconnaît pas) vaut pour le document
    exact, sans paramètres : rien de plus large, et elle n'est égale qu'à elle-même.
    """
    match = _HTTP.fullmatch(url or "")
    if not match:
        return (url or "").split("#", 1)[0].split("?", 1)[0]
    scheme, host, port = match.group(1).lower(), match.group(2).lower(), match.group(3)
    host = host[4:] if host.startswith("www.") else host
    return host if not port or int(port) == _PORTS[scheme] else f"{host}:{int(port)}"


def lieu(url: str) -> tuple[str, int] | None:
    """L'hôte (sans « www. ») et le port d'une adresse http(s), celui d'usage s'il n'est pas écrit.

    None pour toute autre forme d'adresse (un identifiant avant « @ », un fichier, un script) : elle ne se compare à rien.
    """
    match = _HTTP.fullmatch(url or "")
    if not match:
        return None
    scheme, host, port = match.group(1).lower(), match.group(2).lower(), match.group(3)
    return (host[4:] if host.startswith("www.") else host), (int(port) if port else _PORTS[scheme])


def site_refuse(detail: str) -> str | None:
    """Le site à la porte duquel une action a été refusée, lu dans le message de Bornes.refus(). None : autre message,
    ou une adresse qui n'est pas celle d'un site (un fichier, un script)."""
    trouve = _REFUS.match(detail or "")
    nom = site(trouve.group(1)) if trouve else ""
    return nom if _HOTE.fullmatch(nom) else None


@dataclass
class Bornes:
    """Le terrain d'un cas de test : les sites écrits par le testeur, et celui où l'adresse du cas mène."""

    sites: set[str] = field(default_factory=set)

    @classmethod
    def du_cas(cls, case: TestCase) -> Bornes:
        case = getattr(case, "origine", None) or case  # une variante écrite par une IA : le terrain du cas du testeur
        written = [case.url] + [url.rstrip(".,;:!?*_") for url in _WRITTEN.findall(case.text)]
        return cls({site(url) for url in written if url})

    def depart(self, url: str) -> None:
        """Note le site où l'adresse du cas a mené à l'ouverture, avant toute action du modèle."""
        if url:
            self.sites.add(site(url))

    def _du_cas(self) -> str:
        return ", ".join(sorted(self.sites))

    def refus(self, action: Action, lieu: str) -> str | None:
        """La raison de refuser cette action, ou None. À appeler avant de l'exécuter.

        lieu : l'adresse du document que l'action vise (la page, ou le cadre du champ).
        """
        if action.name == "goto":
            url = str(action.args.get("url", ""))
            if site(url) not in self.sites:
                return f"Adresse refusée : {url[:200]} n'est pas sur un site de ce cas de test ({self._du_cas()})."
        sends = action.name in _SENDS or (action.name == "dialog" and action.args.get("text"))
        # Une page locale ne s'ouvre que depuis une autre page locale du testeur : rien n'y part vers un autre site
        if sends and site(lieu) not in self.sites and not lieu.startswith("file:"):
            return (f"Saisie refusée : {site(lieu)[:100]} n'est pas un site de ce cas de test ({self._du_cas()}). "
                    "Hors de ces sites, l'agent ne tape rien et ne joint aucun fichier. "
                    "Si le test continue bien là, écris cette adresse dans le cas.")
        return None
