"""« Le titre « X » s'affiche » : un mot du menu ne suffit pas.

Repéré pendant la campagne terrain, sur ParaBank : le site affichait « Error! », et le titre
« Accounts Overview » passait pour affiché, grâce au lien du même nom dans le menu.
"""

import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent.codegen import generate_script
from agent.codegen_gherkin import generate_bdd_robot
from agent.codegen_robot import generate_robot
from agent.memoire import Memory
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case
from alfred import narration
from test_robot import run_robot

MENU = '<ul><li><a href="#">Accounts Overview</a></li><li><a href="#">Bill Pay</a></li></ul>'
PAGES = {
    "panne": MENU + '<h1 class="title">Error!</h1><p>An internal error has occurred.</p>',
    "titre": MENU + '<h1 class="title">Accounts Overview</h1><p>Total : 100</p>',
    "span": MENU + '<div><span class="title">Accounts Overview</span></div>',            # comme « Products » sur SauceDemo
    "lien_titre": '<h2><a href="#">Accounts Overview</a></h2>',                          # titre d'article cliquable
    "cache": MENU + '<h1 style="display:none">Accounts Overview</h1>',
    "coupe": '<h1>Accounts<br>Overview</h1>',                                              # coupé en deux lignes
    "tardif": MENU + "<div id=t></div><script>setTimeout(()=>{t.innerHTML='<h1>Accounts Overview</h1>'},1200)</script>",
    "composant": MENU + "<x-t></x-t><script>document.querySelector('x-t').attachShadow({mode:'open'}).innerHTML='<h1>Accounts Overview</h1>'</script>",
    "cadre": MENU.replace("Accounts Overview", "Menu") + "<iframe title='Comptes' width=400 height=200 srcdoc='<h1>Accounts Overview</h1>'></iframe>",
}


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    racine = tmp_path_factory.mktemp("titres")
    for nom, contenu in PAGES.items():
        (racine / f"{nom}.html").write_text(f'<!DOCTYPE html><meta charset="utf-8"><title>Banque</title><body>{contenu}</body>', encoding="utf-8")

    class Muet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), partial(Muet, directory=str(racine)))
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serveur.server_port}"
    serveur.shutdown()


def jouer(pw_page, site, tmp_path, page, attendu="Le titre « Accounts Overview » s'affiche", memoire=None):
    cas = parse_test_case(f"# CT-21 Comptes\nURL : {site}/{page}.html\n\n## Résultats attendus\n- {attendu}")
    scenario = [{"action": "check_text", "args": {"text": "Accounts Overview"}},
                {"action": "finish", "args": {"status": "PASS", "summary": "Le modèle conclut PASS"}}]
    return Agent(ScriptedProvider(scenario), memory=memoire).run(pw_page, cas, tmp_path / page)


@pytest.mark.parametrize("texte, titre", [
    ("Le titre « Comptes » s'affiche", True), ("La page « Comptes » s'affiche", True), ('Le titre de la page "Comptes" est visible', True),
    ("Alors la page «\u00a0Comptes\u00a0» s'affiche", True), ("Le titre principal « comptes » s'affiche", True),
    ("Le lien « Comptes » s'affiche", False), ("La page affiche « Comptes »", False), ("Le titre « Comptes joints » s'affiche", False),
    ("Le message « Comptes » s'affiche", False)])
def test_le_cas_attend_un_titre(texte, titre):
    assert parse_test_case(f"# CT-1 Essai\nURL : http://x.fr\n- {texte}").attend_un_titre("Comptes") is titre


def test_le_menu_ne_suffit_pas(pw_page, site, tmp_path):
    """La panne de ParaBank : le modèle dit PASS, le programme voit que le titre n'y est pas."""
    r = jouer(pw_page, site, tmp_path, "panne")
    verification = r.steps[-1]
    assert r.status == "FAIL" and verification.result.check is False
    assert "que dans un lien ou un menu" in verification.result.detail
    assert narration.action_label(verification.action) == "Vérification : le titre «\u00a0Accounts Overview\u00a0» s'affiche"
    assert jouer(pw_page, site, tmp_path, "cache").status == "FAIL"
    # Le même mot, quand le cas ne parle pas d'un titre : le lien du menu convient, comme avant
    assert jouer(pw_page, site, tmp_path, "panne", "Le lien « Accounts Overview » s'affiche").status == "PASS"


@pytest.mark.parametrize("page", ["titre", "span", "lien_titre", "coupe", "tardif", "composant", "cadre"])
def test_un_vrai_titre_est_reconnu(pw_page, site, tmp_path, page):
    assert jouer(pw_page, site, tmp_path, page).status == "PASS"


def rejouer_pytest(code, page):
    """Exécute le test généré dans la page donnée ; une AssertionError veut dire que le test échoue."""
    espace = {}
    exec(compile(code, "test_genere.py", "exec"), espace)
    espace["test_ct_21_comptes"](page)


GENERES = pytest.mark.parametrize("page", ["titre", "span", "composant", "cadre"])


@GENERES
def test_le_test_pytest_fait_pareil(pw_page, site, tmp_path, page):
    """Le titre présent : le test généré passe. Le site en panne : il échoue, comme l'agent."""
    code = generate_script(jouer(pw_page, site, tmp_path, page))
    assert ("get_by_role('heading', name='Accounts Overview')" in code) == (page != "span")
    rejouer_pytest(code, pw_page)
    if page in ("titre", "span"):
        with pytest.raises(AssertionError):
            rejouer_pytest(code.replace(f"{page}.html", "panne.html"), pw_page)


def test_le_javascript_de_robot_est_celui_de_l_agent(pw_page, site, tmp_path):
    """Les lignes du mot-clé, mises bout à bout comme le fait SeleniumLibrary, donnent le même résultat."""
    code = generate_robot(jouer(pw_page, site, tmp_path, "titre"))
    bloc = code.split("${genre}=    Execute Javascript\n")[1].split("    ...    ARGUMENTS")[0]
    javascript = "".join(ligne.removeprefix("    ...    ") for ligne in bloc.splitlines()).replace("\\\\", "\\")
    for page, genre in (("titre", "heading"), ("span", "texte"), ("panne", "lien"), ("cache", "lien")):
        pw_page.goto(f"{site}/{page}.html")
        assert pw_page.evaluate("(a) => (function () {" + javascript + "}).apply(null, a)", ["accounts  overview"]) == genre


@GENERES
def test_les_tests_robot_font_pareil(pw_page, site, tmp_path, page):
    r = jouer(pw_page, site, tmp_path, page)
    robot, bdd = generate_robot(r), generate_bdd_robot(r)
    assert "La page a pour titre    Accounts Overview" in robot
    if page != "cadre":
        assert 'la page a pour titre "Accounts Overview"' in bdd
    for nom, texte in (("robot", robot), ("bdd", bdd)):
        sortie = run_robot(texte, tmp_path / nom)
        assert sortie.returncode == 0, sortie.stdout
        if page in ("titre", "span"):
            sortie = run_robot(texte.replace(f"{page}.html", "panne.html"), tmp_path / f"{nom}2", "--variable", "DELAI:1s")
            assert sortie.returncode == 1 and "Accounts Overview" in sortie.stdout


def test_la_memoire_garde_l_exigence(pw_page, site, tmp_path):
    """Un parcours réussi puis rejoué sans IA vérifie toujours un titre."""
    memoire = Memory(tmp_path / "memoire")
    assert jouer(pw_page, site, tmp_path, "titre", memoire=memoire).memory_saved
    enregistre = json.loads(next((tmp_path / "memoire").glob("*.json")).read_text(encoding="utf-8"))
    assert '"titre": true' in json.dumps(enregistre)
    rejeu = jouer(pw_page, site, tmp_path / "rejeu", "titre", memoire=memoire)
    assert rejeu.status == "PASS" and rejeu.memory_replayed >= 1
    assert rejeu.steps[-1].action.args["titre"] is True
