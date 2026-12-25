"""Lecture d'un cas de test écrit en Markdown, dans un format proche de Squash TM.

Format attendu :

    # CT-01 Connexion avec un utilisateur valide
    URL : https://www.saucedemo.com/

    ## Étapes
    1. ...

    ## Résultats attendus
    - ...

Le programme lit le titre, l'URL, quelques lignes facultatives, et les résultats
attendus : chaque ligne de la section « Résultats attendus » est numérotée, et ce
que le testeur y écrit entre guillemets est retenu (resultats_attendus). Le verdict
s'appuie dessus : voir couverture.py. Le reste du texte est transmis tel quel au
modèle d'IA, qui l'interprète comme le ferait un testeur.

Deux lignes facultatives, placées avant les sections, servent à la synthèse pour le
chef de projet (voir synthese.py) :

    Priorité : haute                      (haute, moyenne ou basse : un cas de priorité haute non réussi bloque la livraison)
    Exigence : US-12 Payer par carte      (l'exigence ou la user story que le cas vérifie)

Deux autres servent à ne se connecter qu'une fois :

    Enregistrer la session : saucedemo    (le cas de connexion, une fois réussi, garde la session)
    Session : saucedemo                   (ce cas commence déjà connecté, avec cette session)

La session (cookies et stockage local du site) est rangée dans le dossier
sessions/, exclu de Git : elle donne accès au compte de test.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

_SESSION = re.compile(r"^\s*Session\s*:\s*(\S+)\s*$", re.MULTILINE | re.IGNORECASE)
_SAVE_SESSION = re.compile(r"^\s*Enregistrer\s+la\s+session\s*:\s*(\S+)\s*$", re.MULTILINE | re.IGNORECASE)
# « Le titre « Accounts Overview » s'affiche », « la page « Produits » s'affiche » : c'est un titre qui est attendu
_TITRE = re.compile(r"""\b(?:titre|en-t[êe]te|page)(?:\s+(?:de\s+(?:la\s+)?page|principal))?\s*[«"“]\s*([^«»"“”]+?)\s*[»"”]""", re.IGNORECASE)
SESSION_NAME = re.compile(r"[A-Za-z0-9][\w-]{0,39}")
_PRIORITE = re.compile(r"^\s*(?:Priorit[ée]|Importance)\s*:\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)
_EXIGENCE = re.compile(r"^\s*Exigence\s*:\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)
PRIORITES = ("haute", "moyenne", "basse")
_SYNONYMES = {"high": "haute", "elevee": "haute", "forte": "haute", "critique": "haute", "tres haute": "haute",
              "medium": "moyenne", "moyen": "moyenne", "normale": "moyenne",
              "low": "basse", "faible": "basse"}


# --- Résultats attendus ---------------------------------------------------------------------

_SECTION = re.compile(r"^\s*#{2,}\s*(.*?)\s*:?\s*$")
_ATTENDUS = re.compile(r"r[ée]sultats?(?:\s+attendus?)?", re.IGNORECASE)
_GHERKIN = re.compile(r"sc[ée]nario\s+gherkin", re.IGNORECASE)
_PUCE = re.compile(r"^(?:[-*•–]|\d+[.)])\s+(?:\[[ xX]?\]\s+)?")
_ALORS = re.compile(r"^(?:alors|then)\b\s*(?:que\s+|qu['’])?", re.IGNORECASE)
_ET = re.compile(r"^(?:et|mais|and|but)\b\s*(?:que\s+|qu['’])?", re.IGNORECASE)
_AVANT = re.compile(r"^(?:étant donné|etant donné|etant donne|soit|quand|lorsque|lorsqu['’]|given|when)\b", re.IGNORECASE)
_DROITS = re.compile(r"\"([^\"]+)\"|“([^”]+)”")
# Une ligne qui attend une absence : « ne s'affiche pas », « ne contient plus », « aucun message », « a disparu ».
# Cherché hors des guillemets : « Aucune commande » peut être le message attendu.
_NEGATION = re.compile(r"(?:\bne\b|\bn['’])[^.;:]*?\b(?:pas|plus|jamais|aucune?|rien|nulle part)\b|\baucune?\b|\bpas d['’e]"
                       r"|\bdispar|\babsente?s?\b|\bretirée?s?\b|\bsupprimée?s?\b|\beffacée?s?\b", re.IGNORECASE)
_NOMBRE = re.compile(r"\d+(?:[.,]\d+)*")
MAX_COURT = 100  # longueur d'un résultat cité dans une phrase (conclusion, message au modèle)


@dataclass(frozen=True)
class Attendu:
    """Une ligne de « Résultats attendus » : son numéro, son texte, et ce que le testeur y a écrit entre guillemets."""

    numero: int
    texte: str
    litteraux: tuple[str, ...] = ()
    negatif: bool = False  # la ligne attend une absence : « ne s'affiche pas », « ne contient plus »
    nombres: tuple[str, ...] = ()  # les nombres écrits hors des guillemets : « Le total est de 36.00 »

    def court(self) -> str:
        """« 2 (L'URL contient « cart ») », coupé s'il est long : pour une conclusion ou un message au modèle."""
        place = MAX_COURT - len(f"{self.numero} ()")
        texte = self.texte if len(self.texte) <= place else self.texte[: place - 1].rstrip() + "…"
        return f"{self.numero} ({texte})"


def _entre_guillemets(ligne: str) -> tuple[list[str], str]:
    """Les textes entre guillemets d'une ligne, et la ligne sans eux. Des guillemets français dans d'autres
    (« Résultats pour « clavier » : 3 produits ») donnent le texte du dehors, entier."""
    trouves, reste, debut, niveau = [], [], 0, 0
    for position, lettre in enumerate(ligne):
        if lettre == "«":
            if niveau == 0:
                debut = position + 1
            niveau += 1
        elif lettre == "»" and niveau:
            niveau -= 1
            if niveau == 0:
                trouves.append(ligne[debut:position])
        elif niveau == 0:
            reste.append(lettre)
    dehors = "".join(reste)
    trouves += [a or b for a, b in _DROITS.findall(dehors)]
    return [" ".join(texte.split()) for texte in trouves if texte.strip()], _DROITS.sub(" ", dehors)


def _attendu(numero: int, ligne: str) -> Attendu:
    litteraux, reste = _entre_guillemets(ligne)
    return Attendu(numero, ligne, tuple(dict.fromkeys(litteraux)), bool(_NEGATION.search(reste)),
                   tuple(dict.fromkeys(_NOMBRE.findall(reste))))


def resultats_attendus(text: str) -> list[Attendu]:
    """Les résultats attendus du cas, numérotés à partir de 1, dans l'ordre où le testeur les a écrits.

    En Markdown : les lignes de la section « Résultats attendus » (une puce, un numéro, ou une ligne simple ; une
    ligne en retrait continue celle du dessus). En Gherkin : les lignes « Alors », et les « Et » ou « Mais » qui les suivent.
    """
    lignes: list[str] = []
    section, apres_alors = "", False
    for brute in text.splitlines():
        titre = _SECTION.match(brute)
        if titre:
            nom = titre.group(1)
            section = "attendus" if _ATTENDUS.fullmatch(nom) else "gherkin" if _GHERKIN.fullmatch(nom) else ""
            continue
        ligne = brute.strip()
        if not ligne or not section:
            continue
        if section == "attendus":
            sans_puce = _PUCE.sub("", ligne)
            if sans_puce == ligne and brute[:1].isspace() and lignes:  # en retrait, sans puce : la suite du résultat
                lignes[-1] = f"{lignes[-1]} {ligne}"
            elif sans_puce:
                lignes.append(sans_puce)
        elif _ALORS.match(ligne):
            lignes.append(_ALORS.sub("", ligne))
            apres_alors = True
        elif _AVANT.match(ligne):
            apres_alors = False
        elif apres_alors and _ET.match(ligne):
            lignes.append(_ET.sub("", ligne))
    return [_attendu(numero, " ".join(ligne.split())) for numero, ligne in enumerate(lignes, 1)]


@dataclass
class TestCase:
    """Un cas de test : son titre, son URL de départ et son texte complet."""

    __test__ = False  # empêche pytest de prendre cette classe pour une classe de test

    title: str
    url: str
    text: str
    session: str | None = None  # le cas commence avec cette session (déjà connecté)
    save_session: str | None = None  # le cas, une fois réussi, enregistre la session sous ce nom
    priorite: str | None = None  # haute, moyenne ou basse : pour la synthèse du chef de projet
    exigence: str | None = None  # l'exigence ou la user story que le cas vérifie
    # Chasseur de bugs : le cas du testeur dont cette variante est tirée. Son terrain et ses mots de passe font foi,
    # quoi qu'ait écrit l'IA dans la variante (voir batrang.py, bornes.py et coffre.py).
    origine: TestCase | None = None

    @property
    def slug(self) -> str:
        """Version du titre utilisable dans un nom de fichier ou de fonction.

        Une variante de Batrang est rangée deux dossiers plus bas qu'un cas du testeur : ses fichiers portent un nom plus
        court, pour rester sous les 260 caractères de chemin que Windows accepte.
        """
        return slugify(self.title, 40 if self.origine is not None else 60)

    @property
    def attendus(self) -> list[Attendu]:
        """Les résultats attendus du cas, numérotés : ce que le verdict doit prouver (couverture.py)."""
        return resultats_attendus(self.text)

    def attend_un_titre(self, texte: str) -> bool:
        """Le cas parle-t-il de ce texte comme d'un titre, ou du nom d'une page ?

        Un menu contient souvent le même mot que le titre. Le programme s'en sert pour exiger un vrai titre :
        sans cela, « le titre « Comptes » s'affiche » serait vérifié par le lien « Comptes » du menu.
        """
        cherche = " ".join(texte.split()).lower()
        return any(" ".join(trouve.split()).lower() == cherche for trouve in _TITRE.findall(self.text))

    def with_url(self, url: str) -> TestCase:
        """Le même cas de test sur une autre adresse : autre site, recette, adresse IP.

        La ligne « URL : » du texte change aussi, pour que le modèle lise la bonne adresse.
        Le fichier du cas de test n'est pas modifié.
        """
        url = url.strip()
        if not re.fullmatch(r"https?://[^\s/?#]+\S*", url, flags=re.IGNORECASE):
            raise ValueError("L'adresse à tester doit commencer par http:// ou https://, par exemple https://www.saucedemo.com/")
        text = re.sub(r"^(\s*URL\s*:\s*)\S+", lambda m: m.group(1) + url, self.text, count=1,
                      flags=re.MULTILINE | re.IGNORECASE)
        return replace(self, url=url, text=text)


def session_names(text: str) -> tuple[str | None, str | None]:
    """Les lignes « Session : nom » et « Enregistrer la session : nom » du cas : (session reprise, session enregistrée)."""
    names = []
    for pattern in (_SESSION, _SAVE_SESSION):
        match = pattern.search(text)
        if match and not SESSION_NAME.fullmatch(match.group(1)):
            raise ValueError(f"Nom de session invalide : « {match.group(1)} ». Utilise des lettres, des chiffres, - ou _ "
                             "(40 caractères au plus), par exemple : Session : saucedemo")
        names.append(match.group(1) if match else None)
    return names[0], names[1]


def priorite(texte: str) -> str:
    """« Haute », « élevée » ou « high » donnent « haute ». ValueError si ce n'est pas une priorité."""
    valeur = " ".join(unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower().split())
    valeur = _SYNONYMES.get(valeur, valeur)
    if valeur not in PRIORITES:
        raise ValueError(f"Priorité inconnue : « {texte} ». Utilise haute, moyenne ou basse, par exemple : Priorité : haute")
    return valeur


def priorite_et_exigence(text: str) -> tuple[str | None, str | None]:
    """Les lignes « Priorité : » et « Exigence : » du cas, lues avant la première section (« ## »)."""
    entete = re.split(r"^\s*##", text, maxsplit=1, flags=re.MULTILINE)[0]
    trouvee, exigence = _PRIORITE.search(entete), _EXIGENCE.search(entete)
    return (priorite(trouvee.group(1)) if trouvee else None), (exigence.group(1) if exigence else None)


def slugify(text: str, max_length: int = 60) -> str:
    """Transforme « CT-01 Connexion réussie » en « ct_01_connexion_reussie »."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_text).strip("_").lower()
    return slug[:max_length].rstrip("_") or "cas_de_test"


def parse_test_case(text: str) -> TestCase:
    """Extrait le titre (première ligne « # ») et l'URL (ligne « URL : »)."""
    title_match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    url_match = re.search(r"^\s*URL\s*:\s*(\S+)", text, flags=re.MULTILINE | re.IGNORECASE)
    if not title_match:
        raise ValueError("Titre introuvable : la première ligne doit commencer par « # ».")
    if not url_match:
        raise ValueError("URL introuvable : ajoute une ligne « URL : https://... ».")
    session, save_session = session_names(text)
    niveau, exigence = priorite_et_exigence(text)
    return TestCase(title=title_match.group(1).strip(), url=url_match.group(1), text=text.strip(), session=session,
                    save_session=save_session, priorite=niveau, exigence=exigence)


def load_test_case(path: str | Path) -> TestCase:
    """Lit un fichier Markdown de cas de test."""
    return parse_test_case(Path(path).read_text(encoding="utf-8"))
