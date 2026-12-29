"""Un mot de passe peut être déclaré dans le cas, sans y être écrit : {secret:NOM}.

Jusqu'ici, le programme devinait les mots de passe d'un cas : un mot-clé et des guillemets sur la même ligne.
« Se connecter avec admin / Tr0ub4dor » partait donc en clair vers l'IA et dans le rapport. Et un mot de passe
deviné reste écrit dans le fichier du cas.

Le testeur peut maintenant écrire {secret:RECETTE} dans une étape. La valeur se lit dans la variable
ALFRED_SECRET_RECETTE (fichier .env) : elle n'est ni dans le cas, ni dans ce que lit l'IA, ni dans le rapport.
Seules les variables qui commencent par ALFRED_SECRET_ se lisent ainsi : une clé d'API ne peut pas être tapée
dans une page. La détection d'avant reste, en filet de sécurité.
"""

import pytest

from agent import coffre, solutions
from agent.actions import Action
from agent.codegen import generate_script
from agent.coffre import Coffre
from agent.execution import store_secrets
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case

VRAI = "Tr0ub4dor&3"
ETAPE = "Saisir {secret:RECETTE} dans le champ Mot de passe"


@pytest.fixture
def recette(monkeypatch):
    monkeypatch.setenv("ALFRED_SECRET_RECETTE", VRAI)


# --- Le coffre ----------------------------------------------------------------------------


def test_un_secret_declare_se_lit_dans_sa_variable(recette):
    coffre_du_cas = Coffre.from_case(f"1. {ETAPE}\n")
    assert coffre_du_cas.secrets == {"{secret:RECETTE}": VRAI} and coffre_du_cas.manquants == []
    # Le cas ne contient pas le mot de passe : ce que lit l'IA est le cas tel qu'il est écrit
    assert coffre_du_cas.hide(f"1. {ETAPE}\n") == f"1. {ETAPE}\n"
    # Si la page l'affiche, il redevient son repère avant d'aller à l'IA, au rapport ou à la mémoire
    assert coffre_du_cas.hide(f"Mot de passe saisi : {VRAI}") == "Mot de passe saisi : {secret:RECETTE}"
    saisie = Action("fill", {"ref": 3, "text": "{secret:RECETTE}"})
    assert coffre_du_cas.reveal_action(saisie).args == {"ref": 3, "text": VRAI}
    assert coffre_du_cas.hide_action(coffre_du_cas.reveal_action(saisie)) == saisie


def test_le_nom_s_ecrit_en_majuscules_ou_non(recette):
    """{secret:recette} lit la même variable, ALFRED_SECRET_RECETTE. Le repère reste celui que le cas écrit."""
    assert Coffre.from_case("Saisir {secret:recette} dans le champ Mot de passe").secrets == {"{secret:recette}": VRAI}


@pytest.mark.parametrize("nom", ["GEMINI_API_KEY", "ANTHROPIC_API_KEY", "PATH", "HOME", "CLE_DE_L_ENTREPRISE"])
def test_seules_les_variables_d_alfred_se_lisent(nom, monkeypatch):
    """Un cas (reçu d'un collègue, proposé par une IA) ne peut pas faire taper une clé d'API ni une autre variable
    de l'ordinateur dans une page : seules celles qui commencent par ALFRED_SECRET_ sont lues."""
    monkeypatch.setenv(nom, "valeur-qui-ne-doit-pas-sortir")
    lu = Coffre.from_case(f"Saisir {{secret:{nom}}} dans le champ Recherche")
    assert lu.secrets == {} and lu.manquants == [nom]
    saisie = Action("fill", {"ref": 1, "text": f"{{secret:{nom}}}"})
    assert lu.reveal_action(saisie) == saisie  # le repère est tapé tel quel, pas la valeur


def test_un_secret_sans_valeur_est_note_manquant(monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    monkeypatch.setenv("ALFRED_SECRET_VIDE", "   ")
    lu = Coffre.from_case(f"1. {ETAPE}\n2. Saisir {{secret:VIDE}} dans le champ Code\n3. Encore {{secret:RECETTE}}\n")
    assert lu.secrets == {} and lu.manquants == ["RECETTE", "VIDE"]


def test_rien_ne_manque_quand_chaque_secret_a_sa_valeur(recette):
    assert Coffre().manque() == "" and Coffre.from_case(f"1. {ETAPE}\n").manque() == ""
    assert Coffre.from_case("1. Saisir « secret_sauce » dans le champ Mot de passe\n").manque() == ""


def test_la_detection_d_avant_reste_en_filet(recette):
    """Un mot de passe entre guillemets, sur une ligne qui parle de mot de passe, est toujours caché."""
    cas = f"1. {ETAPE}\n2. Saisir « secret_sauce » dans le champ Ancien mot de passe\n"
    lu = Coffre.from_case(cas)
    assert lu.secrets == {"[mot de passe]": "secret_sauce", "{secret:RECETTE}": VRAI}
    assert lu.hide(cas) == f"1. {ETAPE}\n2. Saisir « [mot de passe] » dans le champ Ancien mot de passe\n"


def test_un_repere_entre_guillemets_n_est_pas_pris_pour_un_mot_de_passe(recette):
    """« Saisir « {secret:RECETTE} » dans le champ Mot de passe » : le repère reste le repère."""
    lu = Coffre.from_case("Saisir « {secret:RECETTE} » dans le champ Mot de passe")
    assert lu.secrets == {"{secret:RECETTE}": VRAI}


@pytest.mark.parametrize("ecriture", ["{secret:}", "{secret:9A}", "{secret:DEUX MOTS}", "{ secret:RECETTE }", "{secret RECETTE}",
                                      "{secrets:RECETTE}", "secret:RECETTE"])
def test_une_ecriture_approchante_n_est_pas_un_secret(ecriture, recette):
    lu = Coffre.from_case(f"Saisir {ecriture} dans le champ Code")
    assert lu.secrets == {} and lu.manquants == []


def test_le_secret_du_cas_d_origine_reste_cache_dans_une_variante(recette):
    """Une variante de chasse est jouée avec le coffre de son cas d'origine : un secret que seule l'origine déclare est
    caché aussi si la page l'affiche."""
    lu = Coffre.from_case("1. Ouvrir la page du compte\n", f"1. {ETAPE}\n")
    assert lu.secrets == {"{secret:RECETTE}": VRAI}
    assert lu.hide(f"Bonjour, votre mot de passe est {VRAI}") == "Bonjour, votre mot de passe est {secret:RECETTE}"


def test_une_variante_de_chasse_ne_recoit_jamais_la_valeur(recette):
    """Batrang réécrit le cas en variantes, dans le dossier des rapports : le repère y reste, la valeur n'y va pas.
    Un mot de passe deviné, lui, était déjà écrit dans le cas : il y retourne, comme avant."""
    lu = Coffre.from_case(f"1. {ETAPE}\n2. Saisir « secret_sauce » dans le champ Ancien mot de passe\n")
    variante = "Saisir {secret:RECETTE} puis [mot de passe] dans le champ Mot de passe"
    assert lu.reveal(variante) == "Saisir {secret:RECETTE} puis secret_sauce dans le champ Mot de passe"


# --- Une mission --------------------------------------------------------------------------

CAS = """# CT-71 Connexion avec un secret déclaré
URL : {url}/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Saisir {{secret:DEMO}} dans le champ Mot de passe
3. Cliquer sur « Connexion »

## Résultats attendus
- L'URL contient « inventory »
"""
PARCOURS = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
    {"action": "fill", "target": "#password", "args": {"text": "{secret:DEMO}"}},
    {"action": "click", "target": "[data-test=\"login-button\"]"},
    {"action": "check_url", "args": {"contains": "inventory"}},
    {"action": "finish", "args": {"status": "PASS", "summary": "Connecté"}},
]


def test_une_mission_tape_le_secret_sans_jamais_le_noter(pw_page, demo_url, tmp_path, monkeypatch):
    monkeypatch.setenv("ALFRED_SECRET_DEMO", "secret_sauce")
    run = Agent(ScriptedProvider(PARCOURS)).run(pw_page, parse_test_case(CAS.format(url=demo_url)), tmp_path / "rapport")
    assert run.status == "PASS", run.summary  # la vraie valeur a été tapée : la connexion a réussi
    note = repr([(step.action.args, step.result.detail, step.result.value) for step in run.steps])
    assert "secret_sauce" not in note and "{secret:DEMO}" in note
    # Les tests générés lisent la même variable, et rien de nouveau n'est écrit dans le .env
    env = tmp_path / ".env"
    assert coffre.env_names(run) == {"{secret:DEMO}": "ALFRED_SECRET_DEMO"}
    assert store_secrets(run, env) == {"{secret:DEMO}": "ALFRED_SECRET_DEMO"} and not env.exists()
    script = generate_script(run)
    assert "secret('ALFRED_SECRET_DEMO')" in script and "secret_sauce" not in script


def test_un_secret_manquant_bloque_avant_la_premiere_action(pw_page, demo_url, tmp_path, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_DEMO", raising=False)
    moteur = ScriptedProvider(PARCOURS)
    run = Agent(moteur).run(pw_page, parse_test_case(CAS.format(url=demo_url)), tmp_path / "rapport")
    assert run.status == "BLOQUE" and run.interruption == "secret"
    assert run.summary == ("Secret manquant : le cas écrit {secret:DEMO}, mais la variable ALFRED_SECRET_DEMO n'a pas de valeur. "
                           "Ajoutez la ligne ALFRED_SECRET_DEMO=… dans le fichier .env, puis relancez Alfred.")
    assert [step.action.name for step in run.steps] == ["goto"] and run.model_calls == 0  # le modèle n'a rien joué
    assert pw_page.input_value("#password") == ""
    propose = solutions.proposer(run)
    assert [solution.code for solution in propose] == ["secret"]
    assert propose[0].constat == "La variable ALFRED_SECRET_DEMO n'a pas de valeur."
    assert propose[0].proposition == "Ajouter la ligne ALFRED_SECRET_DEMO=… dans le fichier .env, relancer Alfred, puis relancer le cas."
    assert propose[0].a_copier == "ALFRED_SECRET_DEMO=" and propose[0].relance is None  # au testeur d'agir : rien à appliquer


def test_plusieurs_secrets_manquants_sont_tous_nommes(pw_page, demo_url, tmp_path, monkeypatch):
    for nom in ("ALFRED_SECRET_DEMO", "ALFRED_SECRET_CODE"):
        monkeypatch.delenv(nom, raising=False)
    cas = CAS.format(url=demo_url).replace("3. Cliquer", "3. Saisir {secret:CODE} dans le champ Code\n4. Cliquer")
    run = Agent(ScriptedProvider(PARCOURS)).run(pw_page, parse_test_case(cas), tmp_path / "rapport")
    assert run.status == "BLOQUE" and run.summary == (
        "Secrets manquants : les variables ALFRED_SECRET_DEMO et ALFRED_SECRET_CODE n'ont pas de valeur. Ajoutez une ligne pour "
        "chacune dans le fichier .env (NOM=…), puis relancez Alfred.")
    (solution,) = solutions.proposer(run)
    assert solution.constat == "Les variables ALFRED_SECRET_DEMO et ALFRED_SECRET_CODE n'ont pas de valeur."
    assert solution.a_copier == "ALFRED_SECRET_DEMO=\nALFRED_SECRET_CODE="


# --- L'alerte : une étape qui tape un mot de passe que rien ne cache --------------------------------


@pytest.mark.parametrize("etape", [
    "Saisir le mot de passe Tr0ub4dor dans le champ Password",
    "Taper Tr0ub4dor comme mot de passe",
    "Renseigner le code PIN 4821",
    "Enter the password hunter2 in the Password field",
    "Se connecter avec admin / Tr0ub4dor",
    "Connexion avec le compte admin et Tr0ub4dor",
    "Log in with admin / hunter2",
])
def test_une_etape_qui_tape_un_mot_de_passe_en_clair_est_signalee(etape):
    alertes = coffre.alertes(f"# CT-01 Connexion\nURL : https://exemple.fr\n\n## Étapes\n1. Ouvrir la page\n2. {etape}\n")
    assert alertes == [f"Étape « {etape} » : je n'y vois aucun mot de passe à cacher. S'il est écrit sans guillemets, il part "
                       "en clair vers l'IA et dans le rapport. Écrivez {secret:NOM} à sa place, avec sa valeur dans le fichier .env."]


@pytest.mark.parametrize("etape", [
    "Saisir « Tr0ub4dor » dans le champ Mot de passe",  # deviné : caché
    "Saisir {secret:RECETTE} dans le champ Mot de passe",  # déclaré
    "Cliquer sur « Mot de passe oublié »",  # aucun mot de passe à taper
    "Vérifier que le message « Mot de passe incorrect » s'affiche",
    "Laisser le champ Mot de passe vide",
    "Se connecter",  # sans identifiants écrits sur la ligne
    "Saisir « standard_user » dans le champ Identifiant",  # on tape, mais pas un mot de passe
    "Saisir 75011 dans le champ Code postal",
    "Cliquer sur « Se connecter avec Google »",
])
def test_une_etape_sans_mot_de_passe_en_clair_n_est_pas_signalee(etape):
    assert coffre.alertes(f"## Étapes\n1. {etape}\n") == []


@pytest.mark.parametrize("marque, phrase", [
    ("# CT-11 ", "Tentative de connexion avec les champs vides"),
    ("# US-01 ", "Connexion avec le compte de test : Aspect de la page de connexion à l'ouverture"),
    ("## ", "Se connecter avec un compte de démonstration"),
    ("#", "Saisir le mot de passe du compte"),
])
def test_le_titre_d_un_cas_n_est_pas_une_etape(marque, phrase):
    """Vu en recette : « Connexion avec les champs vides », dans le titre, était prise pour une étape qui donne des
    identifiants. Un titre nomme le cas : personne n'y tape rien."""
    assert coffre.alertes(f"{marque}{phrase}\nURL : https://exemple.test/\n\n## Étapes\n1. Cliquer sur « Connexion »\n") == []
    # La même phrase en étape reste signalée
    assert len(coffre.alertes(f"# CT-11 Autre titre\n\n## Étapes\n1. {phrase}\n")) == 1


def test_une_connexion_decrite_ailleurs_n_est_pas_signalee(recette):
    """« Se connecter avec le compte de recette », quand le cas cache déjà un mot de passe : rien à signaler."""
    cas = f"## Étapes\n1. Se connecter avec le compte de recette\n2. {ETAPE}\n"
    assert coffre.alertes(cas) == []


def test_un_resultat_attendu_n_est_pas_une_etape():
    """« La saisie du mot de passe est masquée » décrit ce qu'on doit voir : personne n'y tape un mot de passe."""
    cas = ("## Étapes\n1. Cliquer sur Connexion\n\n## Résultats attendus\n- La saisie du mot de passe est masquée\n"
           "- Le champ Mot de passe accepte la saisie\n")
    assert coffre.alertes(cas) == []
    gherkin = ("## Scénario Gherkin\nQuand je clique sur Connexion\nAlors la saisie du mot de passe est masquée\n"
               "Et je peux saisir un mot de passe\n")
    assert coffre.alertes(gherkin) == []
    # La même phrase dans les étapes, elle, est signalée
    assert len(coffre.alertes("## Étapes\n1. Saisir le mot de passe du compte\n")) == 1
