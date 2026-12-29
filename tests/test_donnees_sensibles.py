"""Mots de passe du cas de test (jamais envoyés au modèle ni écrits dans les fichiers) et noms, adresses masqués."""

import json
from pathlib import Path

import pytest
from test_atelier_genere import run_on_new_page
from test_robot import run_robot

from agent import coffre
from agent.coffre import Coffre
from agent.codegen import generate_script
from agent.codegen_gherkin import generate_bdd_robot, generate_feature
from agent.codegen_robot import generate_robot
from agent.masquage import mask
from agent.memoire import Memory
from agent.prompts import build_user_message
from agent.providers import ScriptedProvider
from agent.report import build_report
from agent.runner import Agent
from agent.testcase import parse_test_case

DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"

# Comme un vrai modèle : il ne voit que le repère, et le saisit tel quel. Les trois résultats attendus de CT-00 sont
# vérifiés : un « Réussi » demande une preuve pour chacun.
CONNEXION = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
    {"action": "fill", "target": "#password", "args": {"text": "[mot de passe]"}},
    {"action": "click", "target": '[data-test="login-button"]'},
    {"action": "check_url", "args": {"contains": "inventory"}},
    {"action": "check_text", "args": {"text": "Produits"}},
    {"action": "click", "target": 'button:has-text("Ajouter au panier")'},
    {"action": "check_text", "args": {"text": "Panier (1)"}},
    {"action": "finish", "args": {"status": "PASS", "summary": "Connexion réussie"}},
]


def ct00(demo_url):
    text = (DEMO / "CT-00_demo_locale.md").read_text(encoding="utf-8")
    return parse_test_case(text.replace("http://localhost:8000", demo_url))


@pytest.fixture
def connexion(pw_page, demo_url, tmp_path):
    run = Agent(ScriptedProvider(CONNEXION)).run(pw_page, ct00(demo_url), tmp_path / "rapport")
    assert run.status == "PASS", run.summary
    return run


# --- Le coffre : repérer les mots de passe du cas de test ----------------------------------


@pytest.mark.parametrize("texte, attendu", [
    ("1. Saisir « standard_user » dans le champ Identifiant\n2. Saisir « secret_sauce » dans le champ Mot de passe",
     {"[mot de passe]": "secret_sauce"}),
    # Gherkin : le nom du champ est entre guillemets lui aussi, mais il contient le mot « Password »
    ('Quand je saisis "standard_user" dans le champ "Username"\nEt je saisis "secret_sauce" dans le champ "Password"',
     {"[mot de passe]": "secret_sauce"}),
    ("1. Saisir « Admin » dans Username et « admin123 » dans le champ Password", {"[mot de passe]": "admin123"}),
    ("- Le message « Mot de passe incorrect » s'affiche", {}),
    ("1. Saisir « Azerty1 » dans Mot de passe\n2. Saisir « Qwerty2 » dans Confirmation du mot de passe",
     {"[mot de passe 1]": "Azerty1", "[mot de passe 2]": "Qwerty2"}),
    ("1. Saisir « bonjour » dans le champ Recherche", {}),
    # Le mot « Password » dans la valeur elle-même : c'est bien le mot de passe (site The Internet)
    ("1. Saisir « SuperSecretPassword! » dans le champ Password", {"[mot de passe]": "SuperSecretPassword!"}),
    ("1. Saisir « Azerty1 » dans le champ « new_password »", {"[mot de passe]": "Azerty1"}),
    ("1. Saisir « Azerty1 » dans le champ new_password", {"[mot de passe]": "Azerty1"}),
    ('Et je saisis "MonMotDePasse2026" dans le champ "Mot de passe"', {"[mot de passe]": "MonMotDePasse2026"}),
    ("2. Taper « P@ss mot!2026 » dans le champ Mot de passe", {"[mot de passe]": "P@ss mot!2026"}),
    # Le mot n'est que dans un message affiché, ou dans un mot plus long : aucun mot de passe sur la ligne
    ("- Le message « Your email or password is incorrect! » s'affiche sous le champ « Email Address »", {}),
    ("- Avec tomsmith / SuperSecretPassword!, la page affiche « You logged into a secure area! »", {}),
])
def test_mots_de_passe_du_cas(texte, attendu):
    assert Coffre.from_case(texte).secrets == attendu


# Ce que le détecteur prenait pour un mot de passe, à tort : l'identifiant d'un compte ou un libellé de la page.
# L'IA lisait alors « [mot de passe] » à leur place, et le programme tapait l'identifiant dans le champ du mot de passe.
@pytest.mark.parametrize("texte", [
    # Le mot de passe est déjà un blanc ou un repère : la valeur entre guillemets d'à côté est autre chose
    "Le compte de test « agent@exemple.fr » existe et est actif. Le mot de passe est <mot de passe>.",
    "Compte de test : identifiant « agent@exemple.fr », mot de passe <mot de passe>.",
    "Compte de test : identifiant « admin », mot de passe <mot de passe>.",
    "Compte de test : identifiant « admin », mot de passe {secret:RECETTE}.",
    # Une valeur présentée comme l'identifiant, ou qui a la forme d'une adresse e-mail
    "Identifiant « agent@exemple.fr » connu, mot de passe incorrect saisi volontairement.",
    "Identifiant « admin » connu, mot de passe incorrect saisi volontairement.",
    "Le compte « agent@exemple.fr » sert à la saisie d'un mot de passe erroné.",
    "1. Saisir « agent@exemple.fr » et un mot de passe erroné",
    # Le mot de passe est tapé par un blanc ou un repère : la valeur d'un autre champ, plus loin, n'est pas lui
    "1. Saisir <mot de passe> dans le champ Password puis « Paris » dans le champ Ville",
    "1. Saisir {secret:RECETTE} dans le champ Mot de passe et « Paris » dans le champ Ville",
    # Le mot n'est que dans le nom d'un champ, et personne n'y tape rien
    "Et que les champs « Username / email » et « Password » sont vides",
    'Alors les champs "Identifiant" et "Mot de passe" sont visibles',
    # Un résultat attendu décrit ce que la page montre : ses libellés ne sont pas des mots de passe
    ("# CT-1 Refus de connexion\nURL : https://exemple.test/\n\n## Étapes\n1. Cliquer sur le bouton Sign in\n\n"
     "## Résultats attendus\n- Le champ Password reste affiché et les liens « Forgot password? » et "
     "« Register as a new customer » restent visibles\n"),
])
def test_ni_un_identifiant_ni_un_libelle_ne_sont_des_mots_de_passe(texte, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)  # le secret déclaré d'un des textes : sans valeur ici
    assert Coffre.from_case(texte).secrets == {}


@pytest.mark.parametrize("texte, attendu", [
    ("Compte de démonstration : identifiant « standard_user », mot de passe « secret_sauce »", "secret_sauce"),
    ("Saisir l'identifiant « admin » puis le mot de passe « admin »", "admin"),
    ("Saisir {secret:LOGIN} dans Identifiant et « azerty » dans le champ Mot de passe", "azerty"),
    ("Saisir <identifiant> dans Identifiant et « azerty » dans le champ Mot de passe", "azerty"),
    ("Le mot de passe du compte est « secret_sauce »", "secret_sauce"),
    # Plusieurs champs sur la ligne : le mot de passe est ce qu'on tape « dans » son champ, pas la valeur la plus proche
    ("1. Saisir « secret_sauce » dans le champ Mot de passe et « Paris » dans le champ Ville", "secret_sauce"),
    ("1. Saisir « secret_sauce » dans Password et « Admin » dans Username", "secret_sauce"),
    ('Quand je saisis "secret_sauce" dans le champ "Password" et "Paris" dans le champ "Ville"', "secret_sauce"),
    ("1. Saisir « Azerty1 » dans le champ Nouveau mot de passe puis « Paris » dans Ville", "Azerty1"),
    ("1. Saisir « Paris » dans Ville et le mot de passe « secret_sauce »", "secret_sauce"),
    ("1. Saisir « Paris » dans Ville, mot de passe « secret_sauce »", "secret_sauce"),
    # À égale distance du mot « mot de passe », c'est ce qui le suit
    ("Ville « Paris » : mot de passe : « secret_sauce »", "secret_sauce"),
])
def test_un_vrai_mot_de_passe_reste_cache(texte, attendu, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_LOGIN", raising=False)
    assert Coffre.from_case(texte).secrets == {"[mot de passe]": attendu}


def test_un_mot_de_passe_tape_a_une_etape_reste_cache_dans_le_resultat_attendu():
    """Le résultat attendu ne donne plus de mot de passe, mais celui d'une étape y est caché comme partout."""
    cas = ("# CT-2 Mot de passe trop court\nURL : https://exemple.test/\n\n## Étapes\n"
           "1. Saisir « abc12 » dans le champ Mot de passe\n\n## Résultats attendus\n- Le mot de passe « abc12 » est refusé\n")
    coffre_du_cas = Coffre.from_case(cas)
    assert coffre_du_cas.secrets == {"[mot de passe]": "abc12"}
    assert "abc12" not in coffre_du_cas.hide(cas) and "- Le mot de passe « [mot de passe] » est refusé" in coffre_du_cas.hide(cas)


def test_repere_en_mot_entier():
    vault = Coffre({"[mot de passe]": "admin"})
    assert vault.hide("Mot de passe admin pour l'administrateur") == "Mot de passe [mot de passe] pour l'administrateur"
    assert vault.reveal("[mot de passe]") == "admin"


# --- Le modèle ne voit jamais le mot de passe ; le rapport et la mémoire non plus ---------


def test_le_modele_ne_voit_que_le_repere(connexion):
    message = build_user_message(connexion.case, connexion.steps, connexion.final_page or _observation())
    assert "secret_sauce" not in message and "Saisir « [mot de passe] » dans le champ Mot de passe" in message
    assert '3. fill [2] "[mot de passe]" -> OK' in message  # l'historique garde le repère


def _observation():
    from agent.browser import Observation

    return Observation(url="https://exemple.fr/", title="Exemple", text="")


def test_le_programme_tape_le_vrai_mot_de_passe(connexion):
    """Le modèle a saisi le repère : la connexion a réussi, donc le programme a tapé le vrai mot de passe."""
    assert connexion.steps[2].action.args["text"] == "[mot de passe]" and connexion.steps[2].result.ok
    assert connexion.checks[0].result.check


def test_rien_dans_le_rapport(connexion):
    report = build_report(connexion)
    assert "secret_sauce" not in report and "`#password` ← « [mot de passe] »" in report


def test_un_vrai_mot_de_passe_saisi_est_note_avec_son_repere(pw_page, demo_url, tmp_path):
    """La démo sans IA tape le vrai mot de passe : l'étape garde quand même le repère."""
    scenario = [dict(CONNEXION[1], args={"text": "secret_sauce"}) if step is CONNEXION[1] else step for step in CONNEXION]
    run = Agent(ScriptedProvider(scenario)).run(pw_page, ct00(demo_url), tmp_path / "rapport")
    assert run.status == "PASS" and run.steps[2].action.args["text"] == "[mot de passe]"


def test_une_verification_du_mot_de_passe_ne_l_ecrit_nulle_part(pw_page, tmp_path):
    """« Vérifier que le champ affiche le mot de passe saisi » : le programme compare le vrai mot de passe, mais le résultat
    de l'étape, les rapports et les tests générés ne gardent que son repère."""
    from agent.resultat import summary

    (tmp_path / "page.html").write_text(
        '<input id="mdp" type="text" aria-label="Mot de passe"><p>Votre mot de passe est s3cret-du-test</p>'
        """<button id="montrer" onclick="alert('Mot de passe : ' + document.getElementById('mdp').value)">Montrer</button>""",
        encoding="utf-8")
    cas = parse_test_case(f"# CT-80 Mot de passe affiché\nURL : {(tmp_path / 'page.html').as_uri()}\n\n## Étapes\n"
                          "1. Saisir « s3cret-du-test » dans le champ Mot de passe\n\n"
                          "## Résultats attendus\n- Le champ Mot de passe affiche le mot de passe saisi\n")
    run = Agent(ScriptedProvider([
        {"action": "fill", "target": "#mdp", "args": {"text": "[mot de passe]"}},
        {"action": "check_value", "target": "#mdp", "args": {"value": "[mot de passe]", "resultat": 1}},
        {"action": "check_text", "args": {"text": "[mot de passe]"}},
        {"action": "click", "target": "#montrer"},  # la page le redit dans une fenêtre d'alerte
        {"action": "finish", "args": {"status": "PASS", "summary": "Le mot de passe saisi s'affiche"}},
    ])).run(pw_page, cas, tmp_path / "rapport")
    assert run.steps[-1].result.dialog["message"] == "Mot de passe : [mot de passe]"
    assert run.status == "PASS" and pw_page.input_value("#mdp") == "s3cret-du-test"  # le vrai mot de passe a bien servi
    assert [step.result.detail for step in run.checks] == ["« Mot de passe » contient « [mot de passe] »",
                                                            "Texte « [mot de passe] » présent"]
    run.secrets = {"[mot de passe]": "MOT_DE_PASSE_TEST"}
    ecrits = {"rapport": build_report(run), "resultat": json.dumps(summary(run), ensure_ascii=False),
              "pytest": generate_script(run), "robot": generate_robot(run), "gherkin": generate_feature(run),
              "gherkin pour Robot": generate_bdd_robot(run)}
    assert [nom for nom, texte in ecrits.items() if "s3cret-du-test" in texte] == []
    assert "%{MOT_DE_PASSE_TEST}" in ecrits["robot"]  # le test Robot relit le mot de passe dans le fichier .env


def test_memoire_sans_mot_de_passe(pw_browser, demo_url, tmp_path):
    memory = Memory(tmp_path / "memoire")

    class Gemini(ScriptedProvider):  # la mémoire ne sert qu'aux vrais modèles
        name = "gemini"

    first = run_on_new_page(pw_browser, lambda page: Agent(Gemini(CONNEXION), memory=memory).run(
        page, ct00(demo_url), tmp_path / "r1"))
    assert first.memory_saved
    saved = memory.path(first.case).read_text(encoding="utf-8")
    assert "secret_sauce" not in saved and "[mot de passe]" in saved
    replay = run_on_new_page(pw_browser, lambda page: Agent(Gemini([]), memory=memory).run(
        page, ct00(demo_url), tmp_path / "r2"))
    assert replay.status == "PASS" and replay.model_calls == 0  # le repère rejoué, le vrai mot de passe tapé


# --- Les tests générés lisent le mot de passe dans le fichier .env -------------------------


def test_tests_generes_sans_mot_de_passe(connexion, pw_browser, tmp_path, monkeypatch):
    name = "MOT_DE_PASSE_127_0_0_1"  # le site de démo des tests : 127.0.0.1
    monkeypatch.setenv(name, "secret_sauce")

    code = generate_script(connexion)
    assert "secret_sauce" not in code
    assert f"page.get_by_placeholder('Mot de passe', exact=True).fill(secret({name!r}))" in code
    assert "load_dotenv(find_dotenv(usecwd=True))" in code
    namespace = {}
    exec(compile(code, "test_genere.py", "exec"), namespace)
    run_on_new_page(pw_browser, namespace[f"test_{connexion.case.slug}"])

    robot = generate_robot(connexion)
    assert "secret_sauce" not in robot
    assert f"    Input Password    css:#password    %{{{name}}}\n" in robot
    assert "Suite Setup       Charger les mots de passe\n" in robot and "\nCharger les mots de passe\n" in robot
    result = run_robot(robot, tmp_path / "classique")
    assert result.returncode == 0, result.stdout

    feature = generate_feature(connexion)
    assert "secret_sauce" not in feature
    assert f'    Et je saisis le mot de passe "{name}" dans le champ "Mot de passe"\n' in feature
    bdd = generate_bdd_robot(connexion)
    assert "secret_sauce" not in bdd and "Input Password    css:#password    %{${variable}}" in bdd
    result = run_robot(bdd, tmp_path / "gherkin")
    assert result.returncode == 0, result.stdout
    for journal in (tmp_path / "classique" / "robot" / "output.xml", tmp_path / "gherkin" / "robot" / "output.xml"):
        assert "secret_sauce" not in journal.read_text(encoding="utf-8")  # pas même dans le journal de Robot


def test_variable_absente(connexion, monkeypatch, tmp_path):
    """Sans la variable, le test généré dit laquelle ajouter. Le test généré lit le fichier .env du dossier où il est lancé :
    ce test-ci se place donc dans un dossier vide, pour ne pas dépendre du .env de l'ordinateur."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MOT_DE_PASSE_127_0_0_1", raising=False)
    namespace = {}
    exec(compile(generate_script(connexion), "test_genere.py", "exec"), namespace)
    with pytest.raises(RuntimeError, match="Ajoute MOT_DE_PASSE_127_0_0_1=... dans le fichier .env"):
        namespace["secret"]("MOT_DE_PASSE_127_0_0_1")


def test_fichier_env(tmp_path, monkeypatch):
    """Un mot de passe garde son nom d'un cas à l'autre ; un autre, sur le même site, prend le suivant."""
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=cle\n", encoding="utf-8")
    for name in ("MOT_DE_PASSE_SAUCEDEMO_COM", "MOT_DE_PASSE_SAUCEDEMO_COM_2"):
        monkeypatch.delenv(name, raising=False)
    url = "https://www.saucedemo.com/"
    first = coffre.store(url, Coffre({"[mot de passe]": "secret_sauce"}), ["[mot de passe]"], env)
    again = coffre.store(url, Coffre({"[mot de passe]": "secret_sauce"}), ["[mot de passe]"], env)
    other = coffre.store(url, Coffre({"[mot de passe]": "mauvais'mot"}), ["[mot de passe]"], env)
    assert first == again == {"[mot de passe]": "MOT_DE_PASSE_SAUCEDEMO_COM"}
    assert other == {"[mot de passe]": "MOT_DE_PASSE_SAUCEDEMO_COM_2"}
    assert env.read_text(encoding="utf-8") == (
        "GEMINI_API_KEY=cle\n# Mots de passe de test, lus par les tests générés (jamais écrits dans les tests)\n"
        "MOT_DE_PASSE_SAUCEDEMO_COM='secret_sauce'\nMOT_DE_PASSE_SAUCEDEMO_COM_2=\"mauvais'mot\"\n")
    from dotenv import dotenv_values

    assert dotenv_values(env)["MOT_DE_PASSE_SAUCEDEMO_COM_2"] == "mauvais'mot"


def test_execution_complete_range_le_mot_de_passe(demo_url, tmp_path, monkeypatch):
    """Une vraie exécution : le .env reçoit le mot de passe, aucun fichier produit ne le contient."""
    from agent.execution import run_case

    import threading

    monkeypatch.delenv("MOT_DE_PASSE_127_0_0_1", raising=False)
    env, results = tmp_path / ".env", []
    # run_case lance son propre Playwright : dans un autre fil, comme dans Alfred
    worker = threading.Thread(target=lambda: results.append(run_case(ct00(demo_url), ScriptedProvider(CONNEXION),
                                                                     tmp_path / "rapport", env_path=env)))
    worker.start()
    worker.join(120)
    run = results[0]
    assert run.status == "PASS" and run.secrets == {"[mot de passe]": "MOT_DE_PASSE_127_0_0_1"}
    assert "MOT_DE_PASSE_127_0_0_1='secret_sauce'" in env.read_text(encoding="utf-8")
    for produced in (tmp_path / "rapport").iterdir():
        if produced.is_file():
            assert "secret_sauce" not in produced.read_text(encoding="utf-8", errors="ignore"), produced.name
    assert json.loads((tmp_path / "rapport" / "resultat.json").read_text(encoding="utf-8"))["statut"] == "PASS"


# --- Noms et adresses ------------------------------------------------------------------


@pytest.mark.parametrize("texte, attendu", [
    ("Bonjour Jean Dupont, votre commande est prête.", "Bonjour [nom masqué], votre commande est prête."),
    ("Logged in as Alfred Campagne", "Logged in as [nom masqué]"),
    ("Livraison : 12 rue de la Paix, 75002 Paris. Merci !", "Livraison : [adresse masquée]. Merci !"),
    ("Adresse : 3 bis avenue Victor Hugo", "Adresse : [adresse masquée]"),
    ("Ship to 221 Baker Street", "Ship to [adresse masquée]"),
    ('[3] input type=text name="lastname" label="Nom" valeur="Dupont"',
     '[3] input type=text name="lastname" label="Nom" valeur="[donnée personnelle masquée]"'),
    ('[5] input type=text label="Code postal" autocomplete="postal-code" valeur="75002"',
     '[5] input type=text label="Code postal" autocomplete="postal-code" valeur="[donnée personnelle masquée]"'),
])
def test_noms_et_adresses_masques(texte, attendu):
    assert mask(texte) == attendu


@pytest.mark.parametrize("texte", [
    "Welcome to our store",
    "Commande 10234 Expédiée le 12 mars",
    '[4] input type=text name="username" label="Username" valeur="standard_user"',
    '[6] input type=text label="Ville" valeur=""',
])
def test_pas_un_nom_ni_une_adresse(texte):
    assert mask(texte) == texte


def test_un_nom_donne_par_le_cas_reste_visible():
    assert mask("Logged in as Alfred Campagne", "Vérifier que « Alfred Campagne » s'affiche") == "Logged in as Alfred Campagne"
    assert mask('[3] input label="Nom" valeur="Dupont"', "Saisir « Dupont » dans le champ Nom") == '[3] input label="Nom" valeur="Dupont"'


def test_champ_d_adresse_signale_au_modele(pw_page):
    from agent.browser import observe

    pw_page.set_content('<label for="cp">Code postal</label><input id="cp" autocomplete="postal-code" value="75002">'
                        '<input id="q" autocomplete="off" aria-label="Recherche">')
    lines = observe(pw_page).to_prompt()
    assert 'autocomplete="postal-code" valeur="75002"' in lines and 'autocomplete="off"' not in lines
    assert 'valeur="[donnée personnelle masquée]"' in mask(lines)
