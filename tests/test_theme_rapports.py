"""Les rapports (smoke, tension, audit, point de recette) portent le thème d'Alfred : fond bleu nuit à l'écran,
fond blanc à l'impression. Ils restent lisibles dans les deux cas, courbes comprises."""

import re
from datetime import datetime

import pytest

from agent import audit, synthese, tension
from agent.smoke import STYLE_RAPPORT

ABYSSE = (7, 17, 28)  # le fond d'Alfred (--abysse, alfred/static/css/page.css)
BLANC = (255, 255, 255)
FOND = "getComputedStyle(document.documentElement).backgroundColor"  # le fond est posé sur toute la largeur de la page


def rvb(couleur: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", couleur)[:3])


def contraste(a: tuple, b: tuple) -> float:
    def luminance(couleur):
        canaux = [c / 255 for c in couleur]
        canaux = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux]
        return 0.2126 * canaux[0] + 0.7152 * canaux[1] + 0.0722 * canaux[2]
    clair, sombre = sorted((luminance(a), luminance(b)), reverse=True)
    return (clair + 0.05) / (sombre + 0.05)


def palier(utilisateurs, mediane, p95, taux=0.0, demandes=200):
    p = {"utilisateurs": utilisateurs, "demandes": demandes, "p95_ms": p95, "mediane_ms": mediane, "max_ms": p95,
         "erreurs": round(demandes * taux), "taux_erreur": taux, "par_seconde": 1,
         "types_erreur": {"HTTP 503": round(demandes * taux)} if taux else {}}
    p["etat"] = tension.classer(p, {"p95_ms": 200})
    return p


@pytest.fixture
def rapport_tension(tmp_path):
    """Un rapport de tension avec les quatre états : fluide, ralentit, dégradé, rupture."""
    paliers = [palier(1, 150, 200), palier(5, 400, 900), palier(10, 1500, 2600), palier(25, 3000, 4000, taux=0.2)]
    bilan = tension.faire_bilan(paliers, "erreurs", [1, 5, 10, 25, 50])
    pages = [{"page": "/", "mediane_ms": 3000, "p95_ms": 4000, "taux_erreur": 0.2}]
    contexte = {"nom": "site.test", "autorisation": "Sans objet : site sur cet ordinateur.", "duree_s": 5, "pause_s": 1.0,
                "demo": False, "proxy": False}
    return tension.ecrire_rapport(tmp_path, "http://site.test/", bilan, paliers, pages, [], contexte,
                                  datetime(2026, 12, 24, 19, 0))


# Ce qu'un lecteur doit pouvoir lire : (sélecteur, propriété de la couleur du texte, sélecteur du fond ou None pour la page)
TEXTES = [("h1", "color", None), ("h2", "color", None), ("p.meta", "color", None), ("li", "color", None),
          ("td", "color", None), ("th", "color", "th"), (".carte", "color", ".carte"), (".carte b", "color", ".carte"),
          (".verdict", "color", ".verdict"), ("svg text", "fill", None), ("td .etat", "color", None),
          ("h3", "color", None)]

_LIRE = """([selecteur, propriete, fond]) => {
  const couleur = (el, p) => getComputedStyle(el)[p];
  return [...document.querySelectorAll(selecteur)].map((el) => [
    couleur(el, propriete),
    fond ? couleur(el.closest(fond), 'backgroundColor') : getComputedStyle(document.documentElement).backgroundColor,
    el.textContent.trim().slice(0, 30)]);
}"""


def lisibles(page) -> list:
    """Les textes trop pâles pour leur fond (moins de 4,5 pour 1), et les sélecteurs qui ne trouvent rien."""
    defauts = []
    for selecteur, propriete, fond in TEXTES:
        trouves = page.evaluate(_LIRE, [selecteur, propriete, fond])
        if not trouves:
            defauts.append((selecteur, "introuvable"))
        defauts += [(selecteur, texte, round(contraste(rvb(c), rvb(f)), 1)) for c, f, texte in trouves
                    if contraste(rvb(c), rvb(f)) < 4.5]
    return defauts


def test_rapport_au_theme_d_alfred_a_l_ecran(pw_page, rapport_tension):
    pw_page.goto(rapport_tension.as_uri())
    assert rvb(pw_page.evaluate(FOND)) == ABYSSE
    assert lisibles(pw_page) == []
    # Les deux courbes : le bleu et l'orange choisis pour un fond sombre, entourés de la couleur du fond
    traits = pw_page.evaluate("[...document.querySelectorAll('svg polyline')].map((l) => getComputedStyle(l).stroke)")
    assert [rvb(t) for t in traits] == [(51, 140, 237), (231, 102, 36)]
    anneaux = pw_page.evaluate("[...new Set([...document.querySelectorAll('svg circle[r=\"4.5\"]')].map((c) => getComputedStyle(c).stroke))]")
    assert [rvb(a) for a in anneaux] == [ABYSSE]
    for couleur in traits:
        assert contraste(rvb(couleur), ABYSSE) >= 3


def test_rapport_clair_a_l_impression(pw_page, rapport_tension):
    """Imprimé ou enregistré en PDF pour un PO : pas de page pleine d'encre."""
    pw_page.goto(rapport_tension.as_uri())
    pw_page.emulate_media(media="print")
    assert rvb(pw_page.evaluate(FOND)) == BLANC
    assert pw_page.evaluate("getComputedStyle(document.documentElement).backgroundImage") == "none"
    assert lisibles(pw_page) == []
    traits = pw_page.evaluate("[...document.querySelectorAll('svg polyline')].map((l) => getComputedStyle(l).stroke)")
    assert [rvb(t) for t in traits] == [(42, 120, 214), (235, 104, 52)]
    for couleur in traits:
        assert contraste(rvb(couleur), BLANC) >= 3


def test_aucune_couleur_fixe_hors_du_theme(rapport_tension):
    """Une couleur écrite en dur dans une page (courbe, état) resterait celle du thème clair sur le fond sombre."""
    page = rapport_tension.read_text(encoding="utf-8")
    corps = page[page.index("</style>"):]
    assert re.findall(r"#[0-9a-fA-F]{3,6}\b", corps) == []
    # Les couleurs ne sont écrites qu'une fois : dans les deux jeux de variables, écran et impression
    hors_variables = re.sub(r":root\{[^}]*\}", "", STYLE_RAPPORT)
    assert re.findall(r"#[0-9a-fA-F]{3,6}\b", hors_variables) == []
    for style in (audit._STYLE, synthese._STYLE):
        assert re.findall(r"#[0-9a-fA-F]{3,6}\b", style.replace(STYLE_RAPPORT, "")) == []


def test_couleurs_des_etats_et_des_notes_sur_fond_sombre():
    """Vert, ambre, rouge, bleu : les teintes d'Alfred à l'écran, lisibles sur son fond ; des teintes sombres sur papier."""
    ecran, papier = re.findall(r":root\{([^}]*)\}", STYLE_RAPPORT)
    for bloc, fond in ((ecran, ABYSSE), (papier, BLANC)):
        variables = dict(re.findall(r"--([\w-]+):(#[0-9a-fA-F]{6})", bloc))
        assert tuple(int(variables["fond"][i:i + 2], 16) for i in (1, 3, 5)) == fond
        for nom in ("texte", "discret", "lien", "ok", "reserves", "ko", "info"):
            couleur = tuple(int(variables[nom][i:i + 2], 16) for i in (1, 3, 5))
            assert contraste(couleur, fond) >= 4.5, (nom, variables[nom])
