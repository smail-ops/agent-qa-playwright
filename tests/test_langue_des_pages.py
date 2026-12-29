"""Alfred ouvre un site dans la même langue, que sa fenêtre soit visible ou cachée.

Vu en recette sur un site en plusieurs langues : la fenêtre cachée de l'analyse demandait l'anglais (le réglage d'un
navigateur sans fenêtre), la fenêtre visible du test demandait la langue de l'ordinateur. Les cas proposés citaient
donc « Username / email », que le test, en français, ne trouvait pas.

La langue est maintenant fixée par Alfred, partout où il ouvre un site : le français, ou celle de ALFRED_LANGUE.
Et les tests qu'il génère la reprennent, pour retrouver les mêmes libellés au rejeu.
"""

import http.server
import threading
from types import SimpleNamespace

import pytest

from test_industrialisation import in_thread

from agent import navigateur
from agent.analyse import analyse_site
from agent.codegen import generate_script
from agent.codegen_robot import generate_robot
from agent.controles import Chargement
from agent.execution import run_case
from agent.providers import ScriptedProvider
from agent.smoke import OutilsAlfred
from agent.testcase import parse_test_case

TEXTES = {True: ("Connexion", "Identifiant", "Se connecter"), False: ("Sign in", "Username", "Log in")}
PAGE = """<!doctype html><html lang="{code}"><head><meta charset="utf-8"><title>{titre}</title></head><body>
<h1>{titre}</h1><label>{champ} <input id="nom"></label> <button>{bouton}</button>
<p id="navigateur"></p>
<script>document.getElementById('navigateur').textContent = 'navigator.language = ' + navigator.language;</script>
</body></html>"""


class Polyglotte(http.server.BaseHTTPRequestHandler):
    """Un site en deux langues : il répond dans celle que le navigateur demande (en-tête Accept-Language)."""

    def do_GET(self):  # noqa: N802 (nom imposé par http.server)
        francais = self.headers.get("Accept-Language", "").lower().startswith("fr")
        titre, champ, bouton = TEXTES[francais]
        corps = PAGE.format(code="fr" if francais else "en", titre=titre, champ=champ, bouton=bouton).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Polyglotte)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serveur.server_port}"
    serveur.shutdown()
    serveur.server_close()


@pytest.fixture(autouse=True)
def sans_reglage(monkeypatch):
    monkeypatch.delenv("ALFRED_LANGUE", raising=False)


# --- Le réglage ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("reglage, langue", [
    (None, "fr-FR"),  # sans réglage : le français
    ("en-US", "en-US"), ("de", "de"), ("pt-BR", "pt-BR"), (" en-GB ", "en-GB"),
    # Mal écrit : Alfred garde le français plutôt que de donner n'importe quoi au navigateur
    ("", "fr-FR"), ("fr_FR", "fr-FR"), ("français", "fr-FR"), ("en-US; rm -rf", "fr-FR"), ("x" * 40, "fr-FR"),
])
def test_la_langue_d_alfred(reglage, langue, monkeypatch):
    if reglage is not None:
        monkeypatch.setenv("ALFRED_LANGUE", reglage)
    assert navigateur.langue() == langue


def test_les_reglages_d_une_fenetre_portent_la_langue(monkeypatch):
    assert navigateur.options_contexte(None, None)["locale"] == "fr-FR"
    appareils = SimpleNamespace(devices={"iPhone 15": {"viewport": {"width": 393, "height": 659}, "is_mobile": True}})
    telephone = navigateur.options_contexte(appareils, "iPhone 15")
    assert telephone["locale"] == "fr-FR" and telephone["is_mobile"] is True
    monkeypatch.setenv("ALFRED_LANGUE", "en-GB")
    assert navigateur.options_contexte(None, None)["locale"] == "en-GB"


# --- Partout où Alfred ouvre un site ------------------------------------------------------------------

CAS = """# CT-90 Page de connexion
URL : {url}/

## Étapes
1. Ouvrir la page

## Résultats attendus
- Le titre « {titre} » s'affiche
- Le texte « navigator.language = {langue} » s'affiche
"""


def mission(url, tmp_path, titre, langue):
    scenario = [{"action": "check_text", "args": {"text": titre, "titre": True}},
                {"action": "check_text", "args": {"text": f"navigator.language = {langue}"}},
                {"action": "finish", "args": {"status": "PASS", "summary": "Tout est bon"}}]
    cas = parse_test_case(CAS.format(url=url, titre=titre, langue=langue))
    # run_case et analyse_site lancent leur propre Playwright : dans un autre fil que celui des tests, comme dans Alfred
    return in_thread(lambda: run_case(cas, ScriptedProvider(scenario), tmp_path / "rapport", env_path=None))


def test_une_mission_en_fenetre_cachee_lit_le_site_en_francais(site, tmp_path):
    """Avant : la fenêtre cachée demandait l'anglais, et ce cas, écrit devant la fenêtre visible, échouait."""
    run = mission(site, tmp_path, "Connexion", "fr-FR")
    assert run.status == "PASS", run.summary
    assert run.langue == "fr-FR"


def test_la_langue_des_missions_se_regle(site, tmp_path, monkeypatch):
    monkeypatch.setenv("ALFRED_LANGUE", "en-GB")
    run = mission(site, tmp_path, "Sign in", "en-GB")
    assert run.status == "PASS", run.summary
    assert run.langue == "en-GB"


def test_l_analyse_lit_le_site_dans_la_langue_des_missions(site, monkeypatch):
    """Les cas proposés citent les libellés que le test verra : « Identifiant », pas « Username »."""
    page = in_thread(lambda: analyse_site(f"{site}/")).pages[0]
    assert page.title == "Connexion" and "Identifiant" in page.to_prompt(1) and "Username" not in page.to_prompt(1)
    monkeypatch.setenv("ALFRED_LANGUE", "en-US")
    assert in_thread(lambda: analyse_site(f"{site}/")).pages[0].title == "Sign in"


def test_le_smoke_test_et_l_audit_aussi(site, pw_page, pw_browser, monkeypatch):
    monkeypatch.setenv("ALFRED_LANGUE", "de-DE")  # ni l'anglais du navigateur sans fenêtre, ni un français écrit en dur
    onglet = OutilsAlfred(pw_page, f"{site}/")._nouvel_onglet()[0]
    onglet.goto(f"{site}/")
    assert onglet.locator("#navigateur").inner_text() == "navigator.language = de-DE"
    onglet.context.close()
    chargement = Chargement(pw_browser, f"{site}/", attendre_calme=False)  # il charge la page en s'ouvrant
    try:
        assert chargement.page.locator("#navigateur").inner_text() == "navigator.language = de-DE"
    finally:
        chargement.contexte.close()


# --- Les tests générés reprennent la langue --------------------------------------------------------------


def test_le_test_pytest_genere_ouvre_le_site_dans_la_meme_langue(site, tmp_path):
    run = mission(site, tmp_path, "Connexion", "fr-FR")
    script = generate_script(run)
    assert "def browser_context_args(browser_context_args):" in script
    assert 'return {**browser_context_args, "locale": "fr-FR"}' in script
    assert "la langue de l'agent (fr-FR)" in script
    compile(script, "test_genere.py", "exec")  # le fichier reste un programme Python valide
    # Une exécution d'avant ce réglage n'a pas noté sa langue : son test généré ne change pas
    run.langue = ""
    assert "browser_context_args" not in generate_script(run)


def test_le_test_robot_genere_demande_la_meme_langue_a_chrome(site, tmp_path):
    run = mission(site, tmp_path, "Connexion", "fr-FR")
    robot = generate_robot(run)
    assert '"intl.accept_languages": "fr-FR,fr"' in robot
    run.langue = ""
    assert "intl.accept_languages" not in generate_robot(run)
