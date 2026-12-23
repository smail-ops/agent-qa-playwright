"""La démo CT-90 finit par une option « dessinée » : le vrai bouton radio est caché sous son libellé, qui reçoit le clic.

C'est le panier de sweetshop.netlify.app (CT-49) : l'agent se bloquait sur « Standard Shipping », après trois clics
refusés par Playwright. Il clique maintenant sur le libellé, comme un utilisateur, et les trois tests générés aussi.
Le vrai SeleniumLibrary les rejoue dans GitHub Actions (job robot).
"""

import json
from pathlib import Path

import pytest
from test_atelier_genere import run_on_new_page
from test_robot import run_robot

from agent.codegen import generate_script
from agent.codegen_gherkin import generate_bdd_robot, generate_feature
from agent.codegen_robot import generate_robot
from agent.memoire import Memory
from agent.providers import ScriptedProvider
from agent.report import build_report
from agent.runner import Agent
from agent.testcase import parse_test_case

DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"
SCENARIO = json.loads((DEMO / "scenario_CT-90.json").read_text(encoding="utf-8"))
MOT_DE_PASSE = "MOT_DE_PASSE_127_0_0_1"  # les tests générés lisent le mot de passe de la démo dans le fichier .env


def ct90(demo_url):
    text = (DEMO / "CT-90_demo_tri_et_commande.md").read_text(encoding="utf-8")
    return parse_test_case(text.replace("http://localhost:8000", demo_url))


@pytest.fixture(scope="module")
def run90(pw_browser, demo_url, tmp_path_factory):
    folder = tmp_path_factory.mktemp("ct90") / "rapport"
    result = run_on_new_page(pw_browser, lambda page: Agent(ScriptedProvider(SCENARIO)).run(page, ct90(demo_url), folder))
    assert result.status == "PASS", result.summary
    return result


def test_l_agent_choisit_l_option_par_son_libelle(run90):
    choix = next(step for step in run90.steps if step.result.via is not None)
    assert choix.result.detail.endswith('label="Emballage cadeau (+2 €)", par son libellé')
    assert choix.result.element.selector == "#emballage-cadeau" and choix.result.via.selector == 'label[for="emballage-cadeau"]'
    verifications = [step.result.detail for step in run90.checks][-2:]
    assert verifications == ["« Emballage cadeau (+2 €) » est coché", "Texte « Emballage cadeau : 2 € de plus » présent"]
    assert "| click | `#emballage-cadeau` | OK |" in build_report(run90)  # le rapport parle de l'option, pas du libellé


def test_script_pytest(run90, pw_browser, monkeypatch):
    monkeypatch.setenv(MOT_DE_PASSE, "secret_sauce")
    code = generate_script(run90)
    assert ("    # La case est dessinée par son libellé : c'est lui qui reçoit le clic, comme pour un utilisateur\n"
            "    page.get_by_text('Emballage cadeau (+2 €)', exact=True).click()\n"
            "    expect(page.get_by_role('radio', name='Emballage cadeau (+2 €)', exact=True)).to_be_checked()\n") in code
    namespace = {}
    exec(compile(code, "test_genere.py", "exec"), namespace)
    run_on_new_page(pw_browser, namespace[f"test_{run90.case.slug}"])  # lève une erreur si le parcours ne se rejoue pas


def test_test_robot(run90, tmp_path, monkeypatch):
    monkeypatch.setenv(MOT_DE_PASSE, "secret_sauce")
    code = generate_robot(run90)
    # Selenium refuserait le clic sur l'<input> caché : le test clique sur le libellé, et lit l'état de l'<input>
    assert ('    Cliquer    css:label[for="emballage-cadeau"]\n'
            "    Wait Until Keyword Succeeds    ${DELAI}    200ms    Element Attribute Value Should Be"
            "    css:#emballage-cadeau    checked    true\n") in code
    result = run_robot(code, tmp_path)
    assert result.returncode == 0, result.stdout


def test_scenario_gherkin(run90, tmp_path, monkeypatch):
    monkeypatch.setenv(MOT_DE_PASSE, "secret_sauce")
    assert ('    Quand je clique sur l\'option "Emballage cadeau (+2 €)"\n'
            '    Alors l\'option "Emballage cadeau (+2 €)" est cochée\n') in generate_feature(run90)
    code = generate_bdd_robot(run90)
    assert 'je clique sur l\'option "Emballage cadeau (+2 €)"\n    Cliquer    css:label[for="emballage-cadeau"]\n' in code
    result = run_robot(code, tmp_path)
    assert result.returncode == 0, result.stdout


def test_parcours_memorise_rejoue_sans_modele(pw_browser, demo_url, tmp_path):
    """La mémoire garde l'option, pas le libellé : au rejeu, le programme retrouve le libellé tout seul."""
    memory = Memory(tmp_path / "memoire")
    premier = run_on_new_page(pw_browser, lambda page: Agent(ScriptedProvider(SCENARIO), memory=memory)
                              .run(page, ct90(demo_url), tmp_path / "r1"))
    assert premier.status == "PASS"

    class Muet:  # le rejeu ne doit pas appeler le modèle
        name = model = "muet"

        def complete(self, *args, **kwargs):
            raise AssertionError("le modèle a été appelé pendant le rejeu")

    rejeu = run_on_new_page(pw_browser, lambda page: Agent(Muet(), memory=memory).run(page, ct90(demo_url), tmp_path / "r2"))
    assert rejeu.status == "PASS", rejeu.summary
    assert any(step.result.via is not None for step in rejeu.steps)
