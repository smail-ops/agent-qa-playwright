"""Les cas proposés couvrent chaque critère d'acceptation, ou Alfred dit lesquels n'ont pas de cas.

Vu en recette : pour une user story à plusieurs critères, l'IA proposait trois cas, et rien ne disait que certains
critères n'étaient vérifiés par aucun. Maintenant :

- le programme numérote les critères et les donne à l'IA, qu'ils viennent d'une user story proposée ou d'un texte écrit
  par le testeur ;
- l'IA dit quels critères chaque cas vérifie, et le programme nomme ceux qui n'ont aucun cas ;
- un bouton demande les cas qui manquent, sans refaire les autres. Son coût est écrit dessus : une requête.
"""

import json

import pytest
from playwright.sync_api import expect
from test_alfred import alfred_propositions, request  # noqa: F401 (alfred_propositions : une fixture)
from test_propositions import DEMO, Fake

import alfred.server as alfred_server
from agent import propositions
from agent.propositions import CASES_PROMPT, case_from_dict, criteres_du_texte, propose_cases, sans_cas
from alfred import narration

SITE = "https://exemple.test/"

# --- Lire les critères d'une user story écrite par le testeur ------------------------------------------

EN_TANT_QUE = "En tant qu'agent du support, je veux créer un ticket, afin de suivre la demande d'un client."


@pytest.mark.parametrize("suite, criteres", [
    # Des puces, des numéros, ou une ligne par critère
    ("Critères d'acceptation :\n- Le ticket créé s'affiche\n- Un ticket sans titre est refusé",
     ["Le ticket créé s'affiche", "Un ticket sans titre est refusé"]),
    ("Critères d'acceptation\n1. Le ticket créé s'affiche\n2) Un ticket sans titre est refusé",
     ["Le ticket créé s'affiche", "Un ticket sans titre est refusé"]),
    ("Critère d’acceptation :\nLe ticket créé s'affiche\nUn ticket sans titre est refusé",
     ["Le ticket créé s'affiche", "Un ticket sans titre est refusé"]),
    # Sur la même ligne, séparés par des points-virgules
    ("Critères d'acceptation : le ticket créé s'affiche ; un ticket sans titre est refusé",
     ["le ticket créé s'affiche", "un ticket sans titre est refusé"]),
    # Des puces sans titre au-dessus : ce sont encore les critères
    ("* Le ticket créé s'affiche\n* Un ticket sans titre est refusé",
     ["Le ticket créé s'affiche", "Un ticket sans titre est refusé"]),
    # Une puce sur deux lignes reste un seul critère
    ("Critères d'acceptation :\n- Le ticket créé\n  s'affiche dans la liste\n- Un ticket sans titre est refusé",
     ["Le ticket créé s'affiche dans la liste", "Un ticket sans titre est refusé"]),
    # Du Gherkin : un critère par scénario
    ("Critères d'acceptation :\nScénario : Création réussie\nÉtant donné que je suis connecté\nQuand je crée un ticket\n"
     "Alors il s'affiche\n\nScénario: Titre vide\nQuand je crée un ticket sans titre\nAlors un message le refuse",
     ["Création réussie", "Titre vide"]),
    # Du Gherkin sans nom de scénario : « Quand » et « Alors » continuent la ligne d'avant
    ("Critères d'acceptation :\nÉtant donné que je suis connecté\nQuand je crée un ticket\nAlors il s'affiche\n"
     "Étant donné que je suis connecté\nQuand je laisse le titre vide\nAlors un message le refuse",
     ["Étant donné que je suis connecté Quand je crée un ticket Alors il s'affiche",
      "Étant donné que je suis connecté Quand je laisse le titre vide Alors un message le refuse"]),
    ("", []),  # la phrase seule : aucun critère écrit, rien à couvrir
])
def test_les_criteres_d_une_user_story_ecrite(suite, criteres):
    assert criteres_du_texte(f"{EN_TANT_QUE}\n{suite}") == criteres


def test_les_criteres_colles_sur_une_seule_ligne():
    """Une user story dictée ou collée sans retour à la ligne."""
    texte = f"{EN_TANT_QUE} Critères d'acceptation : le ticket créé s'affiche ; un ticket sans titre est refusé"
    assert criteres_du_texte(texte) == ["le ticket créé s'affiche", "un ticket sans titre est refusé"]


# --- Ce que l'IA reçoit, et ce qu'elle déclare -----------------------------------------------------------


def reponse(*cas):
    return {"cas": [{"titre": titre, "etapes": ["Ouvrir la page"], "resultats": ["Le ticket s'affiche"], **reste}
                    for titre, reste in cas]}


CRITERES = ["Le ticket créé s'affiche", "Un ticket sans titre est refusé", "Le client reçoit un e-mail"]


def test_l_ia_recoit_les_criteres_numerotes_et_dit_lesquels_ses_cas_verifient():
    modele = Fake(reponse(("Création", {"criteres": [1]}), ("Titre vide", {"criteres": ["2"]}), ("Très long titre", {})))
    cas = propose_cases(EN_TANT_QUE, SITE, modele, criteres=CRITERES)
    assert ("Critères d'acceptation, numérotés par le programme :\n1. Le ticket créé s'affiche\n"
            "2. Un ticket sans titre est refusé\n3. Le client reçoit un e-mail") in modele.calls[0]["user"]
    assert [c.criteria for c in cas] == [[1], [2], []]  # « "2" » est lu comme 2 ; un cas peut aller plus loin que les critères
    assert [c.to_dict()["criteres"] for c in cas] == [[1], [2], []]
    assert sans_cas(CRITERES, cas) == [3]


def test_un_numero_de_critere_invente_est_ignore():
    modele = Fake(reponse(("Création", {"criteres": [1, 7, 0, -1, True, None, "x", 1]})))
    (cas,) = propose_cases(EN_TANT_QUE, SITE, modele, criteres=CRITERES)
    assert cas.criteria == [1]
    # « vrai » n'est pas le critère 1, et une valeur seule est lue comme une liste
    for declare, attendu in (([True], []), (True, []), ("2", [2]), (3, [3]), ({"1": 2}, []), ("", [])):
        lu = case_from_dict({"titre": "x", "etapes": ["a"], "resultats": ["b"], "criteres": declare})
        assert lu.criteria == attendu, declare


def test_une_ia_qui_ne_declare_rien_n_est_pas_prise_pour_un_oubli():
    """Aucun cas ne dit ce qu'il vérifie : le programme ne sait pas, et ne prétend pas que tout manque."""
    cas = propose_cases(EN_TANT_QUE, SITE, Fake(reponse(("Création", {}), ("Titre vide", {}))), criteres=CRITERES)
    assert sans_cas(CRITERES, cas) is None
    assert sans_cas([], cas) == []  # pas de critère écrit : rien à couvrir, donc rien d'oublié


def test_demander_seulement_les_criteres_qui_manquent():
    modele = Fake(reponse(("E-mail", {"criteres": [3]})))
    (cas,) = propose_cases(EN_TANT_QUE, SITE, modele, criteres=CRITERES, seulement=[3])
    message = modele.calls[0]["user"]
    assert "Rédige seulement les cas qui vérifient : 3. Les autres critères ont déjà leurs cas." in message
    assert "3. Le client reçoit un e-mail" in message and cas.criteria == [3]
    assert sans_cas(CRITERES, [cas], seulement=[3]) == [] and sans_cas(CRITERES, [], seulement=[3]) == [3]


def test_sans_critere_le_message_ne_change_pas():
    modele = Fake(DEMO["cas"]["Connexion à la boutique"])
    propose_cases("En tant que client, je veux me connecter.", SITE, modele)
    assert "numérotés" not in modele.calls[0]["user"]


def test_la_consigne_demande_un_cas_par_critere():
    assert "chacun doit être vérifié par au moins un cas" in CASES_PROMPT and '"criteres": [1]' in CASES_PROMPT
    # Assez de place pour une user story à plusieurs critères : avant, la réponse était coupée à six cas
    assert len(propositions.parse_cases(json.dumps(reponse(*[(f"Cas {n}", {}) for n in range(20)])))) == propositions.MAX_CASES == 12


def test_le_site_ne_fait_pas_perdre_les_criteres():
    """Le blanc du mot de passe devient le secret du site : le cas garde ce qu'il vérifie."""
    cas = case_from_dict({"titre": "Connexion", "etapes": ["Saisir <mot de passe>"], "resultats": ["Oui"], "criteres": [2]})
    assert cas.pour_le_site(SITE).criteria == [2]


# --- Ce que dit Alfred -------------------------------------------------------------------------------------


def test_alfred_dit_ce_qui_n_a_pas_de_cas():
    base = f"Voici 3 cas de test pour {narration.q('Création')}."
    assert narration.cases_speech(3, "Création") == f"{base} Gardez ceux qui vous conviennent."
    assert narration.cases_speech(3, "Création", ["Titre vide"]) == (
        f"{base} Un critère d'acceptation n'a pas de cas : {narration.q('Titre vide')}.")
    assert narration.cases_speech(3, "Création", ["a", "b", "c"]) == f"{base} 3 critères d'acceptation n'ont pas de cas."


# --- Par le serveur -------------------------------------------------------------------------------------------


@pytest.fixture
def modele(alfred, monkeypatch):
    """Alfred avec un faux Gemini, dont le test choisit les réponses."""
    faux = Fake()
    faux.name = "gemini"
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setattr(alfred_server, "make_provider", lambda *args, **kwargs: faux)
    return faux


def test_api_une_user_story_ecrite_garde_ses_lignes(alfred, modele):
    modele.answers = [reponse(("Création", {"criteres": [1]}), ("Titre vide", {"criteres": [2]}))]
    texte = EN_TANT_QUE + "\n\nCritères d'acceptation :\n" + "\n".join(f"- {c}" for c in CRITERES)
    status, data = request(alfred, "POST", "/api/propositions/cas", {"url": SITE, "provider": "gemini", "texte": texte})
    assert status == 200, data
    assert data["criteres"] == CRITERES and data["sans_cas"] == [3]
    assert data["say"] == ("Voici 2 cas de test. Un critère d'acceptation n'a pas de cas : "
                           f"{narration.q('Le client reçoit un e-mail')}.")
    assert f"User story :\n{EN_TANT_QUE}\nCritères d'acceptation :\n- Le ticket créé s'affiche" in modele.calls[0]["user"]
    # Les cas qui manquent, sans refaire les autres
    modele.answers = [reponse(("E-mail", {"criteres": [3]}))]
    status, suite = request(alfred, "POST", "/api/propositions/cas",
                            {"url": SITE, "provider": "gemini", "texte": texte, "criteres": [3]})
    assert status == 200 and [c["titre"] for c in suite["cas"]] == ["E-mail"] and suite["sans_cas"] == []
    assert "Rédige seulement les cas qui vérifient : 3." in modele.calls[1]["user"]


@pytest.mark.parametrize("criteres", [[9], ["x"], "3", [True], [0]])
def test_api_un_critere_qui_n_existe_pas_est_refuse(alfred, modele, criteres):
    """Aucune requête ne part au modèle pour une demande qui n'a pas de sens."""
    texte = EN_TANT_QUE + "\nCritères d'acceptation :\n- a\n- b"
    status, data = request(alfred, "POST", "/api/propositions/cas",
                           {"url": SITE, "provider": "gemini", "texte": texte, "criteres": criteres})
    assert (status, data["error"]) == (400, "Ces critères d'acceptation n'existent pas dans la user story.")
    assert modele.calls == []


def test_api_une_user_story_proposee(alfred_propositions, demo_url):  # noqa: F811
    url = f"{demo_url}/index.html"
    status, data = request(alfred_propositions, "POST", "/api/propositions/cas",
                           {"url": url, "provider": "scripted", "story": DEMO["stories"]["stories"][0]})
    assert status == 200, data
    assert data["criteres"] == ["Connexion réussie", "Mot de passe incorrect"] and data["sans_cas"] == []
    assert [c["criteres"] for c in data["cas"]] == [[1], [2], []]


# --- Dans la page ----------------------------------------------------------------------------------------------


def ouvrir_la_story(pw_page, alfred, texte):  # noqa: F811
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-nouveau-site")
    pw_page.fill("#prop-url", SITE)
    pw_page.click("#onglet-story")
    pw_page.fill("#prop-story", texte)
    pw_page.click("#prop-lancer")


def test_la_page_montre_les_criteres_et_demande_ceux_qui_manquent(alfred, modele, pw_page):
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    modele.answers = [reponse(("Création", {"criteres": [1]}), ("Titre vide", {"criteres": [2]}), ("Très long titre", {})),
                      reponse(("E-mail au client", {"criteres": [3]}))]
    ouvrir_la_story(pw_page, alfred, EN_TANT_QUE + "\nCritères d'acceptation :\n" + "\n".join(f"- {c}" for c in CRITERES))
    cartes = pw_page.locator(".proposition")
    expect(cartes).to_have_count(3)
    expect(cartes.nth(0).locator(".prop-critere")).to_have_text("Vérifie : « Le ticket créé s'affiche »")
    expect(cartes.nth(2).locator(".prop-critere")).to_have_text("Va plus loin que les critères d'acceptation.")
    couverture = pw_page.locator(".prop-couverture")
    expect(couverture.locator("p").first).to_have_text(
        "1 critère d'acceptation sur 3 n'a aucun cas : « Le client reçoit un e-mail ».")
    expect(couverture).to_have_attribute("data-ton", "alerte")
    cartes.nth(1).locator("input[type=checkbox]").uncheck()  # ce choix ne doit pas se perdre
    couverture.locator("button", has_text="Proposer le cas manquant (une requête)").click()
    expect(cartes).to_have_count(4)  # le nouveau cas s'ajoute aux autres
    expect(cartes.nth(3)).to_contain_text("E-mail au client")
    expect(cartes.nth(1).locator("input[type=checkbox]")).not_to_be_checked()
    expect(cartes.nth(3).locator("input[type=checkbox]")).to_be_checked()
    expect(couverture.locator("p").first).to_have_text(
        "Chacun des 3 critères d'acceptation a au moins un cas, d'après l'IA : à relire.")
    expect(couverture.locator("button")).to_have_count(0)
    # Ce qui est enregistré : les trois cas cochés, pas celui qui est décoché
    pw_page.click("text=Enregistrer la sélection dans cas_de_test")
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    noms = sorted(path.stem.split("_", 1)[1] for path in alfred.cases_dir.glob("CT-0[6-9]*"))
    assert noms == ["creation", "e_mail_au_client", "tres_long_titre"] and errors == []


def test_la_page_ne_pretend_rien_quand_l_ia_ne_dit_rien(alfred, modele, pw_page):
    modele.answers = [reponse(("Création", {}), ("Titre vide", {}))]
    ouvrir_la_story(pw_page, alfred, EN_TANT_QUE + "\nCritères d'acceptation :\n- a\n- b")
    expect(pw_page.locator(".proposition")).to_have_count(2)
    expect(pw_page.locator(".prop-couverture p").first).to_have_text(
        "L'IA n'a pas dit quels critères d'acceptation ses cas vérifient : comparez-les avec la user story.")
    expect(pw_page.locator(".prop-critere")).to_have_count(0)


def test_sans_critere_ecrit_la_page_ne_parle_pas_de_couverture(alfred, modele, pw_page):
    modele.answers = [reponse(("Création", {"criteres": [1]}))]
    ouvrir_la_story(pw_page, alfred, EN_TANT_QUE)
    expect(pw_page.locator(".proposition")).to_have_count(1)
    expect(pw_page.locator(".prop-couverture")).to_have_count(0)
    expect(pw_page.locator(".prop-critere")).to_have_count(0)


# --- En ligne de commande ---------------------------------------------------------------------------------------


def test_la_commande_dit_ce_qui_n_a_pas_de_cas(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(propositions, "make_provider", lambda *args, **kwargs: Fake(reponse(("Création", {"criteres": [1]}))))
    monkeypatch.chdir(tmp_path)
    texte = EN_TANT_QUE + "\nCritères d'acceptation :\n- Le ticket créé s'affiche\n- Un ticket sans titre est refusé"
    assert propositions.main([SITE, "--user-story", texte, "--dossier", str(tmp_path / "propositions")]) == 0
    sortie = capsys.readouterr().out
    assert "Critère d'acceptation sans cas : 2. Un ticket sans titre est refusé" in sortie
