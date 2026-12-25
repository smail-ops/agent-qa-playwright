"""Les captures du rapport ne montrent jamais le mot de passe du cas.

Le rapport, la fiche d'anomalie et le point pour le PO reprennent les captures des étapes. Le mot de passe y est
caché dans le texte, mais une capture est une image : si la page l'affiche (un champ en clair, un message qui le
répète, un mot de passe tapé dans le mauvais champ), il était lisible sur l'image. Il est maintenant couvert, sur
l'image seulement : la page testée ne change pas.
"""

import base64

import pytest

from agent import browser
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case

SECRET = "Tr0ub4dor&3"
PAGE = f"""<!doctype html><html lang="fr"><body style="margin:0;background:#fff;color:#111;font:20px sans-serif">
<p id="libre" style="margin:0;padding:20px">Bienvenue sur la page de profil</p>
<p id="affiche" style="margin:0;padding:20px">Votre mot de passe : {SECRET}</p>
<input id="clair" type="text" value="{SECRET}" style="display:block;margin:20px;padding:12px;width:300px;font:20px sans-serif">
<input id="points" type="password" value="{SECRET}" style="display:block;margin:20px;padding:12px;width:300px;font:20px sans-serif">
<textarea id="note" style="display:block;margin:20px;padding:12px;width:300px;height:60px;font:20px sans-serif">rappel : {SECRET.upper()}</textarea>
<p id="sombre" style="margin:0;padding:20px;background:#1d2733;color:#fff">Thème sombre : {SECRET}</p>
</body></html>"""


def _zone(pw_browser, png: bytes, boite: dict, marge: int = 6) -> dict:
    """Ce que montre une zone de la capture (sans sa bordure) : le nombre de points clairs, sombres et ternes.
    Les points sont comptés par le navigateur : pas de bibliothèque d'images à installer."""
    zone = {"x": int(boite["x"]) + marge, "y": int(boite["y"]) + marge,
            "l": max(1, int(boite["width"]) - 2 * marge), "h": max(1, int(boite["height"]) - 2 * marge)}
    context = pw_browser.new_context()
    try:
        return context.new_page().evaluate("""async ({data, zone}) => {
            const image = new Image();
            image.src = 'data:image/png;base64,' + data;
            await image.decode();
            const canvas = document.createElement('canvas');
            canvas.width = image.width;
            canvas.height = image.height;
            const context = canvas.getContext('2d');
            context.drawImage(image, 0, 0);
            const points = context.getImageData(zone.x, zone.y, zone.l, zone.h).data;
            const compte = { total: zone.l * zone.h, clairs: 0, sombres: 0, ternes: 0 };
            for (let i = 0; i < points.length; i += 4) {
              const haut = Math.max(points[i], points[i + 1], points[i + 2]);
              const bas = Math.min(points[i], points[i + 1], points[i + 2]);
              if (bas > 235) compte.clairs++;
              if (haut < 60) compte.sombres++;
              if (haut < 130) compte.ternes++;
            }
            return compte;
        }""", {"data": base64.b64encode(png).decode(), "zone": zone})
    finally:
        context.close()


def _couvert(zone):
    """Tous les points sont sombres : rien ne se lit dans la zone."""
    return zone["sombres"] == zone["total"]


def _lisible(zone):
    """Un fond clair, avec du texte sombre dessus : la zone n'est pas couverte."""
    return zone["clairs"] > zone["total"] / 2 and zone["ternes"] > 0


def test_le_mot_de_passe_affiche_est_couvert_sur_la_capture(pw_page, pw_browser, tmp_path):
    pw_page.set_viewport_size({"width": 800, "height": 600})
    pw_page.set_content(PAGE)
    pw_page.screenshot()  # toute capture de Playwright réécrit le style des champs (il cache le curseur) : c'est fait
    etat = "() => [...document.querySelectorAll('#affiche, #clair, #note, #sombre')].map((e) => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]).concat([document.body.innerHTML])"
    avant = pw_page.evaluate(etat)
    chemin = tmp_path / "etape.png"
    browser.step_screenshot(pw_page, chemin, secrets=[SECRET])
    capture = chemin.read_bytes()
    zone = lambda cible: _zone(pw_browser, capture, pw_page.locator(cible).bounding_box())  # noqa: E731
    # Le message qui répète le mot de passe, le champ en clair et la note (autre casse) : couverts
    assert _couvert(zone("#affiche")), zone("#affiche")
    assert _couvert(zone("#clair")), zone("#clair")
    assert _couvert(zone("#note")), zone("#note")
    assert _couvert(zone("#sombre")), zone("#sombre")  # un texte clair sur fond sombre : il ne ressort pas sur le noir
    # Le reste de la page se lit comme avant, et un champ de type mot de passe garde ses points : il ne montre rien
    assert _lisible(zone("#libre")), zone("#libre")
    assert not _couvert(zone("#points")), zone("#points")
    # La page testée n'en garde rien : ni repère, ni style
    assert pw_page.locator(f"[{browser.MASK_ATTR}]").count() == 0
    assert pw_page.evaluate(etat) == avant


def test_sans_mot_de_passe_la_capture_ne_change_pas(pw_page, pw_browser, tmp_path):
    """Aucun mot de passe dans le cas, ou une valeur vide : rien n'est couvert, la capture est celle d'avant."""
    pw_page.set_viewport_size({"width": 800, "height": 600})
    pw_page.set_content(PAGE)
    for nom, secrets in (("sans.png", ()), ("vide.png", ["", "   "])):
        browser.step_screenshot(pw_page, tmp_path / nom, secrets=secrets)
        capture = (tmp_path / nom).read_bytes()
        assert _lisible(_zone(pw_browser, capture, pw_page.locator("#affiche").bounding_box())), nom
    assert (tmp_path / "sans.png").read_bytes() == pw_page.screenshot()


def test_le_mot_de_passe_dans_un_cadre_est_couvert(pw_page, pw_browser, tmp_path):
    """Une page de connexion dans un cadre (iframe) : le mot de passe y est couvert aussi."""
    pw_page.set_viewport_size({"width": 800, "height": 600})
    cadre = PAGE.replace('"', "&quot;")
    pw_page.set_content(f'<body style="margin:0"><iframe id="cadre" srcdoc="{cadre}" style="border:0;width:800px;height:600px">'
                        "</iframe></body>")
    interieur = pw_page.frame_locator("#cadre")
    interieur.locator("#clair").wait_for()
    chemin = tmp_path / "cadre.png"
    browser.step_screenshot(pw_page, chemin, secrets=[SECRET])
    capture = chemin.read_bytes()
    assert _couvert(_zone(pw_browser, capture, interieur.locator("#clair").bounding_box()))
    assert _lisible(_zone(pw_browser, capture, interieur.locator("#libre").bounding_box()))
    assert interieur.locator(f"[{browser.MASK_ATTR}]").count() == 0


class _Cadre:
    """Un cadre qui ne répond pas au programme (en cours de chargement, ou fermé)."""

    def __init__(self, ferme):
        self.ferme = ferme

    def evaluate(self, *arguments):
        raise browser.PlaywrightError("Execution context was destroyed")

    def is_detached(self):
        return self.ferme


class _Page:
    def __init__(self, cadre):
        self.frames, self.captures = [cadre], []

    def screenshot(self, **options):
        self.captures.append(options)


def test_un_cadre_qui_ne_repond_pas_empeche_la_capture(tmp_path):
    """Le programme ne peut pas savoir si ce cadre affiche le mot de passe : mieux vaut une étape sans image."""
    page = _Page(_Cadre(ferme=False))
    with pytest.raises(browser.PlaywrightError):
        browser.step_screenshot(page, tmp_path / "etape.png", secrets=[SECRET])
    assert page.captures == []
    # Un cadre déjà retiré de la page n'affiche plus rien : la capture se fait
    page = _Page(_Cadre(ferme=True))
    browser.step_screenshot(page, tmp_path / "etape.png", secrets=[SECRET])
    assert page.captures == [{"path": str(tmp_path / "etape.png")}]
    # Sans mot de passe à cacher, rien n'est demandé aux cadres : la capture se fait comme avant
    page = _Page(_Cadre(ferme=False))
    browser.step_screenshot(page, tmp_path / "etape.png")
    assert page.captures == [{"path": str(tmp_path / "etape.png")}]


def test_un_cadre_qui_change_de_page_est_redemande_une_fois(tmp_path):
    """Un cadre en train de changer de page refuse une première fois : le programme redemande avant de renoncer."""

    class Hesitant(_Cadre):
        appels = 0

        def evaluate(self, script, *arguments):
            self.appels += 1
            if self.appels == 1:
                raise browser.PlaywrightError("Execution context was destroyed")
            return 1 if script == browser._MARK_JS else None

    cadre = Hesitant(ferme=False)
    page = _Page(cadre)
    browser.step_screenshot(page, tmp_path / "etape.png", secrets=[SECRET])
    assert page.captures == [{"path": str(tmp_path / "etape.png"), "style": browser._COUVRE}]
    assert cadre.appels == 3  # deux demandes pour marquer, une pour retirer le repère


CAS = """# CT-70 Mot de passe tapé dans le mauvais champ
URL : {url}/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Saisir « secret_sauce » dans le champ Mot de passe

## Résultats attendus
- Le champ Identifiant est rempli
"""


def test_les_captures_d_une_mission_couvrent_le_mot_de_passe(pw_page, pw_browser, demo_url, tmp_path):
    """Le modèle tape le repère dans un champ en clair : le programme y met le vrai mot de passe, que la page affiche.
    La capture de l'étape, celle que le rapport reprend, ne le montre pas ; celle d'une étape sans mot de passe, si."""
    pw_page.set_viewport_size({"width": 1000, "height": 700})
    run = Agent(ScriptedProvider([
        {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
        {"action": "fill", "target": "#user-name", "args": {"text": "[mot de passe]"}},  # le mauvais champ
        {"action": "check_value", "target": "#user-name", "args": {"value": "[mot de passe]", "resultat": 1}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Champ rempli"}},
    ])).run(pw_page, parse_test_case(CAS.format(url=demo_url)), tmp_path / "rapport")
    assert run.status == "PASS", run.summary
    assert pw_page.input_value("#user-name") == "secret_sauce"  # le vrai mot de passe est bien dans le champ en clair
    boite = pw_page.locator("#user-name").bounding_box()
    identifiant, mot_de_passe, verification = [(run.out_dir / step.screenshot).read_bytes() for step in run.steps
                                               if step.action.name in ("fill", "check_value")]
    assert _lisible(_zone(pw_browser, identifiant, boite))  # « standard_user » : rien à cacher
    assert _couvert(_zone(pw_browser, mot_de_passe, boite))
    # La capture de la vérification : le champ est couvert, et le surlignage de la preuve reste par-dessus
    prouve = _zone(pw_browser, verification, boite)
    assert prouve["ternes"] == prouve["total"] and not _couvert(prouve), prouve
    assert pw_page.locator(f"[{browser.MASK_ATTR}]").count() == 0
    # Comme avant, ce qui est noté (action, résultat) ne garde que le repère
    assert "secret_sauce" not in repr([(step.action.args, step.result.detail, step.result.value) for step in run.steps])


CAS_BANDEAU = """# CT-72 Page qui affiche son mot de passe de test
URL : {url}/newsletter.html

## Étapes
1. Saisir « nouveautés de la boutique » dans le champ Mot de passe

## Résultats attendus
- Le compte est créé
"""


def test_la_capture_du_bandeau_de_cookies_couvre_aussi_le_mot_de_passe(pw_page, pw_browser, demo_url, tmp_path):
    """Certains sites d'entraînement affichent leur mot de passe de test dès l'ouverture. La première capture, celle
    du bandeau de cookies que le programme accepte sans IA, le couvre comme les autres."""
    pw_page.set_viewport_size({"width": 1000, "height": 700})
    run = Agent(ScriptedProvider([{"action": "finish", "args": {"status": "FAIL", "summary": "Arrêt du test"}}])).run(
        pw_page, parse_test_case(CAS_BANDEAU.format(url=demo_url)), tmp_path / "rapport")
    bandeau = next(step for step in run.steps if step.action.name == "cookies")
    assert bandeau.result.ok and bandeau.screenshot
    capture = (run.out_dir / bandeau.screenshot).read_bytes()
    phrase = pw_page.locator("p", has_text="nouveautés de la boutique").bounding_box()
    assert _couvert(_zone(pw_browser, capture, phrase))
    assert _lisible(_zone(pw_browser, capture, pw_page.locator("h1").bounding_box()))
