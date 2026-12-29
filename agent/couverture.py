"""Ce qui prouve un résultat attendu : le verdict ne se contente plus d'une vérification vraie, il en veut une par résultat.

Avant, « Réussi » demandait une seule vérification vraie, choisie par le modèle : vérifier un détail sans rapport
suffisait, même quand aucun résultat attendu n'était vrai. Le programme regarde maintenant chaque ligne de
« Résultats attendus » (testcase.py) et cherche ce qui la prouve.

Quatre preuves, de la plus forte à la plus faible :

- TEXTE : le testeur a écrit un texte entre guillemets, et une vérification vraie cherche ce texte-là, en entier
  (une partie ne compte pas, même longue). Le modèle n'a rien à déclarer : c'est le programme qui recoupe. Une
  absence ne prouve pas un affichage (ni l'inverse), et l'adresse de la page ne se prouve que par check_url ;
- ELEMENT : le modèle dit quel résultat il vérifie (champ « resultat »), et l'élément vérifié porte le nom que le
  testeur a écrit entre guillemets (« La case « Lettre » est cochée »). L'état vérifié doit être celui que la ligne
  attend : ni son contraire, ni un état d'une autre nature (une case « active » n'est pas « cochée ») ;
- NOMBRE : la ligne n'a pas de guillemets mais cite un nombre (« Le panier contient 3 articles »). Le modèle dit
  quel résultat il vérifie, et sa vérification doit chercher ce nombre ;
- DECLAREE : la ligne ne cite ni texte ni nombre (« Le champ Code postal est vide »). Le programme n'a rien à
  recouper : il note ce que le modèle déclare, et le rapport le dit.

Un résultat qui ne se voit qu'à l'œil (« Chaque produit a sa propre image ») va à Oracle. Quand le modèle lui soumet
la ligne du testeur telle quelle, le programme la reconnaît sans rien demander de plus. Cela reste un avis d'IA.

Une ligne qui cite plusieurs textes demande que chacun soit retrouvé : la moitié d'un résultat n'est pas le résultat
(« Le panier contient « Sac » et « Lampe » », avec le seul « Sac » vérifié, reste à prouver). Le nom de l'élément
vérifié compte pour un de ces textes : dans « Le champ « Prénom » contient « Alfred » », chercher « Alfred » dans le
champ qui s'appelle « Prénom » retrouve les deux.

Ce que le programme ne sait pas faire : comprendre une phrase. Il retrouve les textes cités, pas ce que la ligne en
dit (« en rouge », « en premier », « après le tri »). Et pour une ligne sans guillemets, c'est le modèle qui dit
quelle vérification la prouve. Écrire entre guillemets ce que la page doit montrer donne la preuve la plus forte.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .actions import STATE_LABELS

if TYPE_CHECKING:
    from .runner import Step
    from .testcase import Attendu

TEXTE, ELEMENT, NOMBRE, DECLAREE = "texte", "element", "nombre", "declaree"
_FORCE = {TEXTE: 4, ELEMENT: 3, NOMBRE: 2, DECLAREE: 1}
VERIFIE, EN_ECHEC, NON_VERIFIE = "verifie", "en_echec", "non_verifie"

# Ce que chaque vérification cherche : c'est là que le texte du testeur doit se retrouver
_CONTENU = {"check_text": "text", "check_url": "contains", "check_count": "text", "check_value": "value",
            "check_visual": "expected"}
_ADRESSE = re.compile(r"\bURL\b|\badresse\b", re.IGNORECASE)
_GUILLEMETS = re.compile(r"«[^«»]*»|\"[^\"]*\"|“[^”]*”")
# L'état qu'une ligne attend d'un élément, du plus précis au plus simple. Un état nié est l'état contraire (« n'est pas
# grisé » : actif), et « décochée » contient « cochée » : ce qui est reconnu est retiré de la ligne avant de chercher la suite.
_NIE = r"\b(?:non|pas|plus)\s+"
_ETATS = tuple((etat, re.compile(motif, re.IGNORECASE)) for etat, motif in (
    ("checked", _NIE + r"décoch"),
    ("unchecked", r"\bdécoch|" + _NIE + r"coch"),
    ("checked", r"\bcoch"),
    ("enabled", _NIE + r"(?:gris|désactiv|inacti[fv]|indisponible)"),
    ("disabled", r"\bgris|\bdésactiv|\binacti[fv]|\bindisponible|" + _NIE + r"(?:acti[fv]|cliquable|disponible|utilisable)"),
    ("enabled", r"\bacti[fv]|\bcliquable|\bdisponible|\butilisable"),
))
MIN_PHRASE = 12  # caractères : plus courte, une ligne ne se reconnaît pas à coup sûr dans la phrase donnée à Oracle


def _norme(texte: object) -> str:
    return " ".join(str(texte).replace("’", "'").split()).casefold()


def _en_entier(attendu: str, cherche: str) -> bool:
    """Le texte est dans ce que la vérification cherche, sans être le milieu d'un mot ou d'un nombre : « 2 » n'est pas
    dans « 12 articles » ni dans « 2,50 € », « OK » n'est pas dans « BOOK NOW »."""
    avant = r"(?<!\w)" if attendu[0].isalnum() else ""
    avant += r"(?<!\d[.,])" if attendu[0].isdigit() else ""
    apres = r"(?!\w)" if attendu[-1].isalnum() else ""
    apres += r"(?![.,]\d)" if attendu[-1].isdigit() else ""
    return re.search(avant + re.escape(attendu) + apres, cherche) is not None


def _retrouve(litteral: str, contenu: object) -> bool:
    """Le texte du testeur est-il ce que la vérification cherche ? Le même texte, ou un texte qui le contient en entier.

    Une partie du texte ne compte pas, même longue : sur une page qui affiche « Votre message a bien été envoyer »,
    chercher « Votre message a bien été envoy » passe, et ne prouve pas « Votre message a bien été envoyé ».
    """
    return _en_entier(_norme(litteral), _norme(contenu))


def numero_vise(step: Step) -> int | None:
    """Le résultat attendu que le modèle dit vérifier (champ « resultat » de l'action), ou None."""
    numero = step.action.args.get("resultat") if step.action is not None else None
    return numero if isinstance(numero, int) and not isinstance(numero, bool) else None


def _contenus(step: Step) -> list:
    action = step.action
    if action.name == "check_order":
        return list(action.args.get("texts") or [])
    if action.name == "check_value" and action.args.get("regex"):
        return []  # un motif n'est pas le texte du testeur
    cle = _CONTENU.get(action.name)
    return [action.args[cle]] if cle and action.args.get(cle) is not None else []


def _absence(step: Step) -> bool:
    """La vérification constate qu'un texte n'est pas là : « absent », ou un nombre d'apparitions de zéro."""
    args = step.action.args
    return bool(args.get("absent")) or (step.action.name == "check_count" and args.get("count") == 0)


def _hors_guillemets(attendu: Attendu) -> str:
    return _GUILLEMETS.sub(" ", attendu.texte)


def _parle_d_adresse(attendu: Attendu) -> bool:
    return bool(_ADRESSE.search(_hors_guillemets(attendu)))


def _cherche_le_texte(attendu: Attendu, step: Step) -> bool:
    return any(_retrouve(litteral, contenu) for litteral in attendu.litteraux for contenu in _contenus(step))


def _mauvais_genre(attendu: Attendu, step: Step) -> bool:
    """L'adresse de la page ne se prouve que par check_url, et check_url ne prouve que l'adresse. Une ligne qui parle
    des deux (« la page « X » s'affiche et l'URL contient « y » ») accepte l'un et l'autre."""
    adresse, par_adresse = _parle_d_adresse(attendu), step.action.name == "check_url"
    if par_adresse:
        return not adresse
    return adresse and len(attendu.litteraux) == 1 and step.action.name != "check_visual"


def _mauvais_sens(attendu: Attendu, step: Step) -> str:
    """« absence » : la vérification constate une absence, la ligne attend un affichage. « presence » : l'inverse.
    Une ligne négative à plusieurs textes mêle souvent les deux (« contient « a » et ne contient pas « b » ») : rien à dire."""
    if step.action.name == "check_visual":
        return ""  # Oracle juge une phrase entière
    if _absence(step):
        return "" if attendu.negatif else "absence"
    return "presence" if attendu.negatif and len(attendu.litteraux) == 1 else ""


def _etats_attendus(attendu: Attendu) -> set[str]:
    """Les états que la ligne attend d'un élément : coché, décoché, actif, grisé. Vide si elle n'en parle pas."""
    ligne, attendus = _hors_guillemets(attendu), set()
    for etat, motif in _ETATS:
        if motif.search(ligne):
            attendus.add(etat)
        ligne = motif.sub(" ", ligne)
    return attendus


def _etat_contredit(attendu: Attendu, step: Step) -> bool:
    """La ligne attend un autre état que celui qui a été vérifié : son contraire (« est cochée », vérifié « décoché »),
    ou un état d'une autre nature (« est cochée », vérifié « actif » : vrai, et sans rapport). Une ligne qui ne parle
    d'aucun état n'a rien à redire."""
    attendus = _etats_attendus(attendu)
    return step.action.name == "check_state" and bool(attendus) and step.action.args.get("state") not in attendus


def _absence_attendue(attendu: Attendu) -> bool:
    """La ligne attend qu'une chose ne soit plus là (« « Lundi 10 h » ne s'affiche plus »), et pas qu'un élément
    change d'état (« n'est plus grisé »). Vérifier l'état ou le contenu de l'élément de ce nom, c'est constater qu'il est là."""
    return attendu.negatif and len(attendu.litteraux) == 1 and not _etats_attendus(attendu)


def _porte_ce_nom(litteral: str, nom: str) -> bool:
    ecrit = _norme(litteral)
    return ecrit == nom or (len(nom) >= 4 and len(ecrit) >= 4 and (nom in ecrit or ecrit in nom))


def _cherche_un_nombre(attendu: Attendu, step: Step) -> bool:
    """La vérification cherche-t-elle un des nombres de la ligne ? « 3 » n'est pas dans « 13 », et « 32,39 » vaut « 32.39 »."""
    cherches = [str(contenu).replace(",", ".") for contenu in _contenus(step)]
    if step.action.name == "check_count":
        cherches.append(str(step.action.args.get("count")))
    return any(re.search(rf"(?<![\d.]){re.escape(nombre.replace(',', '.'))}(?![\d]|\.\d)", cherche)
               for nombre in attendu.nombres for cherche in cherches)


def _sans_le_nombre(attendu: Attendu, step: Step) -> bool:
    """La ligne cite un nombre, la vérification a une valeur à comparer, et ce nombre n'y est pas."""
    a_une_valeur = bool(_contenus(step)) or step.action.name == "check_count"
    return bool(attendu.nombres) and a_une_valeur and not _cherche_un_nombre(attendu, step)


def _element_nomme(litteral: str, step: Step) -> bool:
    """La vérification porte sur un élément qui porte ce nom, écrit par le testeur. Seules celles qui regardent
    l'état d'un élément ou son contenu (check_state, check_value) ont un élément."""
    element = step.result.element
    return element is not None and _porte_ce_nom(litteral, _norme(element.label()))


def _nomme_l_element(attendu: Attendu, step: Step) -> bool:
    """L'élément vérifié porte un nom que le testeur a écrit entre guillemets. Cela ne retrouve que ce nom : dans
    « Le champ « Prénom » contient « Alfred » », « Alfred » reste à retrouver (voir _des_textes)."""
    return any(_element_nomme(litteral, step) for litteral in attendu.litteraux)


def _phrase_du_testeur(attendu: Attendu, step: Step) -> bool:
    """Oracle a jugé le résultat attendu tel que le cas l'écrit : la ligne entière est dans la phrase qu'il a reçue
    (« expected », que seule check_visual porte)."""
    ligne = _norme(attendu.texte).rstrip(" .!")
    return len(ligne) >= MIN_PHRASE and ligne in _norme(step.action.args.get("expected", ""))


def _genre(attendu: Attendu, step: Step) -> str | None:
    """Ce que cette vérification dit de ce résultat, quelle que soit son issue : TEXTE, ELEMENT, NOMBRE, DECLAREE, ou
    None (rien). Vraie, elle le prouve ; fausse, elle le met en échec. La même règle pour les deux : une vérification
    qui n'aurait rien prouvé ne condamne rien non plus."""
    if _cherche_le_texte(attendu, step) and not _mauvais_genre(attendu, step) and not _mauvais_sens(attendu, step):
        return TEXTE
    if _phrase_du_testeur(attendu, step):  # la ligne même du testeur, soumise à Oracle : le programme la reconnaît
        return TEXTE
    if numero_vise(step) != attendu.numero or _etat_contredit(attendu, step):
        return None
    if not attendu.litteraux:
        if _sans_le_nombre(attendu, step):
            return None
        return NOMBRE if attendu.nombres and _cherche_un_nombre(attendu, step) else DECLAREE
    return ELEMENT if _nomme_l_element(attendu, step) and not _absence_attendue(attendu) else None


def preuve(attendu: Attendu, step: Step) -> str | None:
    """Ce que cette étape prouve de ce résultat : TEXTE, ELEMENT, NOMBRE, DECLAREE, ou None (rien)."""
    if step.action is None or step.result.check is not True:
        return None
    return _genre(attendu, step)


def _textes_du_cas(cas: str) -> list[str]:
    """Ce que le testeur a écrit entre guillemets, partout dans le cas : les données des étapes comme les textes attendus."""
    return [_norme(cite[1:-1]) for cite in _GUILLEMETS.findall(cas) if cite[1:-1].strip()]


def _devine(step: Step, cas: str) -> bool:
    """Le modèle cherche dans la page, ou dans son adresse, un texte que le cas ne cite nulle part : il l'a deviné.
    Ne pas le trouver ne dit rien (le site écrit peut-être son message autrement). Sans le texte du cas, le programme
    ne sait pas d'où vient le texte cherché : il ne se prononce pas."""
    if not cas or step.action.name not in ("check_text", "check_url") or _absence(step):
        return False
    cherches = [_norme(contenu) for contenu in _contenus(step)]
    return not any(_en_entier(connu, cherche) or cherche in connu for cherche in cherches for connu in _textes_du_cas(cas))


def _retrouve_par(attendu: Attendu, step: Step, litteral: str) -> str | None:
    """Ce que cette étape retrouve d'un des textes de la ligne.

    TEXTE : le programme le recoupe seul. Elle cherche ce texte, ou elle cherche un autre texte de la ligne dans
    l'élément qui porte ce nom. ELEMENT : elle porte sur l'élément de ce nom, et c'est le modèle qui la rattache à la
    ligne (« resultat »). None : elle ne dit rien de ce texte.
    """
    genre = preuve(attendu, step)
    if genre == TEXTE:
        cherche = any(_retrouve(litteral, contenu) for contenu in _contenus(step))
        return TEXTE if cherche or _element_nomme(litteral, step) else None
    return ELEMENT if genre == ELEMENT and _element_nomme(litteral, step) else None


def _cite(litteraux: tuple[str, ...]) -> str:
    return " ou ".join(f"« {litteral} »" for litteral in litteraux)


def cite_et(litteraux: tuple[str, ...]) -> str:
    """« A », « A » et « B », « A », « B » et « C »."""
    cites = [f"« {litteral} »" for litteral in litteraux]
    return cites[0] if len(cites) == 1 else f"{', '.join(cites[:-1])} et {cites[-1]}"


def _remarque_sur_un_echec(attendu: Attendu, step: Step, cas: str) -> tuple[str, str] | None:
    """Le modèle dit vérifier ce résultat, la vérification est fausse, et pourtant elle ne le met pas en échec :
    (pourquoi, quoi faire). None : rien à redire, elle compte."""
    if _met_en_echec(attendu, step, cas):
        return None
    debut = f"Cette vérification a échoué, mais elle ne dit rien du résultat {attendu.numero} : "
    if _etat_contredit(attendu, step):
        return f"{debut}le cas n'attend pas cet état ({STATE_LABELS[step.action.args['state']]}).", ""
    if _absence_attendue(attendu) and _nomme_l_element(attendu, step):
        return (f"{debut}le cas attend l'absence de {_cite(attendu.litteraux)}, et cet élément est là.",
                "Utilise check_text avec \"absent\": true.")
    if _cherche_le_texte(attendu, step):
        if _mauvais_genre(attendu, step):
            if _parle_d_adresse(attendu):
                return f"{debut}le cas parle de l'adresse de la page.", "Utilise check_url."
            return f"{debut}le cas attend que {_cite(attendu.litteraux)} s'affiche dans la page, pas dans son adresse.", ""
        if _mauvais_sens(attendu, step) == "absence":  # « absent » trouvé faux : le texte est là, comme le cas l'attend
            return f"{debut}le cas attend que {_cite(attendu.litteraux)} soit là, et le trouver va dans son sens.", "Pour le prouver, retire \"absent\"."
        return (f"{debut}le cas attend l'absence de {_cite(attendu.litteraux)}, et ne pas le trouver va dans son sens.",
                "Pour le prouver, ajoute \"absent\": true.")
    if not attendu.litteraux:
        if _sans_le_nombre(attendu, step):
            return f"{debut}le cas y attend {' ou '.join(attendu.nombres)}.", "Vérifie cette valeur."
        return (f"{debut}le cas ne cite pas ce texte, et ne pas le trouver ne prouve rien.",
                "Lis la page : vérifie un texte qu'elle affiche vraiment, ou soumets la ligne à Oracle avec check_visual.")
    return f"{debut}le cas y attend {_cite(attendu.litteraux)}.", "Vérifie ce texte, tel que le cas l'écrit."


def _remarque(attendu: Attendu, step: Step, cas: str = "") -> tuple[str, str] | None:
    """Le modèle dit vérifier ce résultat, et sa vérification ne dit pourtant rien de lui : vraie, elle ne le prouve
    pas ; fausse, elle ne le met pas en échec. (pourquoi, quoi faire), ou None : rien à redire."""
    if step.action is None or step.result.check is None or numero_vise(step) != attendu.numero:
        return None
    if step.result.check is False:
        return _remarque_sur_un_echec(attendu, step, cas)
    if preuve(attendu, step):
        return None
    debut = f"Cette vérification est vraie, mais elle ne prouve pas le résultat {attendu.numero} : "
    if _etat_contredit(attendu, step):
        return f"{debut}le cas n'attend pas cet état ({STATE_LABELS[step.action.args['state']]}).", ""
    if _absence_attendue(attendu) and _nomme_l_element(attendu, step):
        return (f"{debut}le cas attend l'absence de {_cite(attendu.litteraux)}, et cet élément est là.",
                "Utilise check_text avec \"absent\": true.")
    if _cherche_le_texte(attendu, step):
        if _mauvais_genre(attendu, step):
            if _parle_d_adresse(attendu):
                return f"{debut}le cas parle de l'adresse de la page.", "Utilise check_url."
            return f"{debut}le cas attend que {_cite(attendu.litteraux)} s'affiche dans la page, pas dans son adresse.", ""
        if _mauvais_sens(attendu, step) == "absence":
            return f"{debut}le cas attend que {_cite(attendu.litteraux)} soit là, pas son absence.", ""
        return f"{debut}le cas attend l'absence de {_cite(attendu.litteraux)}.", "Ajoute \"absent\": true."
    if not attendu.litteraux:
        return f"{debut}le cas y attend {' ou '.join(attendu.nombres)}.", "Vérifie cette valeur."
    return f"{debut}le cas y attend {_cite(attendu.litteraux)}.", "Vérifie ce texte, tel que le cas l'écrit."


def objection(attendu: Attendu, step: Step, cas: str = "") -> str | None:
    """Pourquoi une vérification que le modèle rattache à ce résultat ne dit rien de lui : vraie, elle ne le prouve pas ;
    fausse, elle ne le met pas en échec. None : rien à redire.

    Un constat : le modèle le lit avec le résultat de son action, et le rapport le garde.
    cas : le texte du cas, tel que le modèle le lit. Il dit si un texte cherché en vain vient du cas ou a été deviné.
    """
    remarque = _remarque(attendu, step, cas)
    return remarque[0] if remarque else None


def conseil(attendu: Attendu, step: Step, cas: str = "") -> str:
    """Ce que le modèle devrait faire après une objection. Une consigne pour lui seul : le rapport ne la reprend pas."""
    remarque = _remarque(attendu, step, cas)
    return remarque[1] if remarque else ""


def inconnu(attendus: list[Attendu], step: Step) -> str | None:
    """Le modèle vise un résultat qui n'existe pas. Un cas sans résultats numérotés n'a rien à redire."""
    numero = numero_vise(step)
    if numero is None or not attendus or 1 <= numero <= len(attendus):
        return None
    return f"Résultat attendu n° {numero} inconnu : ce cas en a {len(attendus)}, numérotés de 1 à {len(attendus)}."


def _met_en_echec(attendu: Attendu, step: Step, cas: str = "") -> bool:
    """Une vérification fausse dit-elle que ce résultat n'est pas là ? Oui si, vraie, elle l'aurait prouvé : elle
    cherchait le texte du testeur dans le bon sens (le texte attendu qui manque, le texte interdit qui est là), ou le
    modèle visait ce résultat avec une vérification qui le concerne.

    Deux fausses alertes sont écartées. Une vérification à côté du résultat visé (un autre texte que celui du cas, un
    autre état, la présence d'un texte dont le cas attend l'absence) : elle ne dit rien de lui. Et, sur une ligne qui
    ne cite rien, un texte que le modèle a deviné et n'a pas trouvé : son absence ne prouve rien.
    """
    if step.action is None or step.result.check is not False:
        return False
    genre = _genre(attendu, step)
    return genre is not None and not (genre == DECLAREE and _devine(step, cas))


@dataclass
class Ligne:
    """Où en est un résultat attendu : prouvé (par quoi, à quelles étapes), en échec, ou pas encore prouvé."""

    attendu: Attendu
    etat: str = NON_VERIFIE
    # Les étapes qui le prouvent, celles qui l'ont trouvé faux, ou celles qui n'en prouvent qu'une partie (manque)
    etapes: list[int] = field(default_factory=list)
    preuve: str | None = None  # la plus faible de celles dont le résultat dépend : TEXTE, ELEMENT, NOMBRE ou DECLAREE
    par_ia: bool = False  # tout le résultat, ou un de ses textes, ne tient qu'à Oracle : un avis d'IA, à confirmer
    manque: tuple[str, ...] = ()  # prouvé en partie : les textes du testeur qu'aucune vérification vraie ne retrouve


def _des_textes(attendu: Attendu, steps: list[Step]) -> Ligne:
    """Une ligne qui cite des textes : chacun doit être retrouvé par une vérification vraie."""
    retrouves = {litteral: [(step, genre) for step in steps if (genre := _retrouve_par(attendu, step, litteral))]
                 for litteral in attendu.litteraux}
    etapes = sorted({step.number for trouves in retrouves.values() for step, _ in trouves})
    manque = tuple(litteral for litteral, trouves in retrouves.items() if not trouves)
    if not etapes or manque:
        return Ligne(attendu, NON_VERIFIE, etapes, manque=manque if etapes else ())
    seul = all(any(genre == TEXTE for _, genre in trouves) for trouves in retrouves.values())
    par_ia = any(all(step.result.by_ai for step, _ in trouves) for trouves in retrouves.values())
    return Ligne(attendu, VERIFIE, etapes, TEXTE if seul else ELEMENT, par_ia)


def _sans_texte(attendu: Attendu, steps: list[Step]) -> Ligne:
    """Une ligne sans guillemets : une vérification vraie que le modèle lui rattache, avec son nombre si elle en cite un."""
    prouvent = [(step, genre) for step in steps if (genre := preuve(attendu, step))]
    if not prouvent:
        return Ligne(attendu)
    return Ligne(attendu, VERIFIE, [step.number for step, _ in prouvent], max((genre for _, genre in prouvent), key=_FORCE.get),
                 all(step.result.by_ai for step, _ in prouvent))


def bilan(attendus: list[Attendu], steps: list[Step], cas: str = "") -> list[Ligne]:
    """Un état par résultat attendu. Une vérification fausse l'emporte : le résultat est en échec, même vérifié ensuite.

    cas : le texte du cas, tel que le modèle le lit (voir _devine). Sans lui, tout texte cherché en vain compte.
    """
    lignes = []
    for attendu in attendus:
        fausses = [step.number for step in steps if _met_en_echec(attendu, step, cas)]
        if fausses:
            lignes.append(Ligne(attendu, EN_ECHEC, fausses))
        else:
            lignes.append(_des_textes(attendu, steps) if attendu.litteraux else _sans_texte(attendu, steps))
    return lignes


def incomplets(attendus: list[Attendu], steps: list[Step], cas: str = "") -> list[Ligne]:
    """Les résultats attendus qui restent à prouver : aucune vérification ne les touche, ou une partie seulement
    (ligne.manque). Un résultat trouvé faux n'en est pas : c'est un échec, pas un oubli."""
    return [ligne for ligne in bilan(attendus, steps, cas) if ligne.etat == NON_VERIFIE]


def manquants(attendus: list[Attendu], steps: list[Step], cas: str = "") -> list[Attendu]:
    """Les mêmes, sans leur détail."""
    return [ligne.attendu for ligne in incomplets(attendus, steps, cas)]


def hors_cas(attendus: list[Attendu], steps: list[Step], cas: str = "") -> list[int]:
    """Les étapes dont la vérification a échoué sans mettre aucun résultat attendu en échec : un texte inventé par le
    modèle, une vérification à contresens. Elles restent dans le rapport, et ne comptent pas dans le verdict."""
    return [step.number for step in steps if step.action is not None and step.result.check is False
            and not any(_met_en_echec(attendu, step, cas) for attendu in attendus)]


def sans_effet(run) -> set[int]:
    """Les étapes d'une exécution dont la vérification a échoué sans compter dans le verdict (hors_cas). Les tests
    générés ne les rejouent pas, et les rapports ne les présentent pas comme des échecs : ce serait montrer au
    développeur un texte que la page n'a jamais eu à afficher. Un cas sans résultats attendus n'en a aucune : toute
    vérification fausse y compte."""
    attendus = list(getattr(run, "attendus", None) or [])
    return set(hors_cas(attendus, run.steps, getattr(run, "texte_lu", "") or "")) if attendus else set()


def echecs(run) -> list[Step]:
    """Les vérifications en échec qui comptent dans le verdict : celles dont parlent la fiche d'anomalie, la voix,
    Batrang et le point pour le PO."""
    ignorees = sans_effet(run)
    return [step for step in run.steps if step.result.check is False and step.number not in ignorees]


# --- Pour le lecteur du rapport ------------------------------------------------------------------

MOTS = {VERIFIE: "Prouvé", EN_ECHEC: "En échec", NON_VERIFIE: "Non vérifié"}
_PREUVES = {TEXTE: "Texte du cas retrouvé par le programme", ELEMENT: "Élément nommé par le cas, résultat désigné par l'IA",
            NOMBRE: "Résultat désigné par l'IA, nombre du cas retrouvé",
            DECLAREE: "Résultat désigné par l'IA : la ligne ne cite rien à recouper"}


def _etapes(numeros: list[int]) -> str:
    if len(numeros) == 1:
        return f"étape {numeros[0]}"
    return "étapes " + ", ".join(str(numero) for numero in numeros[:-1]) + f" et {numeros[-1]}"


def sur_avis(ligne: Ligne) -> bool:
    """Le résultat est noté prouvé sans que le programme ait rien pu recouper avec le cas : une déclaration du modèle
    sur une ligne qui ne cite rien, ou le seul avis d'Oracle sur une capture."""
    return ligne.etat == VERIFIE and (ligne.par_ia or ligne.preuve == DECLAREE)


def libelle(ligne: Ligne) -> str:
    """Ce qui prouve ce résultat, en une ligne pour le rapport."""
    if ligne.etat == NON_VERIFIE:
        if ligne.manque:
            return f"En partie ({_etapes(ligne.etapes)}) : aucune vérification ne retrouve {cite_et(ligne.manque)}"
        return "Aucune vérification ne le prouve"
    if ligne.etat == EN_ECHEC:
        return f"Vérification en échec ({_etapes(ligne.etapes)})"
    quoi = "Avis d'Oracle sur la capture, à confirmer" if ligne.par_ia else _PREUVES[ligne.preuve]
    return f"{quoi} ({_etapes(ligne.etapes)})"


def reserve(lignes: list[Ligne]) -> str:
    """Une phrase pour le lecteur quand des résultats notés prouvés ne tiennent qu'à l'avis de l'IA. Vide sinon.

    Le conseil d'écriture ne vient que pour une ligne déclarée par le pilote : ce qu'Oracle regarde (une couleur, une
    image) ne se met pas entre guillemets.
    """
    avis = [ligne for ligne in lignes if sur_avis(ligne)]
    if not avis:
        return ""
    debut = f"1 résultat sur {len(lignes)} repose" if len(avis) == 1 else f"{len(avis)} résultats sur {len(lignes)} reposent"
    conseil = any(ligne.preuve == DECLAREE and not ligne.par_ia for ligne in avis)
    return f"{debut} sur l'avis de l'IA : à relire." + (
        " Pour une preuve recoupée par le programme, écrivez entre guillemets ce que la page doit montrer." if conseil else "")


def du_run(run) -> list[Ligne]:
    """Le bilan d'une exécution : où en est chaque résultat attendu que l'agent a lu."""
    return bilan(list(getattr(run, "attendus", None) or []), run.steps, getattr(run, "texte_lu", "") or "")
