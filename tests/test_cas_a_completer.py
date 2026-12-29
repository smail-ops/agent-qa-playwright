"""Un cas « à trous » ne se lance plus, et Alfred ne tape plus un texte de remplissage à la place d'un mot de passe.

Un cas proposé par l'IA pouvait contenir des blancs entre chevrons : « <mot de passe> », « <bouton de création> ».
Lancé tel quel, l'agent tapait « <mot de passe> » ou le repère « [mot de passe] » dans le champ, le site refusait
la connexion, et le verdict accusait l'application.

- un blanc se reconnaît : des chevrons hors des guillemets, autour de mots (pas une balise HTML, pas « < 10 ») ;
- un cas qui en contient n'est pas lancé : ni navigateur, ni appel à l'IA, et Alfred dit lesquels compléter ;
- dans une proposition, le blanc du mot de passe devient un secret du site ({secret:MOT_DE_PASSE_SITE}), que la
  page demande ensuite au testeur ; les autres blancs sont signalés avant l'enregistrement ;
- un repère que rien ne remplace n'est jamais tapé dans la page.
"""

import json

import pytest
from test_alfred import request
from test_propositions import Fake

from agent import blancs, coffre, solutions
from agent.analyse import SiteAnalysis
from agent.coffre import Coffre
from agent.propositions import CASES_PROMPT, STORIES_PROMPT, propose_cases, propose_stories
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case
from alfred.server import list_cases

# --- Reconnaître un blanc ---------------------------------------------------------------------------


@pytest.mark.parametrize("texte, attendu", [
    ("1. Saisir <mot de passe> dans le champ Password\n2. Cliquer sur <bouton de création de ticket>\n"
     "3. Saisir <mot de passe> une seconde fois", ["<mot de passe>", "<bouton de création de ticket>"]),
    ("Le compte existe. Le mot de passe est <mot de passe>. Client : <nom du client de test>.",
     ["<mot de passe>", "<nom du client de test>"]),
    ("1. Saisir <identifiant> dans le champ Login", ["<identifiant>"]),
    # Entre guillemets, c'est une donnée de test : le testeur veut taper ces chevrons
    ("1. Saisir « <script>alert(1)</script> » dans le champ Nom", []),
    ('1. Saisir "a <b> c" dans le champ Commentaire', []),
    # Une comparaison, une balise HTML : pas des blancs
    ("- Le prix est < 10 et > 5", []),
    ("- Le titre <h1> et le bloc <div> sont affichés", []),
    ('1. Vérifier la balise <input type="text">', []),
    ("1. Saisir {secret:RECETTE} dans le champ Mot de passe, puis « Ticket {unique} » dans Titre", []),
])
def test_les_blancs_d_un_cas(texte, attendu):
    assert blancs.trouver(texte) == attendu


def test_la_phrase_nomme_les_blancs():
    assert blancs.phrase(["<mot de passe>"]) == (
        "Cas à compléter : il contient un blanc, <mot de passe>. Remplacez-le par sa vraie valeur dans le cas, puis relancez. "
        "Pour un mot de passe, écrivez {secret:NOM} : Alfred vous demandera sa valeur.")
    assert blancs.phrase(["<a b>", "<c d>", "<e f>"]) == (
        "Cas à compléter : il contient 3 blancs, <a b>, <c d> et <e f>. Remplacez chacun par sa vraie valeur dans le cas, puis "
        "relancez. Pour un mot de passe, écrivez {secret:NOM} : Alfred vous demandera sa valeur.")
    beaucoup = blancs.phrase([f"<blanc {n}>" for n in range(1, 9)])
    assert "8 blancs, <blanc 1>, <blanc 2>, <blanc 3>, <blanc 4>, <blanc 5> et 3 autres." in beaucoup and "<blanc 6>" not in beaucoup
    assert blancs.phrase([]) == ""


# --- Une mission : rien ne part ---------------------------------------------------------------------

A_TROUS = """# CT-72 Connexion proposée par l'IA
URL : {url}/index.html

## Préconditions
Compte de test : identifiant « standard_user », mot de passe <mot de passe>.

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Saisir <mot de passe> dans le champ Mot de passe
3. Cliquer sur <bouton de connexion>

## Résultats attendus
- L'URL contient « inventory »
"""
PARCOURS = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
    {"action": "fill", "target": "#password", "args": {"text": "<mot de passe>"}},
    {"action": "click", "target": "[data-test=\"login-button\"]"},
    {"action": "check_url", "args": {"contains": "inventory"}},
    {"action": "finish", "args": {"status": "FAIL", "summary": "Connexion refusée"}},
]
BLANCS = ["<mot de passe>", "<bouton de connexion>"]


def test_un_cas_a_trous_se_bloque_avant_le_modele(pw_page, demo_url, tmp_path):
    run = Agent(ScriptedProvider(PARCOURS)).run(pw_page, parse_test_case(A_TROUS.format(url=demo_url)), tmp_path / "rapport")
    assert run.status == "BLOQUE" and run.interruption == "blancs"
    assert run.summary == blancs.phrase(BLANCS)
    assert [step.action.name for step in run.steps] == ["goto"] and run.model_calls == 0  # le modèle n'a rien joué
    assert pw_page.input_value("#password") == ""  # et rien n'a été tapé
    (solution,) = solutions.proposer(run)
    assert solution.code == "blancs" and solution.relance is None  # au testeur de compléter : rien à appliquer
    assert solution.constat == "Le cas contient 2 blancs entre chevrons : <mot de passe> et <bouton de connexion>."
    assert solution.proposition == ("Ouvrir le cas, remplacer chaque blanc par sa vraie valeur (un libellé, une donnée de test), "
                                    "puis le relancer. Pour un mot de passe, écrire {secret:NOM}.")


def test_alfred_refuse_de_lancer_un_cas_a_trous(alfred, demo_url):
    """Depuis la page : rien ne part, et la liste des cas porte déjà les blancs pour prévenir avant le lancement."""
    (alfred.cases_dir / "CT-72_a_trous.md").write_text(A_TROUS.format(url=demo_url), encoding="utf-8")
    cas = {c["code"]: c for c in request(alfred, "GET", "/api/cases")[1]["cases"]}
    assert cas["CT-72"]["blancs"] == BLANCS and cas["CT-00"]["blancs"] == []
    status, data = request(alfred, "POST", "/api/missions", {"case": "CT-72_a_trous.md", "provider": "scripted"})
    assert status == 400 and data == {"error": blancs.phrase(BLANCS)}
    assert request(alfred, "GET", "/api/status")[1]["mission"] is None


def test_la_liste_des_cas_porte_les_blancs(tmp_path):
    (tmp_path / "CT-01_trous.md").write_text(A_TROUS.format(url="https://exemple.test"), encoding="utf-8")
    (cas,) = list_cases(tmp_path)
    assert cas["blancs"] == BLANCS
    # Un seul message pour ce cas, le bon : l'alerte « mot de passe en clair » ne s'ajoute pas pour un blanc
    assert cas["alertes"] == [] and coffre.alertes("1. Saisir [mot de passe] dans le champ Mot de passe") == []
    # Le blanc tient la place du mot de passe : l'identifiant d'à côté n'est plus pris pour lui
    assert Coffre.from_case(cas["text"]).secrets == {}


# --- Les propositions : le mot de passe devient un secret du site -----------------------------------------


@pytest.mark.parametrize("blanc", ["<mot de passe>", "<Mot de passe>", "<password>", "<mot de passe du compte de test>",
                                   "<mot de passe du compte>", "<le mot de passe>", "<mot de passe valide>"])
def test_le_blanc_du_mot_de_passe_devient_un_secret_du_site(blanc):
    texte = f"Saisir {blanc} dans le champ Password"
    assert blancs.poser_le_secret(texte, "https://www.exemple.test/login") == (
        "Saisir {secret:MOT_DE_PASSE_EXEMPLE_TEST} dans le champ Password")


@pytest.mark.parametrize("texte", [
    "Saisir <mot de passe incorrect> dans le champ Password",  # un mauvais mot de passe : surtout pas le vrai
    "Saisir <mauvais mot de passe> dans le champ Password",
    "Saisir un mot de passe différent de <ancien mot de passe>",
    "Cliquer sur <bouton de connexion>",
    "Saisir « <mot de passe> » dans le champ Commentaire",  # entre guillemets : une donnée de test
])
def test_les_autres_blancs_restent_a_completer(texte):
    assert blancs.poser_le_secret(texte, "https://www.exemple.test/") == texte


def test_le_nom_du_secret_reste_valide_pour_un_long_nom_de_site():
    nom = blancs.secret_du_site("https://un-tres-long-nom-de-site.recette.interne.exemple.test/")
    assert nom.startswith("MOT_DE_PASSE_UN_TRES_LONG_NOM") and len(nom) <= 40 and not nom.endswith("_")
    # Alfred sait le ranger et le relire : le nom passe le contrôle des secrets déclarés
    assert coffre._NOM_DE_SECRET.fullmatch(nom) and coffre.variable(nom) == "ALFRED_SECRET_" + nom


PROPOSES = {"cas": [{
    "titre": "Connexion avec le compte de test",
    "preconditions": "Compte de test : identifiant « standard_user », mot de passe <mot de passe>.",
    "etapes": ["Saisir « standard_user » dans le champ Identifiant", "Saisir <mot de passe> dans le champ Mot de passe",
               "Cliquer sur <bouton de connexion>"],
    "resultats": ["La page « Produits » s'affiche"],
}, {
    "titre": "Connexion sans identifiant",
    "etapes": ["Cliquer sur le bouton Connexion"],
    "resultats": ["Le message « Identifiant requis » s'affiche"],
}]}


def test_un_cas_propose_demande_le_mot_de_passe_au_lieu_d_un_blanc(monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_MOT_DE_PASSE_LOCALHOST", raising=False)
    connexion, sans_identifiant = propose_cases("En tant que client, je veux me connecter.",
                                                "http://localhost:8000/index.html", Fake(PROPOSES))
    assert connexion.steps[1] == "Saisir {secret:MOT_DE_PASSE_LOCALHOST} dans le champ Mot de passe"
    assert connexion.preconditions == "Compte de test : identifiant « standard_user », mot de passe {secret:MOT_DE_PASSE_LOCALHOST}."
    # Ce que le programme ne sait pas remplir reste signalé, avant l'enregistrement
    assert connexion.blancs == ["<bouton de connexion>"] and connexion.to_dict()["blancs"] == ["<bouton de connexion>"]
    assert sans_identifiant.blancs == [] and sans_identifiant.to_dict()["blancs"] == []
    # Une fois enregistré, le cas attend son secret : la page le demandera au testeur
    enregistre = Coffre.from_case(connexion.markdown("CT-21", "http://localhost:8000/index.html"))
    assert enregistre.manquants == ["MOT_DE_PASSE_LOCALHOST"] and enregistre.secrets == {}


def test_une_user_story_proposee_demande_le_mot_de_passe_au_lieu_d_un_blanc():
    modele = Fake({"stories": [{
        "titre": "Se connecter", "en_tant_que": "agent", "je_veux": "me connecter", "afin_de": "traiter les demandes",
        "priorite": "haute",
        "criteres": [{"scenario": "Connexion réussie", "etapes": [
            "Étant donné que je suis sur la page de connexion", "Quand je saisis « agent@exemple.fr » dans le champ « Username »",
            "Et je saisis <mot de passe> dans le champ « Password »", "Alors la page « Tableau de bord » s'affiche"]}],
    }]})
    (story,) = propose_stories(SiteAnalysis("https://support.exemple.test/#login", username="agent@exemple.fr"), modele)
    etapes = story.criteria[0].steps
    assert etapes[2] == "Et je saisis {secret:MOT_DE_PASSE_SUPPORT_EXEMPLE_TEST} dans le champ « Password »"
    assert "{secret:MOT_DE_PASSE_SUPPORT_EXEMPLE_TEST}" in story.to_feature("US-01", "https://support.exemple.test/#login")
    assert "<mot de passe>" not in json.dumps(story.to_dict(), ensure_ascii=False)


def test_les_consignes_ne_demandent_plus_d_autres_blancs():
    for consigne in (STORIES_PROMPT, CASES_PROMPT):
        assert "N'écris rien d'autre entre chevrons" in consigne


# --- Un repère que rien ne remplace n'est jamais tapé -------------------------------------------------------

SANS_MOT_DE_PASSE = """# CT-73 Connexion sans mot de passe donné
URL : {url}/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Remplir le second champ du formulaire
3. Cliquer sur « Connexion »

## Résultats attendus
- L'URL contient « inventory »
"""


@pytest.mark.parametrize("tape", ["[mot de passe]", "{secret:INCONNU}", "<mot de passe>"])
def test_un_repere_sans_valeur_n_est_pas_tape(tape, pw_page, demo_url, tmp_path, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_INCONNU", raising=False)
    parcours = [dict(action, args={"text": tape}) if action.get("target") == "#password" else action for action in PARCOURS]
    run = Agent(ScriptedProvider(parcours)).run(pw_page, parse_test_case(SANS_MOT_DE_PASSE.format(url=demo_url)),
                                                 tmp_path / "rapport")
    assert pw_page.input_value("#password") == ""  # le texte de remplissage n'a pas été tapé
    refus = run.steps[2].result
    assert not refus.ok and refus.detail == (
        f"Saisie refusée : « {tape} » est un repère, et ce cas ne donne aucune valeur à mettre à sa place.")
    assert run.status == "BLOQUE" and run.interruption == "repere" and run.model_calls == 2  # l'agent s'arrête là
    assert run.summary == (f"Le cas ne donne pas la valeur à saisir : l'agent a voulu taper le repère « {tape} », que rien ne "
                           "remplace. Écrivez la valeur dans l'étape, sous la forme {secret:NOM} pour un mot de passe, puis relancez.")
    assert [solution.code for solution in solutions.proposer(run)][:1] == ["repere"]


def test_un_repere_mal_recopie_est_refuse_sans_arreter_le_test(pw_page, demo_url, tmp_path):
    """Le cas a deux mots de passe : le modèle qui se trompe de repère peut se reprendre avec le bon."""
    cas = SANS_MOT_DE_PASSE.format(url=demo_url).replace(
        "2. Remplir le second champ du formulaire",
        "2. Saisir « secret_sauce » dans le champ Mot de passe\n2b. Saisir « autre » dans le champ Ancien mot de passe")
    parcours = [PARCOURS[0], {"action": "fill", "target": "#password", "args": {"text": "[mot de passe]"}},
                {"action": "fill", "target": "#password", "args": {"text": "[mot de passe 1]"}}, PARCOURS[2], PARCOURS[3],
                {"action": "finish", "args": {"status": "PASS", "summary": "Connecté"}}]
    run = Agent(ScriptedProvider(parcours)).run(pw_page, parse_test_case(cas), tmp_path / "rapport")
    refus = run.steps[2].result
    assert not refus.ok and refus.detail == ("Saisie refusée : « [mot de passe] » n'est pas un repère de ce cas. "
                                             "Ses repères : [mot de passe 1], [mot de passe 2].")
    assert run.status == "PASS", run.summary  # le bon repère a été tapé ensuite : la connexion a réussi
