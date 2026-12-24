"""Les rapports (smoke, tension, audit, point de recette) portent le thème d'Alfred : fond bleu nuit à l'écran,
fond blanc à l'impression. Ils restent lisibles dans les deux cas, courbes comprises."""

import re
import time
from datetime import datetime

import pytest
from test_industrialisation import demo_case, in_thread, scenario

from agent import audit, report_html, synthese, tension
from agent.execution import run_case
from agent.providers import ScriptedProvider
from agent.smoke import META_SECURITE, STYLE_RAPPORT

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


def lisibles(page, textes=None) -> list:
    """Les textes trop pâles pour leur fond (moins de 4,5 pour 1), et les sélecteurs qui ne trouvent rien."""
    defauts = []
    for selecteur, propriete, fond in textes or TEXTES:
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
    for style in (audit._STYLE, synthese._STYLE, report_html._STYLE):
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


# --- Le rapport d'une mission ------------------------------------------------------------------

TEXTES_MISSION = [("h1", "color", None), ("h2", "color", None), ("p.meta", "color", None), (".carte", "color", ".carte"),
                  (".carte b", "color", ".carte"), (".verdict", "color", ".verdict"), ("svg text", "fill", None),
                  (".legende", "color", None), (".etapes .libelle", "color", None), (".etapes .numero", "color", None),
                  (".etapes .fait", "color", None), (".etapes .etat", "color", None), ("li a", "color", None),
                  ("th", "color", "th"), ("td", "color", None), ("summary", "color", None)]


class Lent(ScriptedProvider):
    """Un modèle prend du temps à répondre : la frise a alors ses deux couleurs."""

    def next_action(self, system, user, observation):
        time.sleep(0.05)
        return super().next_action(system, user, observation)


@pytest.fixture
def rapport_mission(demo_url, tmp_path):
    run = in_thread(lambda: run_case(demo_case("CT-00", demo_url), Lent(scenario("CT-00").steps),
                                     tmp_path / "20261224-190000_ct_00", env_path=tmp_path / ".env"))
    assert run.status == "PASS", run.summary
    return run.html_path


def test_rapport_de_mission_au_theme_d_alfred(pw_page, rapport_mission):
    erreurs = []
    pw_page.on("console", lambda message: erreurs.append(message.text) if message.type == "error" else None)
    pw_page.goto(rapport_mission.as_uri())
    assert rvb(pw_page.evaluate(FOND)) == ABYSSE
    assert lisibles(pw_page, TEXTES_MISSION) == []
    couleurs = "(classe) => [...new Set([...document.querySelectorAll('svg rect.' + classe)].map((r) => getComputedStyle(r).fill))]"
    assert [rvb(c) for c in pw_page.evaluate(couleurs, "aire-1")] == [(51, 140, 237)]  # la réflexion de l'IA
    assert [rvb(c) for c in pw_page.evaluate(couleurs, "aire-2")] == [(231, 102, 36)]  # le navigateur
    # Ouverte comme un fichier, hors d'Alfred : les captures s'affichent, et rien n'est bloqué à tort
    pw_page.locator(".etapes img").first.scroll_into_view_if_needed()
    pw_page.wait_for_function("() => document.querySelector('.etapes img').complete")
    assert pw_page.evaluate("document.querySelector('.etapes img').naturalWidth") > 0
    assert erreurs == []

    pw_page.emulate_media(media="print")
    assert rvb(pw_page.evaluate(FOND)) == BLANC
    assert lisibles(pw_page, TEXTES_MISSION) == []
    assert [rvb(c) for c in pw_page.evaluate(couleurs, "aire-1")] == [(42, 120, 214)]
    corps = rapport_mission.read_text(encoding="utf-8")
    assert re.findall(r"#[0-9a-fA-F]{6}\b", corps[corps.index("</style>"):]) == []  # aucune couleur écrite dans la page


def test_rapport_de_mission_lisible_dans_une_fenetre_etroite(pw_page, rapport_mission):
    """Fenêtre rangée sur un côté de l'écran, ou téléphone : rien ne dépasse, la frise garde une taille lisible."""
    pw_page.set_viewport_size({"width": 390, "height": 800})
    pw_page.goto(rapport_mission.as_uri())
    deborde = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert pw_page.evaluate(deborde) <= 0  # les noms de fichiers longs passent à la ligne
    pw_page.evaluate("() => document.querySelectorAll('details').forEach((d) => { d.open = true; })")
    assert pw_page.evaluate(deborde) <= 0  # l'annexe ouverte non plus : son tableau défile dans son cadre
    frise = pw_page.evaluate("""() => { const svg = document.querySelector('svg'), cadre = svg.parentElement;
      return { largeur: svg.getBoundingClientRect().width, defile: cadre.scrollWidth > cadre.clientWidth,
               cadre: getComputedStyle(cadre).overflowX }; }""")
    assert frise["largeur"] >= 640 and frise["defile"] and frise["cadre"] == "auto"  # elle défile au lieu de rapetisser
    # Le tableau de l'annexe garde des colonnes lisibles, même quand ses cellules sont courtes : il défile lui aussi
    tableau = pw_page.evaluate("""() => { const t = document.querySelector('details table'), cadre = t.parentElement;
      t.querySelectorAll('td').forEach((td) => { td.textContent = 'x'; });
      return { largeur: t.getBoundingClientRect().width, cadre: getComputedStyle(cadre).overflowX }; }""")
    assert tableau["largeur"] >= 720 and tableau["cadre"] == "auto"
    assert pw_page.evaluate(deborde) <= 0
    # Une adresse longue dans une étape passe à la ligne au lieu d'élargir la page, fenêtre étroite ou non
    pw_page.evaluate("""() => { document.querySelector('.etapes .libelle').textContent =
      'Ouverture de https://exemple.test/' + 'a'.repeat(120); }""")
    assert pw_page.evaluate(deborde) <= 0
    pw_page.set_viewport_size({"width": 800, "height": 800})
    assert pw_page.evaluate(deborde) <= 0
    # À la largeur d'un écran de bureau, la frise tient entière, sans défilement
    pw_page.set_viewport_size({"width": 1280, "height": 800})
    assert pw_page.evaluate("() => { const c = document.querySelector('svg').parentElement; return c.scrollWidth <= c.clientWidth; }")


def test_rapport_de_mission_imprime_avec_toutes_ses_captures(pw_page, rapport_mission):
    """Un rapport se partage en PDF : les captures du bas de la page y sont, sans avoir fait défiler l'écran."""
    pw_page.set_viewport_size({"width": 1280, "height": 600})
    pw_page.goto(rapport_mission.as_uri(), wait_until="load")
    images = pw_page.evaluate("() => [...document.querySelectorAll('.etapes img')].map((i) => i.complete && i.naturalWidth > 0)")
    assert len(images) >= 5 and all(images), images
    # Aucune n'attend d'être à l'écran pour se charger : sur un long rapport, celles du bas manqueraient
    assert pw_page.evaluate("() => [...document.images].filter((i) => i.loading === 'lazy').length") == 0
    # À l'impression, rien n'est coupé par un cadre qui défile
    pw_page.emulate_media(media="print")
    cadres = pw_page.evaluate("() => [...document.querySelectorAll('.defile')].map((c) => getComputedStyle(c).overflowX)")
    assert cadres and set(cadres) == {"visible"}
    # Et le tableau de l'annexe se range dans la largeur de la feuille au lieu d'en sortir
    pw_page.set_viewport_size({"width": 600, "height": 800})
    largeurs = pw_page.evaluate("""() => { document.querySelectorAll('details').forEach((d) => { d.open = true; });
      const t = document.querySelector('details table');
      t.querySelectorAll('td').forEach((td) => { td.textContent = 'x'; });
      return [t.getBoundingClientRect().width, t.parentElement.clientWidth]; }""")
    assert largeurs[0] <= largeurs[1]


def test_aucun_script_dans_un_rapport(rapport_tension, rapport_mission):
    """Le texte d'une page testée arrive dans les rapports. Même ouverts comme des fichiers, ils n'exécutent rien."""
    assert META_SECURITE == ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
                             "img-src 'self' data: file:; style-src 'unsafe-inline'\">")
    for rapport in (rapport_tension, rapport_mission):
        page = rapport.read_text(encoding="utf-8")
        assert page.count(META_SECURITE) == 1 and page.index(META_SECURITE) < page.index("<style>")
        assert "<script" not in page


# --- Le point de recette : graphiques sur plusieurs missions ------------------------------------

TEXTES_POINT = [("h2", "color", None), ("h3", "color", None), (".legende", "color", None), ("svg text", "fill", None),
                ("summary", "color", None), ("td", "color", None), ("th", "color", "th")]
# Les trois états pleins d'un graphique : (segments des colonnes, carrés des passages, légende, barre des chiffres)
PLEINS = {"ok": ("svg .p-ok", ".passage.OK", ".l-ok", ".barre .OK"), "ko": ("svg .p-ko", ".passage.KO", ".l-ko", ".barre .KO"),
          "reserves": ("svg .p-reserves", ".l-reserves")}
_PLEIN = """(selecteur) => [...new Set([...document.querySelectorAll(selecteur)].map(
  (el) => getComputedStyle(el)[el instanceof SVGElement ? 'fill' : 'backgroundColor']))]"""


@pytest.fixture
def point_de_recette(tmp_path):
    """Un point de recette sur trois jours : colonnes des jours, carrés des passages, barres des cas les plus longs."""
    from test_synthese import campagne_sur_trois_jours

    page = tmp_path / "synthese.html"
    page.write_text(synthese.rendu_html(synthese.blocs(campagne_sur_trois_jours())), encoding="utf-8")
    return page


def pleins(page) -> dict:
    """La couleur de chaque état plein, la même partout où il se dessine."""
    couleurs = {}
    for etat, selecteurs in PLEINS.items():
        trouvees = {selecteur: [rvb(c) for c in page.evaluate(_PLEIN, selecteur)] for selecteur in selecteurs}
        assert all(len(c) == 1 for c in trouvees.values()) and len({c[0] for c in trouvees.values()}) == 1, trouvees
        couleurs[etat] = next(iter(trouvees.values()))[0]
    return couleurs


def test_graphiques_du_point_de_recette_au_theme_d_alfred(pw_page, point_de_recette):
    erreurs = []
    pw_page.on("console", lambda message: erreurs.append(message.text) if message.type == "error" else None)
    pw_page.goto(point_de_recette.as_uri())
    assert rvb(pw_page.evaluate(FOND)) == ABYSSE and lisibles(pw_page, TEXTES_POINT) == []
    ecran = pleins(pw_page)
    assert ecran == {"ok": (63, 224, 160), "ko": (255, 102, 128), "reserves": (245, 183, 84)}
    barres = pw_page.evaluate("[...new Set([...document.querySelectorAll('svg path.aire-1')].map((b) => getComputedStyle(b).fill))]")
    assert [rvb(b) for b in barres] == [(51, 140, 237)]  # les cas les plus longs : une seule couleur, celle de la série
    signe = rvb(pw_page.evaluate("getComputedStyle(document.querySelector('.passage')).color"))

    pw_page.emulate_media(media="print")
    assert rvb(pw_page.evaluate(FOND)) == BLANC and lisibles(pw_page, TEXTES_POINT) == []
    papier = pleins(pw_page)
    assert papier == {"ok": (45, 168, 102), "ko": (163, 35, 31), "reserves": (197, 130, 10)}
    signe_papier = rvb(pw_page.evaluate("getComputedStyle(document.querySelector('.passage')).color"))
    for couleurs, fond, encre in ((ecran, ABYSSE, signe), (papier, BLANC, signe_papier)):
        for etat, couleur in couleurs.items():
            assert contraste(couleur, fond) >= 3, (etat, couleur)  # un segment se détache du fond
            assert contraste(couleur, encre) >= 3, (etat, couleur)  # le signe d'un carré se lit sur sa couleur
        # Côte à côte dans une colonne, deux états se distinguent par leur clarté, pas seulement par leur teinte :
        # un lecteur daltonien ne confond pas le vert et le rouge. (Trio vérifié aussi avec un simulateur de daltonisme.)
        assert contraste(couleurs["ok"], couleurs["ko"]) >= 1.5 and contraste(couleurs["ko"], couleurs["reserves"]) >= 1.5
    assert erreurs == []


def test_graphiques_du_point_de_recette_dans_une_fenetre_etroite(pw_page, point_de_recette):
    pw_page.set_viewport_size({"width": 390, "height": 800})
    pw_page.goto(point_de_recette.as_uri())
    pw_page.evaluate("() => document.querySelectorAll('details').forEach((d) => { d.open = true; })")
    assert pw_page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth") <= 0
    largeurs = pw_page.evaluate("""() => [...document.querySelectorAll('svg')].map((svg) =>
      [svg.getBoundingClientRect().width, getComputedStyle(svg.parentElement).overflowX])""")
    assert largeurs == [[640, "auto"], [640, "auto"]]  # un graphique défile dans son cadre au lieu de rapetisser
