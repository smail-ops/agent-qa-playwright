"""Les blancs d'un cas de test : « <mot de passe> », « <bouton de création de ticket> ».

Un cas proposé par l'IA peut contenir ce qu'elle ne savait pas : un mot de passe qu'on ne lui donne jamais, un
libellé que le relevé du site ne montrait pas. Elle l'écrit entre chevrons. Lancé tel quel, un tel cas ne prouve
rien : l'agent tape « <mot de passe> » dans le champ, le site refuse, et le verdict accuse l'application.

Le programme reconnaît donc ces blancs, sans IA :

- un cas qui en contient n'est pas lancé, et Alfred dit lesquels compléter (runner.py, alfred/server.py) ;
- dans une proposition, le blanc du mot de passe devient un secret du site, {secret:MOT_DE_PASSE_SITE} : la page
  en demandera la valeur au testeur, une fois, et elle n'ira ni dans le cas ni vers l'IA (coffre.py).

Un blanc, c'est des chevrons hors des guillemets, autour de mots. Entre guillemets, les chevrons sont une donnée
de test (« <script>alert(1)</script> »). « < 10 » et une balise HTML (<h1>, <input type="text">) n'en sont pas.
"""

from __future__ import annotations

import re

from .coffre import _KEYWORD, _NOM_DE_SECRET, _QUOTED, ENV_PREFIX, site_name

_BLANC = re.compile(r"<([^<>\n]{1,60})>")
_MOTS = re.compile(r"[^\W\d_][\w'’ .-]*")  # des mots : une lettre d'abord, ni « = », ni « / », ni guillemet
_BALISES = frozenset(
    "a abbr article aside audio b body br button canvas caption code dd div dl dt em fieldset footer form h1 h2 h3 h4 h5 h6 "
    "head header hr html i iframe img input label legend li link main nav ol optgroup option p pre script section select small "
    "span strong style svg table tbody td textarea tfoot th thead title tr u ul video".split())
# « <mot de passe> », « <le mot de passe du compte de test> », « <password> » : le mot de passe du compte, rien d'autre.
# « <mot de passe incorrect> » n'en est pas : y mettre le vrai mot de passe fausserait le test.
_LE_MOT_DE_PASSE = re.compile(r"(?:le\s+)?(?:mot de passe|password|mdp)(?:\s+(?:valide|correct))?"
                              r"(?:\s+d[ue]\s+(?:compte|test|l'utilisateur)(?:\s+de\s+test)?)?", re.IGNORECASE)
MAX_CITES = 5  # blancs nommés dans une phrase : au-delà, « et 3 autres »
MAX_NOM = 40  # longueur d'un nom de secret (coffre._NOM_DE_SECRET)


def _hors_guillemets(line: str) -> list[re.Match]:
    cites = [(match.start(), match.end()) for match in _QUOTED.finditer(line)]
    return [match for match in _BLANC.finditer(line) if not any(start <= match.start() < end for start, end in cites)]


def _est_un_blanc(contenu: str) -> bool:
    contenu = contenu.strip()
    if not _MOTS.fullmatch(contenu):
        return False  # « < 10 », <input type="text">, </div>
    return contenu.lower() not in _BALISES  # <h1>, <div> : des balises dont parle le cas


def trouver(texte: str) -> list[str]:
    """Les blancs du texte, dans l'ordre, une fois chacun."""
    trouves: list[str] = []
    for line in texte.splitlines():
        for match in _hors_guillemets(line):
            if _est_un_blanc(match.group(1)) and match.group(0) not in trouves:
                trouves.append(match.group(0))
    return trouves


def _liste(noms: list[str]) -> str:
    cites, reste = noms[:MAX_CITES], len(noms) - MAX_CITES
    if reste > 0:
        return ", ".join(cites) + f" et {reste} autre{'s' if reste > 1 else ''}"
    return cites[0] if len(cites) == 1 else ", ".join(cites[:-1]) + f" et {cites[-1]}"


def phrase(trouves: list[str]) -> str:
    """Ce que dit Alfred d'un cas à trous, et quoi faire. Vide s'il n'y a aucun blanc."""
    if not trouves:
        return ""
    conseil = "Pour un mot de passe, écrivez {secret:NOM} : Alfred vous demandera sa valeur."
    if len(trouves) == 1:
        return (f"Cas à compléter : il contient un blanc, {trouves[0]}. Remplacez-le par sa vraie valeur dans le cas, "
                f"puis relancez. {conseil}")
    return (f"Cas à compléter : il contient {len(trouves)} blancs, {_liste(trouves)}. Remplacez chacun par sa vraie "
            f"valeur dans le cas, puis relancez. {conseil}")


def constat(trouves: list[str]) -> str:
    """Le même constat, pour l'encadré « Ce que je propose »."""
    if len(trouves) == 1:
        return f"Le cas contient un blanc entre chevrons : {trouves[0]}."
    return f"Le cas contient {len(trouves)} blancs entre chevrons : {_liste(trouves)}."


def secret_du_site(url: str) -> str:
    """Le nom du secret qui garde le mot de passe du compte de test de ce site : MOT_DE_PASSE_EXEMPLE_TEST."""
    nom = (ENV_PREFIX + site_name(url))[:MAX_NOM].rstrip("_")
    return nom if _NOM_DE_SECRET.fullmatch(nom) else ENV_PREFIX + "SITE"


def poser_le_secret(texte: str, url: str) -> str:
    """Le texte d'une proposition, avec le secret du site à la place du blanc du mot de passe.

    Les autres blancs restent : un mauvais mot de passe voulu par le test, un libellé inconnu. Au testeur de les
    compléter, Alfred les lui signale.
    """
    if not texte or "<" not in texte:
        return texte
    repere = "{secret:" + secret_du_site(url) + "}"
    lignes = []
    for line in texte.split("\n"):
        for match in reversed(_hors_guillemets(line)):
            if _LE_MOT_DE_PASSE.fullmatch(match.group(1).strip()) and _KEYWORD.search(match.group(1)):
                line = line[:match.start()] + repere + line[match.end():]
        lignes.append(line)
    return "\n".join(lignes)
