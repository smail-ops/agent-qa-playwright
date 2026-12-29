"""La page d'Alfred : tester un nouveau site sans chercher, choisir le modèle là où on s'en sert, donner ses accès sans se tromper.

- « Tester un nouveau site » est en haut de la colonne des cas : avant, l'entrée était sous la liste, tout en bas ;
- le modèle se choisit dans la fenêtre des propositions, pas seulement sur l'écran principal ;
- une sélection n'est enregistrée qu'une fois, même cliquée deux fois, et deux enregistrements simultanés ne
  reçoivent jamais le même numéro ;
- chaque accès à donner sous un cas a son libellé, l'identifiant se tape en clair, et un accès déjà enregistré
  se change depuis la page (avant : deux champs masqués sans nom, et aucun moyen de corriger une faute de frappe).
"""

import json
import os
import threading
import time

import pytest
from playwright.sync_api import expect
from test_alfred import alfred_propositions, request  # noqa: F401 (alfred_propositions : une fixture)

from agent import coffre, propositions

CAS = {"titre": "Connexion avec un utilisateur valide", "etapes": ["Saisir « standard_user » dans le champ Identifiant"],
       "resultats": ["La page « Produits » s'affiche"]}
AUTRE = {"titre": "Panier vide", "etapes": ["Ouvrir le panier"], "resultats": ["Le message « Votre panier est vide » s'affiche"]}

# --- Une sélection n'est enregistrée qu'une fois -----------------------------------------------------


def test_un_double_envoi_n_enregistre_qu_une_fois(alfred, demo_url):
    corps = {"url": f"{demo_url}/index.html", "cas": [CAS]}
    status, premier = request(alfred, "POST", "/api/propositions/enregistrer", corps)
    assert status == 201 and premier["files"] == ["CT-06_connexion_avec_un_utilisateur_valide.md"]
    status, second = request(alfred, "POST", "/api/propositions/enregistrer", corps)  # le double clic : la même demande
    assert status == 200 and second["files"] == premier["files"] and second["first"] == premier["first"]
    assert [path.name for path in alfred.cases_dir.glob("CT-0[6-9]*")] == ["CT-06_connexion_avec_un_utilisateur_valide.md"]
    # Une autre sélection, elle, s'enregistre comme d'habitude
    status, autre = request(alfred, "POST", "/api/propositions/enregistrer", {"url": f"{demo_url}/index.html", "cas": [AUTRE]})
    assert status == 201 and autre["files"] == ["CT-07_panier_vide.md"]


def test_les_numeros_des_demos_sont_sautes(tmp_path):
    """CT-90 à CT-99 sont réservés aux démos sans IA : après CT-89 vient CT-100, même si un numéro de démo est libre.
    Avant, un cas proposé prenait CT-99, et une future démo aurait eu le même numéro."""
    (tmp_path / "CT-88_un_cas.md").write_text("# CT-88 Un cas\n", encoding="utf-8")
    (tmp_path / "CT-90_une_demo.md").write_text("# CT-90 Une démo\n", encoding="utf-8")
    assert propositions.next_codes(tmp_path, "CT", 3) == ["CT-89", "CT-100", "CT-101"]
    # Un dossier qui a déjà dépassé 100 continue après son dernier numéro
    for numero in (89, 99, 100, 101):
        (tmp_path / f"CT-{numero}_un_cas.md").write_text(f"# CT-{numero} Un cas\n", encoding="utf-8")
    assert propositions.next_codes(tmp_path, "CT", 2) == ["CT-102", "CT-103"]


def test_une_selection_effacee_peut_etre_enregistree_de_nouveau(alfred, demo_url):
    """La même demande n'est ignorée que si ses fichiers sont toujours là : le testeur a pu les supprimer entre-temps."""
    corps = {"url": f"{demo_url}/index.html", "cas": [CAS]}
    status, premier = request(alfred, "POST", "/api/propositions/enregistrer", corps)
    assert status == 201
    (alfred.cases_dir / premier["files"][0]).unlink()
    status, second = request(alfred, "POST", "/api/propositions/enregistrer", corps)
    assert status == 201 and second["files"] == premier["files"]
    assert (alfred.cases_dir / second["files"][0]).is_file()


def test_deux_enregistrements_en_meme_temps_n_ont_jamais_le_meme_numero(alfred, demo_url, monkeypatch):
    """Sans verrou, les deux demandes lisaient les numéros libres en même temps : deux fichiers CT-99, dont un « -2 »."""
    lire = propositions.next_codes

    def lire_lentement(*args, **kwargs):
        codes = lire(*args, **kwargs)
        time.sleep(0.3)  # le temps qu'une autre demande lise les mêmes numéros, si rien ne l'en empêche
        return codes

    monkeypatch.setattr(propositions, "next_codes", lire_lentement)
    reponses = []

    def enregistrer(cas):
        reponses.append(request(alfred, "POST", "/api/propositions/enregistrer", {"url": f"{demo_url}/index.html", "cas": [cas]}))

    demandes = [threading.Thread(target=enregistrer, args=(cas,)) for cas in (CAS, AUTRE)]
    for demande in demandes:
        demande.start()
    for demande in demandes:
        demande.join()
    assert sorted(status for status, _ in reponses) == [201, 201]
    fichiers = sorted(data["files"][0] for _, data in reponses)
    assert sorted(nom.split("_")[0] for nom in fichiers) == ["CT-06", "CT-07"]


def test_le_bouton_d_enregistrement_ne_part_qu_une_fois(alfred_propositions, pw_page, demo_url):  # noqa: F811
    envois = []
    pw_page.on("request", lambda requete: envois.append(requete.url) if requete.url.endswith("/api/propositions/enregistrer") else None)
    pw_page.goto(alfred_propositions.url)
    pw_page.click("#bouton-proposer")
    pw_page.fill("#prop-url", f"{demo_url}/index.html")
    pw_page.check('input[name="prop-moteur"][value="scripted"]')
    pw_page.click("#prop-lancer")
    expect(pw_page.locator(".proposition")).to_have_count(4, timeout=30_000)
    pw_page.locator("text=Enregistrer la sélection en Gherkin").dblclick()
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    pw_page.wait_for_timeout(400)
    assert len(envois) == 1
    assert len(list(alfred_propositions.cases_dir.glob("US-*.feature"))) == 4  # quatre user stories, une fois chacune


# --- Tester un nouveau site : l'entrée est en haut ------------------------------------------------------


def test_tester_un_nouveau_site_est_en_haut_de_la_colonne(alfred, pw_page):
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    bouton = pw_page.locator("#bouton-nouveau-site")
    expect(bouton).to_have_text("Tester un nouveau site")
    expect(pw_page.locator("#liste-vide")).to_be_hidden()  # il y a des cas : pas de message « par où commencer »
    assert bouton.bounding_box()["y"] < pw_page.locator(".carte-cas").first.bounding_box()["y"]  # au-dessus de la liste
    bouton.click()
    expect(pw_page.locator("#fenetre-propositions")).to_be_visible()
    expect(pw_page.locator("#onglet-site")).to_have_attribute("aria-selected", "true")
    expect(pw_page.locator("#prop-url")).to_be_focused()
    # Un nouveau site : le champ attend son adresse, il ne reprend pas celle du cas choisi
    expect(pw_page.locator("#prop-url")).to_have_value("")
    expect(pw_page.locator("#prop-url")).to_have_attribute("placeholder", "https://adresse-du-site-a-tester")


def test_un_nouveau_site_repart_d_une_fenetre_vide(alfred_propositions, pw_page, demo_url):  # noqa: F811
    """Le bouton du bas rouvre la fenêtre là où on l'avait laissée ; « Tester un nouveau site » efface l'adresse et
    les propositions du site d'avant."""
    pw_page.goto(alfred_propositions.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#prop-url")).to_have_value(f"{demo_url}/index.html")  # l'adresse du cas choisi
    pw_page.check('input[name="prop-moteur"][value="scripted"]')
    pw_page.click("#prop-lancer")
    expect(pw_page.locator(".proposition")).to_have_count(4, timeout=30_000)
    pw_page.click("#onglet-story")
    pw_page.click("#propositions-fermer")
    pw_page.click("#bouton-nouveau-site")
    expect(pw_page.locator("#prop-url")).to_have_value("")
    expect(pw_page.locator("#prop-url")).to_be_focused()
    expect(pw_page.locator(".proposition")).to_have_count(0)
    expect(pw_page.locator("#onglet-site")).to_have_attribute("aria-selected", "true")
    expect(pw_page.locator("#prop-lancer")).to_have_text("Analyser le site")
    # Sans adresse, rien ne part : la fenêtre dit ce qu'elle attend
    pw_page.click("#prop-lancer")
    expect(pw_page.locator("#prop-message")).to_have_text("L'adresse du site doit commencer par http:// ou https://.")
    # Le bouton du bas, lui, repart du site du cas choisi
    pw_page.click("#propositions-fermer")
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#prop-url")).to_have_value(f"{demo_url}/index.html")


def test_pendant_une_mission_l_entree_attend(alfred, pw_page):
    pw_page.goto(alfred.url)
    expect(pw_page.locator("#voix")).to_contain_text("Alfred, votre assistant de test")  # la page a fini de démarrer
    expect(pw_page.locator("#bouton-nouveau-site")).to_be_enabled()
    pw_page.fill("#option-pause", "2")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".etape").first).to_be_visible(timeout=30_000)
    expect(pw_page.locator("#bouton-nouveau-site")).to_be_disabled()
    pw_page.click("#bouton-arret")
    expect(pw_page.locator(".verdict-mot")).to_be_visible(timeout=30_000)
    expect(pw_page.locator("#bouton-nouveau-site")).to_be_enabled()


def test_sans_aucun_cas_la_colonne_dit_par_ou_commencer(alfred, pw_page):
    for fichier in alfred.cases_dir.rglob("*.md"):
        fichier.unlink()
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(0)
    expect(pw_page.locator("#liste-vide")).to_be_visible()
    expect(pw_page.locator("#liste-vide")).to_have_text(
        "Aucun cas de test pour l'instant. « Tester un nouveau site » analyse un site et vous propose ses premiers tests.")
    expect(pw_page.locator("#bouton-nouveau-site")).to_be_visible()


# --- Le modèle se choisit dans la fenêtre des propositions ----------------------------------------------


def test_le_modele_se_choisit_dans_la_fenetre_des_propositions(alfred, pw_page, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    pw_page.goto(alfred.url)
    pw_page.locator("label", has_text="Claude").first.click()  # l'écran principal est réglé sur Claude
    expect(pw_page.locator("#option-modele")).to_have_value("claude-haiku-5-5")
    pw_page.click("#bouton-nouveau-site")
    expect(pw_page.locator('input[name="prop-moteur"][value="claude"]')).to_be_checked()
    liste = pw_page.locator("#prop-modele")
    expect(liste).to_be_visible()
    expect(liste).to_have_value("claude-haiku-5-5")
    assert "claude-sonnet-5-6" in liste.locator("option").evaluate_all("options => options.map(o => o.value)")
    liste.select_option("claude-sonnet-5-6")
    expect(pw_page.locator("#prop-aide")).to_have_text("Modèle de Claude : claude-sonnet-5-6, dès la prochaine demande.")
    assert request(alfred, "GET", "/api/status")[1]["providers"]["claude"]["model"] == "claude-sonnet-5-6"
    # La démo sans IA n'a pas de modèle à choisir
    pw_page.fill("#prop-url", "http://localhost:8000/index.html")
    pw_page.check('input[name="prop-moteur"][value="scripted"]')
    expect(liste).to_be_hidden()
    # Et l'écran principal a suivi sans qu'on y touche : c'est le même réglage, pas un second
    pw_page.click("#propositions-fermer")
    expect(pw_page.locator("#option-modele")).to_have_value("claude-sonnet-5-6")


# --- Les accès d'un cas : un libellé par champ, et un accès enregistré se change ---------------------------

ACCES = """# CT-40 Connexion avec deux accès
URL : {url}/index.html

## Étapes
1. Saisir {{secret:DEMO_IDENTIFIANT}} dans le champ Identifiant
2. Saisir {{secret:DEMO_MOT_DE_PASSE}} dans le champ Mot de passe
"""


@pytest.mark.parametrize("nom, libelle, masque", [
    ("RECETTE_IDENTIFIANT", "Identifiant", False),
    ("login", "Identifiant", False),
    ("NOM_UTILISATEUR", "Identifiant", False),
    ("ADRESSE_EMAIL", "Identifiant", False),
    ("E_MAIL_RECETTE", "Identifiant", False),
    ("COMPTE_DEMO", "Identifiant", False),
    ("USER2", "Identifiant", False),
    ("RECETTE_MOT_DE_PASSE", "Mot de passe", True),
    ("MOT_DE_PASSE_EXEMPLE_TEST", "Mot de passe", True),
    ("Password", "Mot de passe", True),
    ("MDP_RECETTE", "Mot de passe", True),
    # Les deux à la fois : c'est le mot de passe d'un compte, il reste masqué
    ("MOT_DE_PASSE_UTILISATEUR", "Mot de passe", True),
    ("USER_PASSWORD", "Mot de passe", True),
    # Dans le doute, la saisie reste masquée
    ("RECETTE", "Secret", True),
    ("CLE_API", "Secret", True),
    ("PASSEPORT", "Secret", True),  # « PASS » n'est pas un mot entier ici
    ("MAILLE", "Secret", True),
])
def test_le_nom_d_un_secret_dit_ce_qu_il_garde(nom, libelle, masque):
    assert coffre.nature(nom) == (libelle, masque)


def test_les_acces_d_un_cas_sont_dans_l_ordre_ou_il_les_nomme_sans_doublon(monkeypatch):
    monkeypatch.setenv("ALFRED_SECRET_B", "valeur-b")
    monkeypatch.delenv("ALFRED_SECRET_A", raising=False)
    texte = "1. Saisir {secret:B} dans le champ Code\n2. Saisir {secret:a} puis {secret:A} et encore {secret:B}\n"
    assert coffre.acces(texte) == [
        {"variable": "ALFRED_SECRET_B", "libelle": "Secret", "masque": True, "manque": False},
        {"variable": "ALFRED_SECRET_A", "libelle": "Secret", "masque": True, "manque": True}]
    assert coffre.acces("1. Cliquer sur Connexion") == []


@pytest.fixture
def deux_acces(alfred, demo_url, monkeypatch):
    monkeypatch.setenv("ALFRED_SECRET_DEMO_IDENTIFIANT", "compte-de-recette-42")
    monkeypatch.delenv("ALFRED_SECRET_DEMO_MOT_DE_PASSE", raising=False)
    (alfred.cases_dir / "CT-40_acces.md").write_text(ACCES.format(url=demo_url), encoding="utf-8")
    return alfred


def test_la_liste_des_cas_dit_quels_acces_ont_une_valeur(deux_acces):
    status, data = request(deux_acces, "GET", "/api/cases")
    cas = {c["code"]: c for c in data["cases"]}["CT-40"]
    assert cas["secrets"] == [
        {"variable": "ALFRED_SECRET_DEMO_IDENTIFIANT", "libelle": "Identifiant", "masque": False, "manque": False},
        {"variable": "ALFRED_SECRET_DEMO_MOT_DE_PASSE", "libelle": "Mot de passe", "masque": True, "manque": True}]
    assert cas["secrets_manquants"] == ["ALFRED_SECRET_DEMO_MOT_DE_PASSE"]
    assert "compte-de-recette-42" not in json.dumps(data)  # jamais la valeur


def test_chaque_acces_a_son_libelle_et_l_identifiant_se_tape_en_clair(deux_acces, pw_page, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_DEMO_IDENTIFIANT", raising=False)  # ici, les deux sont à donner
    pw_page.goto(deux_acces.url)
    pw_page.locator(".carte-cas", has_text="CT-40").click()
    champs = pw_page.locator("#detail form.secret")
    expect(champs).to_have_count(2)
    expect(champs.nth(0).locator("label")).to_have_text("Identifiant (ALFRED_SECRET_DEMO_IDENTIFIANT)")
    expect(champs.nth(1).locator("label")).to_have_text("Mot de passe (ALFRED_SECRET_DEMO_MOT_DE_PASSE)")
    expect(champs.nth(0).locator("input")).to_have_attribute("type", "text")  # on voit ce qu'on tape : plus de faute cachée
    expect(champs.nth(1).locator("input")).to_have_attribute("type", "password")
    # Le libellé est bien celui du champ : cliquer dessus y met le curseur
    champs.nth(1).locator("label").click()
    expect(champs.nth(1).locator("input")).to_be_focused()


def test_un_acces_enregistre_se_change_depuis_la_page(deux_acces, pw_page):
    pw_page.goto(deux_acces.url)
    pw_page.locator(".carte-cas", has_text="CT-40").click()
    garde = pw_page.locator("#detail .secret-garde")
    expect(garde).to_have_count(1)  # l'identifiant a déjà sa valeur ; le mot de passe, lui, est à donner
    expect(garde.locator(".secret-etat")).to_have_text("Identifiant (ALFRED_SECRET_DEMO_IDENTIFIANT) : valeur enregistrée.")
    assert "compte-de-recette-42" not in pw_page.content()  # la valeur ne revient jamais dans la page
    garde.locator("button", has_text="Changer").click()
    champ = pw_page.locator("#detail form.secret", has_text="ALFRED_SECRET_DEMO_IDENTIFIANT")
    expect(champ.locator("input")).to_be_focused()
    champ.locator("input").fill("autre_utilisateur")
    champ.locator("button", has_text="Enregistrer").click()
    expect(pw_page.locator("#detail .secret-garde .secret-etat")).to_have_text(
        "Identifiant (ALFRED_SECRET_DEMO_IDENTIFIANT) : valeur enregistrée.")
    assert os.environ["ALFRED_SECRET_DEMO_IDENTIFIANT"] == "autre_utilisateur"
