"""La capture d'une vérification montre ce qui a été vérifié.

Vu le 24/12/2026 sur CT-91 : « Stock chargé : 12 articles » était bien affiché et vérifié, mais tout en bas de la page.
La capture montrait le haut de la page : elle ne prouvait rien.
"""

import base64
from pathlib import Path

from agent import browser
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case

CAS = """# CT-91 Stock de l'atelier
URL : {url}/atelier.html

## Étapes
1. Cliquer sur « Charger le stock »

## Résultats attendus
- {attendu}
"""
STOCK = "« Stock chargé : 12 articles » s'affiche"
HAUTEUR = 420  # une fenêtre basse : le bas de la page est hors de l'écran


def _couleur(pw_browser, png: bytes, x: float, y: float) -> list[int]:
    """Couleur d'un point de la capture, lue par le navigateur : pas de bibliothèque d'images à installer."""
    context = pw_browser.new_context()
    try:
        return context.new_page().evaluate("""async ({data, x, y}) => {
            const image = new Image();
            image.src = 'data:image/png;base64,' + data;
            await image.decode();
            const canvas = document.createElement('canvas');
            canvas.width = image.width;
            canvas.height = image.height;
            const context = canvas.getContext('2d');
            context.drawImage(image, 0, 0);
            return Array.from(context.getImageData(x, y, 1, 1).data.slice(0, 3));
        }""", {"data": base64.b64encode(png).decode(), "x": int(x), "y": int(y)})
    finally:
        context.close()


def _surligne(rgb):
    return rgb[0] > 225 and rgb[1] > 200 and rgb[2] < 215 and rgb[0] - rgb[2] > 40  # jaune clair sur fond blanc


def _blanc(rgb):
    return min(rgb) > 245


def jouer(pw_page, demo_url, tmp_path, scenario, monkeypatch=None, attendu=STOCK):
    """attendu : le résultat attendu du cas. Un « Réussi » demande que le scénario le prouve."""
    if monkeypatch is not None:
        monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)  # une vérification qui échoue n'attend pas 3 s
    pw_page.set_viewport_size({"width": 1000, "height": HAUTEUR})
    cas = parse_test_case(CAS.format(url=demo_url, attendu=attendu))
    return Agent(ScriptedProvider(scenario)).run(pw_page, cas, tmp_path / "rapport")


def dans_l_ecran(pw_page, selecteur):
    boite = pw_page.locator(selecteur).bounding_box()
    return boite if boite["y"] >= 0 and boite["y"] + boite["height"] <= HAUTEUR else None


def test_capture_d_un_texte_verifie_au_bas_de_la_page(pw_page, pw_browser, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, [
        {"action": "click", "target": '[data-test="charger"]'},
        {"action": "wait", "args": {"seconds": 10, "text": "Stock chargé"}},
        {"action": "scroll", "args": {"to": "top"}},  # le message est maintenant sous le bas de l'écran
        {"action": "check_text", "args": {"text": "stock chargé : 12 ARTICLES"}},  # la vérification ignore la casse
        {"action": "finish", "args": {"status": "PASS", "summary": "Stock chargé"}},
    ])
    assert run.status == "PASS", run.summary
    verification = run.steps[-1]  # la conclusion (finish) n'est pas une étape
    assert verification.result.check is True and verification.result.detail == "Texte « stock chargé : 12 ARTICLES » présent"
    # La page a défilé jusqu'au texte vérifié : il est à l'écran, donc sur la capture
    boite = dans_l_ecran(pw_page, "#stock")
    assert boite is not None, pw_page.locator("#stock").bounding_box()
    capture = (run.out_dir / verification.screenshot).read_bytes()
    # Il est surligné : à droite du texte, dans son paragraphe, le fond n'est plus blanc ; au-dessus, rien n'a changé
    dedans = _couleur(pw_browser, capture, boite["x"] + boite["width"] - 12, boite["y"] + boite["height"] / 2)
    dehors = _couleur(pw_browser, capture, boite["x"] + boite["width"] - 12, boite["y"] - 30)
    assert _surligne(dedans) and _blanc(dehors), (dedans, dehors)
    # Le repère posé pour la capture est retiré : la page testée n'en garde rien
    assert pw_page.locator(f"[{browser.PREUVE_ATTR}]").count() == 0
    # La capture de l'étape d'avant (une attente, pas une vérification) n'a aucun surlignage
    attente = (run.out_dir / run.steps[-2].screenshot).read_bytes()
    assert attente != capture


def test_capture_d_un_champ_verifie_et_d_un_texte_dans_un_cadre(pw_page, pw_browser, demo_url, tmp_path):
    """Un champ dont on vérifie la valeur, un texte dans un cadre (iframe) : surlignés eux aussi, là où ils sont."""
    run = jouer(pw_page, demo_url, tmp_path, [
        {"action": "click", "target": '[data-test="charger"]'},
        {"action": "wait", "args": {"seconds": 10, "text": "Stock chargé"}},
        {"action": "check_text", "args": {"text": "Stock chargé : 12 articles"}},  # la page est maintenant tout en bas
        {"action": "fill", "target": "#note", "args": {"text": "Livrer avant midi"}},
        {"action": "scroll", "args": {"to": "bottom"}},  # le cadre de la note sort de l'écran
        {"action": "check_value", "target": "#note", "args": {"value": "Livrer avant midi"}},
        {"action": "scroll", "args": {"to": "bottom"}},
        {"action": "check_text", "args": {"text": "Atelier de commande"}},  # le titre, tout en haut
        {"action": "finish", "args": {"status": "PASS", "summary": "Tout est vérifié"}},
    ])
    assert run.status == "PASS", run.summary
    champ, titre = run.steps[-3], run.steps[-1]
    assert champ.result.check is True and titre.result.check is True
    # Après la vérification du titre, la page est revenue en haut : le titre est à l'écran, surligné
    boite = dans_l_ecran(pw_page, "h1")
    assert boite is not None
    capture = (run.out_dir / titre.screenshot).read_bytes()
    assert _surligne(_couleur(pw_browser, capture, boite["x"] + boite["width"] - 12, boite["y"] + boite["height"] / 2))
    # Le champ de la note est dans un cadre : sa capture le montre surligné (le cadre a un fond blanc)
    cadre = pw_page.locator("#editeur").bounding_box()
    pw_page.locator("#editeur").scroll_into_view_if_needed()
    capture = (run.out_dir / champ.screenshot).read_bytes()
    jaunes = sum(_surligne(_couleur(pw_browser, capture, x, y)) for x in range(40, 1000, 60) for y in range(20, HAUTEUR, 40))
    assert jaunes >= 3, jaunes
    assert cadre is not None and pw_page.frame_locator("#editeur").locator(f"[{browser.PREUVE_ATTR}]").count() == 0


def test_capture_d_une_verification_en_echec_sans_surlignage(pw_page, pw_browser, demo_url, tmp_path, monkeypatch):
    """Un texte absent n'est nulle part : la capture montre l'écran tel qu'il est, sans défilement ni surlignage."""
    run = jouer(pw_page, demo_url, tmp_path, [
        {"action": "check_text", "args": {"text": "Stock chargé : 12 articles"}},
        {"action": "finish", "args": {"status": "FAIL", "summary": "Le stock ne s'affiche pas"}},
    ], monkeypatch)
    assert run.status == "FAIL" and run.steps[-1].result.check is False
    assert pw_page.evaluate("scrollY") == 0
    capture = (run.out_dir / run.steps[-1].screenshot).read_bytes()
    assert not any(_surligne(_couleur(pw_browser, capture, x, y)) for x in range(40, 1000, 120) for y in range(20, HAUTEUR, 80))


def test_capture_d_un_texte_verifie_dans_un_cadre_hors_de_l_ecran(pw_page, pw_browser, demo_url, tmp_path):
    """Le texte est dans un cadre (iframe) que l'écran ne montre pas : le cadre vient à l'écran, le texte y est surligné."""
    run = jouer(pw_page, demo_url, tmp_path, [
        {"action": "scroll", "args": {"to": "bottom"}},
        {"action": "check_text", "args": {"text": "Votre note ici"}},
        {"action": "finish", "args": {"status": "PASS", "summary": "La note est là"}},
    ], attendu="« Votre note ici » s'affiche dans l'éditeur de note")
    assert run.status == "PASS", run.summary
    verification = run.steps[-1]
    assert verification.result.detail == "Texte « Votre note ici » présent dans le cadre « Éditeur de note »"
    cadre = dans_l_ecran(pw_page, "#editeur")
    assert cadre is not None, pw_page.locator("#editeur").bounding_box()
    capture = (run.out_dir / verification.screenshot).read_bytes()
    assert _surligne(_couleur(pw_browser, capture, cadre["x"] + cadre["width"] - 30, cadre["y"] + cadre["height"] / 2))
    assert _blanc(_couleur(pw_browser, capture, cadre["x"] + cadre["width"] + 40, cadre["y"] + cadre["height"] / 2))  # hors du cadre
    assert pw_page.frame_locator("#editeur").locator(f"[{browser.PREUVE_ATTR}]").count() == 0


def test_capture_d_un_texte_verifie_absent(pw_page, pw_browser, demo_url, tmp_path, monkeypatch):
    """« Ce texte ne s'affiche pas » : réussi, il n'y a rien à montrer. S'il s'affiche quand même, la capture le montre."""
    run = jouer(pw_page, demo_url, tmp_path, [
        {"action": "check_text", "args": {"text": "Erreur de chargement", "absent": True}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Aucune erreur"}},
    ], monkeypatch, attendu="« Erreur de chargement » ne s'affiche pas")
    assert run.status == "PASS" and pw_page.evaluate("scrollY") == 0

    de_trop = jouer(pw_page, demo_url, tmp_path / "de_trop", [
        {"action": "check_text", "args": {"text": "Charger le stock", "absent": True}},  # le bouton est là, tout en bas
        {"action": "finish", "args": {"status": "FAIL", "summary": "Le bouton est encore là"}},
    ], monkeypatch)
    assert de_trop.status == "FAIL" and de_trop.steps[-1].result.check is False
    boite = dans_l_ecran(pw_page, '[data-test="charger"]')
    assert boite is not None  # la page a défilé jusqu'au texte de trop
    capture = (de_trop.out_dir / de_trop.steps[-1].screenshot).read_bytes()
    jaunes = sum(_surligne(_couleur(pw_browser, capture, boite["x"] + x, boite["y"] + boite["height"] / 2))
                 for x in range(2, int(boite["width"]), 6))
    assert jaunes >= 3, jaunes


def test_capture_d_un_texte_dans_un_cadre_d_un_autre_site(pw_page, pw_browser, demo_url, tmp_path):
    """Le cadre vient d'une autre origine (un éditeur, un paiement) : il vient quand même à l'écran pour la capture."""
    note = (Path(__file__).resolve().parent.parent / "demo_site" / "cadre.html").read_text(encoding="utf-8")
    page = ('<h1>Commande</h1><div style="height: 1600px"></div>'
            '<iframe id="externe" title="Note externe" src="http://notes.exemple.test/cadre.html" style="width: 500px; height: 90px"></iframe>')
    pw_page.route("**/cadre_externe.html", lambda route: route.fulfill(body=page, content_type="text/html; charset=utf-8"))
    pw_page.route("http://notes.exemple.test/**", lambda route: route.fulfill(body=note, content_type="text/html; charset=utf-8"))
    pw_page.set_viewport_size({"width": 1000, "height": HAUTEUR})
    cas = parse_test_case(f"# CT-92 Note externe\nURL : {demo_url}/cadre_externe.html\n\n## Étapes\n1. Lire la note\n")
    run = Agent(ScriptedProvider([
        {"action": "check_text", "args": {"text": "Votre note ici"}},
        {"action": "finish", "args": {"status": "PASS", "summary": "La note est là"}},
    ])).run(pw_page, cas, tmp_path / "rapport")
    assert run.status == "PASS", run.summary
    assert run.steps[-1].result.detail == "Texte « Votre note ici » présent dans le cadre « Note externe »"
    assert pw_page.evaluate("location.origin") != pw_page.frame_locator("#externe").locator("body").evaluate("() => location.origin")
    cadre = dans_l_ecran(pw_page, "#externe")
    assert cadre is not None, pw_page.locator("#externe").bounding_box()
    capture = (run.out_dir / run.steps[-1].screenshot).read_bytes()
    assert _surligne(_couleur(pw_browser, capture, cadre["x"] + cadre["width"] - 30, cadre["y"] + cadre["height"] / 2))
