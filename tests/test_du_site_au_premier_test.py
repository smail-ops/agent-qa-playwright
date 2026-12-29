"""Du site analysé au premier test, sans se perdre en route.

Vu en recette : après l'analyse d'un nouveau site, il fallait choisir une user story, demander ses cas, les enregistrer,
retrouver le bon dans la liste, puis retaper le mot de passe déjà donné pour l'analyse. Maintenant :

- « Préparer le premier test » fait ce chemin en un clic, et dit avant ce qu'il coûte ;
- rien ne se lance sans le testeur : le cas s'ouvre, il le relit, puis il appuie sur « Lancer » ;
- « Garder ce mot de passe » évite de le retaper. La case est décochée au départ : sans elle, le mot de passe donné
  pour l'analyse n'est gardé nulle part, comme avant.
"""

import json
import os

import pytest
from dotenv import dotenv_values
from playwright.sync_api import expect
from test_alfred import alfred_propositions, request  # noqa: F401 (alfred_propositions : une fixture)
from test_propositions import DEMO, Fake

import alfred.server as alfred_server
from agent import blancs

SECRET = "ALFRED_SECRET_MOT_DE_PASSE_127_0_0_1"


@pytest.fixture
def boutique(alfred_propositions, monkeypatch):  # noqa: F811
    """Alfred, le site de démo, et un moteur prêt. La variable du mot de passe du site disparaît après le test."""
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setenv(SECRET, "effacée tout de suite")  # pour que pytest la retire à la fin, même écrite par Alfred
    monkeypatch.delenv(SECRET)
    return alfred_propositions


def test_le_secret_du_site_de_demo_a_bien_ce_nom(demo_url):
    """Garde-fou de ce fichier : la variable surveillée est celle qu'Alfred écrit pour ce site."""
    assert "ALFRED_SECRET_" + blancs.secret_du_site(f"{demo_url}/index.html") == SECRET


def corps(demo_url, **plus):
    return {"url": f"{demo_url}/index.html", "provider": "scripted", "identifiant": "standard_user",
            "mot_de_passe": "secret_sauce", **plus}


# --- Garder le mot de passe donné pour l'analyse --------------------------------------------------------


def test_sans_la_case_le_mot_de_passe_n_est_garde_nulle_part(boutique, demo_url):
    status, data = request(boutique, "POST", "/api/propositions/stories", corps(demo_url))
    assert status == 200 and data["analyse"]["logged_in"] and data["acces"] == ""
    assert not boutique.env_path.exists() and SECRET not in os.environ


def test_garder_le_mot_de_passe_apres_une_connexion_reussie(boutique, demo_url):
    status, data = request(boutique, "POST", "/api/propositions/stories", corps(demo_url, garder=True))
    assert status == 200, data
    assert data["acces"] == f"Mot de passe gardé pour les tests de ce site, dans le fichier .env de cet ordinateur ({SECRET})."
    assert os.environ[SECRET] == "secret_sauce" and dotenv_values(boutique.env_path)[SECRET] == "secret_sauce"
    # La réponse dit qu'il est gardé, jamais ce qu'il vaut (les user stories de démo le citent : ce site l'affiche en clair)
    assert "secret_sauce" not in data["acces"] and "secret_sauce" not in json.dumps(data["analyse"])


def test_un_mot_de_passe_refuse_par_le_site_n_est_pas_garde(boutique, demo_url):
    """Gardé, il ferait échouer tous les tests du site sans qu'on sache pourquoi."""
    status, data = request(boutique, "POST", "/api/propositions/stories",
                           corps(demo_url, mot_de_passe="Zx9-faux", garder=True))
    assert status == 200 and data["analyse"]["logged_in"] is False
    assert data["acces"] == "La connexion avec ce compte n'a pas abouti pendant l'analyse : le mot de passe n'a pas été gardé."
    assert not boutique.env_path.exists() and SECRET not in os.environ


@pytest.mark.parametrize("garder", ["oui", 1, None, False])
def test_seul_un_vrai_oui_garde_le_mot_de_passe(boutique, demo_url, garder):
    status, data = request(boutique, "POST", "/api/propositions/stories", corps(demo_url, garder=garder))
    assert status == 200 and data["acces"] == "" and SECRET not in os.environ


def test_un_mot_de_passe_que_le_fichier_ne_sait_pas_garder(boutique, demo_url, monkeypatch):
    """« ${ » serait transformé à la lecture du .env : l'analyse aboutit quand même, et dit pourquoi il n'est pas gardé."""
    analyse = alfred_server.analyse_site

    def analyse_connectee(url, *args, **kwargs):
        releve = analyse(url, "standard_user", "secret_sauce", **kwargs)
        assert releve.logged_in
        return releve

    monkeypatch.setattr(alfred_server, "analyse_site", analyse_connectee)
    status, data = request(boutique, "POST", "/api/propositions/stories",
                           corps(demo_url, mot_de_passe="avec ${HOME}", garder=True))
    assert status == 200 and data["stories"]
    assert data["acces"].startswith("Le mot de passe n'a pas été gardé : ") and "${" in data["acces"]
    assert "HOME" not in data["acces"] and SECRET not in os.environ


# --- En un clic, dans la page ----------------------------------------------------------------------------------


def analyser(pw_page, alfred, demo_url, moteur="scripted", garder=False):
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-nouveau-site")
    pw_page.fill("#prop-url", f"{demo_url}/index.html")
    pw_page.check(f'input[name="prop-moteur"][value="{moteur}"]')
    pw_page.fill("#prop-identifiant", "standard_user")
    pw_page.fill("#prop-mot-de-passe", "secret_sauce")
    expect(pw_page.locator("#prop-garder")).not_to_be_checked()  # un choix à faire, jamais un réglage qui reste
    if garder:
        pw_page.check("#prop-garder")
    pw_page.click("#prop-lancer")
    expect(pw_page.locator(".prop-direct")).to_be_visible(timeout=30_000)


@pytest.fixture
def envois(pw_page):
    """Ce que la page demande au serveur : de quoi compter les requêtes et vérifier qu'aucune mission ne part."""
    demandes = []
    pw_page.on("request", lambda requete: demandes.append(requete.url.split("/api/")[1])
               if requete.method == "POST" and "/api/" in requete.url else None)
    return demandes


def test_preparer_le_premier_test_en_un_clic(boutique, pw_page, demo_url, envois):
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    analyser(pw_page, boutique, demo_url)
    direct = pw_page.locator(".prop-direct")
    # Ce que cela coûte est écrit avant le clic
    expect(direct.locator("p")).to_have_text(
        "Le plus court : Alfred rédige les cas de « Connexion à la boutique » (une requête), les enregistre et ouvre le "
        "premier. Rien ne se lance sans vous. Le jouer coûtera ensuite environ une requête par action, 20 au plus.")
    envois.clear()
    direct.locator("button", has_text="Préparer le premier test").click()
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    choisi = pw_page.locator('.carte-cas[aria-pressed="true"]')
    expect(choisi).to_contain_text("CT-06")
    expect(choisi).to_contain_text("Connexion avec un utilisateur valide")
    expect(pw_page.locator("#voix")).to_have_text(
        "Le premier test est prêt : CT-06 Connexion avec un utilisateur valide. Relisez ses étapes, puis lancez-le. "
        "Il coûtera environ une requête par action, 20 au plus.")
    expect(pw_page.locator("#bouton-lancer")).to_be_focused()
    # Les trois cas de la user story sont enregistrés, et aucune mission n'est partie
    assert sorted(path.name.split("_")[0] for path in boutique.cases_dir.glob("CT-0[6-9]*")) == ["CT-06", "CT-07", "CT-08"]
    assert envois == ["propositions/cas", "propositions/enregistrer"] and errors == []


@pytest.fixture
def gemini(boutique, monkeypatch):
    """Un faux Gemini : l'IA ne connaît pas le mot de passe, elle laisse le blanc."""
    faux = Fake()
    faux.name = "gemini"
    monkeypatch.setattr(alfred_server, "make_provider", lambda *args, **kwargs: faux)
    monkeypatch.setattr(alfred_server.oracle, "regarder_les_pages", lambda analyse, fournisseur: None)
    return faux


CONNEXION = {"cas": [{"titre": "Connexion avec le compte de test", "criteres": [1],
                      "etapes": ["Saisir « standard_user » dans le champ Identifiant",
                                 "Saisir <mot de passe> dans le champ Mot de passe", "Cliquer sur le bouton Connexion"],
                      "resultats": ["La page « Produits » s'affiche"]}]}


def stories(demo_url):
    return json.dumps(DEMO["stories"], ensure_ascii=False).replace("http://localhost:8000", demo_url)


def test_le_mot_de_passe_garde_pendant_l_analyse_sert_au_premier_test(boutique, gemini, pw_page, demo_url):
    gemini.answers = [stories(demo_url), CONNEXION]
    analyser(pw_page, boutique, demo_url, "gemini", garder=True)
    expect(pw_page.locator(".prop-acces")).to_have_text(
        f"Mot de passe gardé pour les tests de ce site, dans le fichier .env de cet ordinateur ({SECRET}).")
    expect(pw_page.locator("#prop-garder")).not_to_be_checked()  # la prochaine analyse repart de zéro
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    # Rien à retaper : l'accès a déjà sa valeur, le test est prêt à partir
    expect(pw_page.locator("#detail form.secret")).to_have_count(0)
    expect(pw_page.locator("#detail .secret-garde .secret-etat")).to_have_text(f"Mot de passe ({SECRET}) : valeur enregistrée.")
    expect(pw_page.locator("#bouton-lancer")).to_be_focused()
    cas = next(boutique.cases_dir.glob("CT-06*")).read_text(encoding="utf-8")
    assert "{secret:MOT_DE_PASSE_127_0_0_1}" in cas and "secret_sauce" not in cas  # le cas n'a que le repère


def test_sans_la_case_le_premier_test_demande_son_mot_de_passe(boutique, gemini, pw_page, demo_url):
    gemini.answers = [stories(demo_url), CONNEXION]
    analyser(pw_page, boutique, demo_url, "gemini")
    expect(pw_page.locator(".prop-acces")).to_have_count(0)
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#voix")).to_have_text(
        "Le premier test est prêt : CT-06 Connexion avec le compte de test. Donnez-lui l'accès demandé sous le cas, puis "
        "lancez-le. Il coûtera environ une requête par action, 20 au plus.")
    expect(pw_page.locator("#detail form.secret input")).to_be_focused()  # le curseur est déjà au bon endroit


def test_un_blanc_que_l_ia_a_laisse_est_dit_avant_de_lancer(boutique, gemini, pw_page, demo_url):
    trou = json.loads(json.dumps(CONNEXION))
    trou["cas"][0]["etapes"][2] = "Cliquer sur <bouton de connexion>"
    gemini.answers = [stories(demo_url), trou]
    analyser(pw_page, boutique, demo_url, "gemini", garder=True)
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#voix")).to_have_text(
        "Le premier test est enregistré : CT-06 Connexion avec le compte de test. Il a un blanc à compléter avant de le "
        "lancer, écrit sous le cas.")


def test_un_critere_sans_cas_n_est_pas_passe_sous_silence(boutique, gemini, pw_page, demo_url):
    """La fenêtre se ferme : ce qu'elle aurait montré est dit ici (la user story de démo a deux critères)."""
    gemini.answers = [stories(demo_url), CONNEXION]
    analyser(pw_page, boutique, demo_url, "gemini", garder=True)
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#indice")).to_have_text("1 critère d'acceptation sur 2 n'a aucun cas : « Mot de passe incorrect ».")
    expect(pw_page.locator("#indice")).to_have_attribute("data-ton", "alerte")


def test_une_reponse_inutilisable_n_enregistre_rien(boutique, gemini, pw_page, demo_url, envois):
    gemini.answers = [stories(demo_url), "Désolé, je ne peux pas."]
    analyser(pw_page, boutique, demo_url, "gemini")
    envois.clear()
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#prop-message")).to_contain_text("La réponse du modèle est inutilisable")
    expect(pw_page.locator("#fenetre-propositions")).to_be_visible()
    expect(pw_page.locator(".proposition")).to_have_count(4)  # les user stories sont toujours là
    assert envois == ["propositions/cas"] and not list(boutique.cases_dir.glob("CT-0[6-9]*"))


def test_des_cas_payes_ne_sont_pas_perdus_si_l_enregistrement_echoue(boutique, pw_page, demo_url):
    analyser(pw_page, boutique, demo_url)
    pw_page.route("**/api/propositions/enregistrer", lambda route: route.fulfill(
        status=400, content_type="application/json", body='{"error": "Disque plein."}'))
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#prop-message")).to_have_text("Disque plein.")
    expect(pw_page.locator(".proposition")).to_have_count(3)  # les trois cas rédigés, à enregistrer à la main


def test_le_moteur_choisi_dans_la_fenetre_jouera_le_test(boutique, gemini, pw_page, demo_url, monkeypatch):
    """Le testeur a choisi Claude pour ce site : le lancer avec Gemini le surprendrait."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    gemini.answers = [stories(demo_url), CONNEXION]
    analyser(pw_page, boutique, demo_url, "claude", garder=True)
    pw_page.click("text=Préparer le premier test")
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    expect(pw_page.locator('input[name="moteur"][value="claude"]')).to_be_checked()


def test_le_cout_des_autres_boutons_est_ecrit_aussi(boutique, pw_page, demo_url):
    analyser(pw_page, boutique, demo_url)
    expect(pw_page.locator(".proposition").first.locator("button")).to_have_text("Proposer des cas de test (une requête)")
