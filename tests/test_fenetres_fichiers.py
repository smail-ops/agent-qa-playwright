"""Les fenêtres des fichiers générés : à quoi sert le fichier, comment le lancer, le lire en couleurs, le récupérer.

Demandé le 24/12/2026, captures à l'appui : les fenêtres du test pytest, du test Robot, des deux scénarios Gherkin et de la
collection Postman montraient un texte brut, sans dire quoi en faire. La fiche d'anomalie, elle, s'ouvre maintenant en page.
"""

import http.client
import json
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import FauxGemini, alfred  # noqa: F401  (alfred : le serveur des tests)

from alfred import server as alfred_server

RACINE = Path(__file__).resolve().parent.parent
DEMO = RACINE / "cas_de_test" / "demo"
EXEMPLES = sorted(p for p in (RACINE / "docs").glob("exemple-*/*") if p.suffix in (".py", ".robot", ".feature"))
LANGAGES = {".py": "python", ".robot": "robot", ".feature": "gherkin", ".json": "json"}
PARCOURS = "Ce test rejoue le parcours sans IA, avec {outil}. À lancer depuis le dossier du projet :"
PRESSE_PAPIERS = """() => { window.copies = [];
  Object.defineProperty(navigator, "clipboard", { value: { writeText: async (texte) => { window.copies.push(texte); } }, configurable: true }); }"""


# --- Les couleurs : un découpage par ligne, qui ne change jamais le texte ---------------------------

def colorer(pw_page, texte, langage):
    """Le découpage fait par la page : une liste de lignes, chaque ligne une liste de [classe, texte]."""
    return pw_page.evaluate("async ([texte, langage]) => (await import('/js/couleurs.js')).colorer(texte, langage)", [texte, langage])


def morceaux(lignes, classe):
    return [texte for ligne in lignes for genre, texte in ligne if genre == classe]


def recolle(lignes):
    return "\n".join("".join(texte for _, texte in ligne) for ligne in lignes)


def test_les_couleurs_ne_changent_pas_le_texte(alfred, pw_page):
    """Chaque fichier d'exemple ressort du découpage tel qu'il y est entré, avec les fins de ligne de Windows aussi."""
    pw_page.goto(alfred.url)
    assert len(EXEMPLES) == 12  # trois dossiers d'exemple : un test pytest, un test Robot, un scénario et sa version Robot
    for exemple in EXEMPLES:
        texte = exemple.read_text(encoding="utf-8")
        for contenu in (texte, texte.replace("\n", "\r\n"), texte.rstrip("\n")):
            lignes = colorer(pw_page, contenu, LANGAGES[exemple.suffix])
            assert recolle(lignes) == contenu, exemple.name
            assert len(lignes) == contenu.count("\n") + 1
        assert morceaux(colorer(pw_page, texte, LANGAGES[exemple.suffix]), "c-cle"), exemple.name  # et il est bien coloré
    # Un langage inconnu, un texte vide : rien n'est coloré, rien n'est perdu
    assert colorer(pw_page, "a\n# b", "cobol") == [[["", "a"]], [["", "# b"]]]
    # Le retour chariot de Windows reste à sa place, hors du commentaire et du titre de section
    assert colorer(pw_page, "x = 1  # note\r\n", "python")[0][-2:] == [["c-com", "# note"], ["", "\r"]]
    assert colorer(pw_page, "*** Settings ***\r\n", "robot")[0] == [["c-sec", "*** Settings ***"], ["", "\r"]]
    assert colorer(pw_page, "", "python") == [[]]
    # Ce qui n'a pas de couleur reste d'un seul morceau : la fenêtre n'a pas un élément par caractère
    assert colorer(pw_page, "a = (b + c) % d", "python") == [[["", "a = (b + c) % d"]]]


PYTHON = '''"""Doc sur
trois lignes : celle-ci est au milieu,
la dernière a un # qui n'est pas un commentaire."""
import os  # un commentaire
@pytest.fixture
def secret(nom: str = "a#b") -> str:
    valeur = f"{nom} = 'x'"  # 'encore'
    if valeur is None and not nom:
        raise RuntimeError('pas d\\'apostrophe \\\\')
    return r"\\d+" + str(12.5) + """fin"""
class Panier:
    important = 1_000
    oubli = "sans fin
    suite = 2
    produit = matrice @autre
'''


def test_couleurs_python(alfred, pw_page):
    pw_page.goto(alfred.url)
    lignes = colorer(pw_page, PYTHON, "python")
    assert recolle(lignes) == PYTHON
    assert morceaux(lignes, "c-txt") == [
        '"""Doc sur', "trois lignes : celle-ci est au milieu,",  # une chaîne sur plusieurs lignes
        'la dernière a un # qui n\'est pas un commentaire."""',
        '"a#b"', 'f"{nom} = \'x\'"', "'pas d\\'apostrophe \\\\'", 'r"\\d+"', '"""fin"""',
        '"sans fin',  # une chaîne jamais fermée s'arrête au bout de sa ligne
    ]
    assert morceaux(lignes, "c-com") == ["# un commentaire", "# 'encore'"]
    assert morceaux(lignes, "c-dec") == ["@pytest.fixture"]  # en début de ligne : « matrice @autre » est un produit
    assert morceaux(lignes, "c-cle") == ["import", "def", "if", "is", "None", "and", "not", "raise", "return", "class"]
    assert morceaux(lignes, "c-nom") == ["secret", "Panier"]  # ce qui est défini : une fonction, une classe
    assert morceaux(lignes, "c-var") == ["12.5", "1_000", "2"]


ROBOT = '''language: fr

*** Settings ***
Library           SeleniumLibrary    timeout=${DELAI}
# un commentaire
*** Test Cases ***
CT-00 Démo # pas un commentaire
    Input Text    css:#user-name    standard_user    # la saisie    de l'identifiant
    Input Password    css:#password    %{MOT_DE_PASSE}
    Étant donné que je suis sur la page "http://x"
    IF    ${chrome}
        Log    oui
    ELSE IF    ${autre}
        Log    non
    END
    ...    suite
    FOR    ${i}    IN RANGE    3
        Log    IN
        Log    Et voilà
        Log    END
    END
    IF    ${ok}    Log    oui    ELSE    Log    %{${imbriquee}}
*** Keywords ***
Cliquer
    [Arguments]    ${localisateur}    @{reste}    &{options}
    RETURN    ${localisateur}
je saisis "${texte}" dans le champ
    Input Text    css:#champ    ${texte}
'''


def test_couleurs_robot(alfred, pw_page):
    pw_page.goto(alfred.url)
    lignes = colorer(pw_page, ROBOT, "robot")
    assert recolle(lignes) == ROBOT
    assert morceaux(lignes, "c-sec") == ["*** Settings ***", "*** Test Cases ***", "*** Keywords ***"]
    # « css:#user-name » est un sélecteur : en Robot, # n'ouvre un commentaire qu'au début d'une cellule
    assert morceaux(lignes, "c-com") == ["# un commentaire", "# la saisie    de l'identifiant"]  # le commentaire va au bout de la ligne
    assert morceaux(lignes, "c-var") == ["${DELAI}", "%{MOT_DE_PASSE}", "${chrome}", "${autre}", "${i}", "${ok}", "%{${imbriquee}}",
                                         "${localisateur}", "@{reste}", "&{options}", "${localisateur}", "${texte}", "${texte}"]
    # « IN », « Et voilà » et « END » sont ici des valeurs passées à Log : un mot ne compte qu'à sa place dans la ligne
    assert morceaux(lignes, "c-cle") == ["Library", "Étant donné que", "IF", "ELSE IF", "END", "FOR", "IN RANGE", "END",
                                         "IF", "ELSE", "[Arguments]", "RETURN"]
    assert morceaux(lignes, "c-nom") == ["CT-00 Démo # pas un commentaire", "Cliquer", 'je saisis "', '" dans le champ']
    assert morceaux(lignes, "c-txt") == ['"http://x"']
    assert morceaux(lignes, "c-dim") == ["..."]


GHERKIN = '''# language: fr
@CT-90 @panier
Fonctionnalité: Panier
  Contexte:
    Étant donné que je suis sur "http://x"
  Plan du scénario: tri <ordre>
    Quand je choisis "<ordre>"
    Alors la page affiche 3 fois "Ajouter"
    Et qu'il fait beau
    Mais pas "Retirer"
    Etna en vue
    Exemples:
      | ordre |
'''
JSON = '''{
  "nom": "a \\"b\\": c",
  "n": -12.5e3, "ok": true, "rien": null,
  "liste": ["x", 2]
}
'''


def test_couleurs_gherkin_et_json(alfred, pw_page):
    pw_page.goto(alfred.url)
    lignes = colorer(pw_page, GHERKIN, "gherkin")
    assert recolle(lignes) == GHERKIN
    assert morceaux(lignes, "c-com") == ["# language: fr"] and morceaux(lignes, "c-dec") == ["@CT-90", "@panier"]
    # « Etna » commence comme « Et » : ce n'est pas un mot-clé
    assert morceaux(lignes, "c-cle") == ["Fonctionnalité:", "Contexte:", "Étant donné que", "Plan du scénario:", "Quand", "Alors",
                                         "Et qu'", "Mais", "Exemples:"]
    assert morceaux(lignes, "c-txt") == ['"http://x"', '"<ordre>"', '"Ajouter"', '"Retirer"']
    assert morceaux(lignes, "c-var") == ["<ordre>"]  # le paramètre d'un plan de scénario

    lignes = colorer(pw_page, JSON, "json")
    assert recolle(lignes) == JSON
    assert morceaux(lignes, "c-cle") == ['"nom"', '"n"', '"ok"', '"rien"', '"liste"']  # les clés
    assert morceaux(lignes, "c-txt") == ['"a \\"b\\": c"', '"x"']  # les valeurs, même avec « : » ou un guillemet dedans
    assert morceaux(lignes, "c-var") == ["-12.5e3", "true", "null", "2"]


# --- Les fenêtres ------------------------------------------------------------------------------------

def lancer(pw_page, serveur, cas="CT-00", verdict="Réussi"):
    """Joue un cas dans Alfred, puis remplace le presse-papiers par une liste : ce qui est copié, on peut le relire."""
    pw_page.goto(serveur.url)
    pw_page.locator(".carte-cas", has_text=cas).click()
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text(verdict, timeout=30_000)
    pw_page.evaluate(PRESSE_PAPIERS)


def ouvrir(pw_page, libelle):
    pw_page.locator(".bouton-fichier", has_text=libelle).click()
    expect(pw_page.locator("#fenetre-fichier")).to_be_visible()


def fichier(pw_page, serveur, nom):
    """Le texte d'un fichier de la mission, tel que le serveur le donne."""
    connexion = http.client.HTTPConnection("127.0.0.1", serveur.server_port, timeout=10)
    connexion.request("GET", pw_page.evaluate(f"window.Alfred.etat.fichiers.{nom}"))
    reponse = connexion.getresponse()
    assert reponse.status == 200
    return reponse.read().decode("utf-8")


def couleurs(pw_page, classe):
    return pw_page.locator(f"#fichier-contenu .{classe}").all_text_contents()


def texte_affiche(pw_page):
    return pw_page.locator("#fichier-contenu").evaluate("pre => pre.textContent")


def test_fenetre_du_test_pytest(alfred, pw_page):
    erreurs = []
    pw_page.on("pageerror", lambda exc: erreurs.append(str(exc)))
    lancer(pw_page, alfred)
    ouvrir(pw_page, "Test pytest")
    expect(pw_page.locator("#fichier-titre")).to_have_text("Test pytest généré")
    assert pw_page.evaluate("document.activeElement.id") == "fichier-fermer"  # la touche Entrée ferme : elle ne télécharge rien
    # À quoi il sert, et la commande qui le lance, prête à copier
    expect(pw_page.locator("#fichier-usage-phrase")).to_be_visible()
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text(PARCOURS.format(outil="Playwright"))
    dossier = pw_page.evaluate("window.Alfred.etat.dossier")
    assert re.search(r"rapports/\d{8}-\d{6}_ct_00_demo_locale_connexion_et_panier$", dossier)
    commande = f'pytest "{dossier}/test_ct_00_demo_locale_connexion_et_panier.py"'
    expect(pw_page.locator("#fichier-commande-texte")).to_be_visible()
    expect(pw_page.locator("#fichier-commande-texte")).to_have_text(commande)
    pw_page.click("#fichier-commande-copier")
    expect(pw_page.locator("#fichier-commande-copier")).to_have_text("Copié")
    assert pw_page.evaluate("window.copies") == [commande]
    # Le texte est intact, numéroté et en couleurs
    brut = fichier(pw_page, alfred, "pytest")
    assert texte_affiche(pw_page) == brut
    assert pw_page.locator("#fichier-contenu .ligne").count() == len(brut.splitlines()) > 20
    assert pw_page.locator("#fichier-contenu").get_attribute("data-langage") == "python"
    assert pw_page.locator("#fichier-contenu").evaluate("pre => pre.style.getPropertyValue('--chiffres')") == "2"  # moins de 100 lignes
    assert {"import", "from", "def", "if", "not", "raise", "return"} <= set(couleurs(pw_page, "c-cle"))
    textes = couleurs(pw_page, "c-txt")
    assert textes[0] == '"""Test généré automatiquement par agent-qa-playwright.'  # la documentation, sur plusieurs lignes
    assert "'standard_user'" in textes and "'MOT_DE_PASSE_127_0_0_1'" in textes
    assert couleurs(pw_page, "c-com") == ["# les mots de passe de test sont dans le fichier .env du projet"]
    # Les numéros de ligne sont dessinés à côté du texte, ils n'en font pas partie : « Copier » donne le fichier, rien d'autre
    numeros = pw_page.locator("#fichier-contenu .ligne").evaluate_all(
        "lignes => lignes.slice(0, 3).map((ligne) => [getComputedStyle(ligne, '::before').content, getComputedStyle(ligne, '::before').width])")
    assert all(contenu.startswith("counter(") and float(largeur.removesuffix("px")) > 10 for contenu, largeur in numeros), numeros
    pw_page.click("#fichier-copier")
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copié")
    assert pw_page.evaluate("window.copies[1]") == brut
    # Le fichier se télécharge sous son nom
    assert pw_page.locator("#fichier-telecharger").get_attribute("href") == pw_page.evaluate("window.Alfred.etat.fichiers.pytest")
    with pw_page.expect_download() as telechargement:
        pw_page.click("#fichier-telecharger")
    assert telechargement.value.suggested_filename == "test_ct_00_demo_locale_connexion_et_panier.py"
    assert Path(telechargement.value.path()).read_text(encoding="utf-8") == brut
    expect(pw_page.locator("#fichier-onglet")).to_be_hidden()
    expect(pw_page.locator("#fichier-appels")).to_be_hidden()
    expect(pw_page.locator("#fichier-plus")).to_be_hidden()
    # Le texte défile dans la fenêtre, sous l'en-tête qui reste en vue
    fenetre, tete, code = (pw_page.locator(s).bounding_box() for s in ("#fenetre-fichier", "#fichier-usage", "#fichier-contenu"))
    assert code["y"] >= tete["y"] + tete["height"] - 1 and code["y"] + code["height"] <= fenetre["y"] + fenetre["height"] + 1
    assert pw_page.locator("#fichier-contenu").evaluate("pre => pre.scrollHeight > pre.clientHeight")
    assert erreurs == []


def test_fenetres_robot_et_gherkin(alfred, pw_page):
    lancer(pw_page, alfred)
    dossier = pw_page.evaluate("window.Alfred.etat.dossier")
    ouvrir(pw_page, "Test Robot")
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text(PARCOURS.format(outil="Robot Framework et SeleniumLibrary"))
    expect(pw_page.locator("#fichier-commande-texte")).to_have_text(f'robot "{dossier}/ct_00_demo_locale_connexion_et_panier.robot"')
    assert texte_affiche(pw_page) == fichier(pw_page, alfred, "robot")
    assert couleurs(pw_page, "c-sec") == ["*** Settings ***", "*** Variables ***", "*** Test Cases ***", "*** Keywords ***"]
    commentaires = couleurs(pw_page, "c-com")
    assert len(commentaires) == 3 and all(c.startswith("#") for c in commentaires)
    assert "css:#user-name" in texte_affiche(pw_page) and not any("user-name" in c for c in commentaires)
    variables = couleurs(pw_page, "c-var")
    assert "${DELAI}" in variables and "%{MOT_DE_PASSE_127_0_0_1}" in variables
    assert {"Library", "[Documentation]", "[Arguments]", "IF", "ELSE", "END"} <= set(couleurs(pw_page, "c-cle"))
    assert couleurs(pw_page, "c-nom")[:2] == ["CT-00 Démo locale : connexion et panier", "Ouvrir le navigateur"]
    with pw_page.expect_download() as telechargement:
        pw_page.click("#fichier-telecharger")
    assert telechargement.value.suggested_filename == "ct_00_demo_locale_connexion_et_panier.robot"
    pw_page.click("#fichier-commande-copier")
    expect(pw_page.locator("#fichier-commande-copier")).to_have_text("Copié")
    pw_page.click("#fichier-fermer")

    # Le scénario Gherkin : un texte à relire, pas une commande
    ouvrir(pw_page, "Scénario Gherkin")
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text(
        "Le parcours en langage métier : à relire avec le PO, ou à joindre au ticket. Pour le lancer, ouvrez « Gherkin pour Robot ».")
    expect(pw_page.locator("#fichier-commande")).to_be_hidden()
    expect(pw_page.locator("#fichier-chemin")).to_be_visible()
    expect(pw_page.locator("#fichier-chemin")).to_have_text(f"Fichier : {dossier}/ct_00_demo_locale_connexion_et_panier.feature")
    assert texte_affiche(pw_page) == fichier(pw_page, alfred, "gherkin")
    mots = couleurs(pw_page, "c-cle")
    assert mots[:3] == ["Fonctionnalité:", "Scénario:", "Étant donné que"] and {"Quand", "Et", "Alors"} <= set(mots)
    assert couleurs(pw_page, "c-com")[0] == "# language: fr" and couleurs(pw_page, "c-dec") == ["@CT-00"]
    assert '"standard_user"' in couleurs(pw_page, "c-txt")
    pw_page.click("#fichier-fermer")

    ouvrir(pw_page, "Gherkin pour Robot")
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text(
        "Le scénario Gherkin, exécutable tel quel avec Robot Framework. À lancer depuis le dossier du projet :")
    expect(pw_page.locator("#fichier-commande-texte")).to_have_text(f'robot "{dossier}/ct_00_demo_locale_connexion_et_panier_bdd.robot"')
    expect(pw_page.locator("#fichier-chemin")).to_be_hidden()  # le chemin est dans la commande
    expect(pw_page.locator("#fichier-commande-copier")).to_have_text("Copier la commande")  # « Copié » valait pour la fenêtre d'avant
    assert pw_page.locator("#fichier-contenu").get_attribute("data-langage") == "robot"
    assert {"Étant donné que", "Quand", "Alors"} <= set(couleurs(pw_page, "c-cle"))


@pytest.fixture
def catalogue(alfred, demo_url):
    """Alfred avec CT-97, dont la page appelle une API : l'agent en tire une collection Postman."""
    source = DEMO / "CT-97_demo_catalogue_api.md"
    (alfred.cases_dir / "demo" / source.name).write_text(source.read_text(encoding="utf-8").replace("http://localhost:8000", demo_url),
                                                         encoding="utf-8")
    shutil.copy(DEMO / "scenario_CT-97.json", alfred.cases_dir / "demo")
    return alfred


def test_fenetre_de_la_collection_postman(catalogue, pw_page, demo_url):
    lancer(pw_page, catalogue, "CT-97")
    dossier = pw_page.evaluate("window.Alfred.etat.dossier")
    ouvrir(pw_page, "Collection Postman")
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text(
        "Les appels d'API faits par la page pendant le test, avec leurs vérifications. À rejouer avec Newman (il faut Node.js), depuis le dossier du projet :")
    nom = "ct_97_demo_locale_catalogue_charge_par_l_api"
    expect(pw_page.locator("#fichier-commande-texte")).to_have_text(
        f'npx newman run "{dossier}/{nom}.postman_collection.json" -e "{dossier}/{nom}.postman_environment.json"')
    # Postman a besoin des deux fichiers : la collection (« Télécharger », en haut) et son environnement
    expect(pw_page.locator("#fichier-plus-texte")).to_be_visible()
    expect(pw_page.locator("#fichier-plus-texte")).to_have_text(
        "Dans Postman : Import, puis la collection et son environnement (l'adresse du site, les variables à remplir).")
    with pw_page.expect_download() as telechargement:
        pw_page.click("#fichier-environnement")
    assert telechargement.value.suggested_filename == f"{nom}.postman_environment.json"
    environnement = json.loads(Path(telechargement.value.path()).read_text(encoding="utf-8"))
    assert environnement["values"][0] == {"key": "baseUrl", "value": demo_url, "type": "default", "enabled": True}
    with pw_page.expect_download() as telechargement:
        pw_page.click("#fichier-telecharger")
    assert telechargement.value.suggested_filename == f"{nom}.postman_collection.json"
    # La liste des appels, lisible sans déchiffrer le JSON
    brut = fichier(pw_page, catalogue, "postman")
    assert [appel["name"] for appel in json.loads(brut)["item"]] == [
        "GET /api/produits.json", "GET /api/produits.json?recherche=lampe", "GET /api/produits/2.json"]
    expect(pw_page.locator("#fichier-appels")).to_be_visible()
    expect(pw_page.locator("#fichier-appels-resume")).to_have_text("3 appels d'API, 9 vérifications")
    lignes = pw_page.locator("#fichier-appels li")
    expect(lignes).to_have_count(3)
    for k in range(3):  # la liste se voit en entier : le JSON, plus bas, ne lui prend pas sa place
        expect(lignes.nth(k)).to_be_in_viewport(ratio=1)
    assert pw_page.locator("#fichier-contenu").bounding_box()["height"] > 100  # et il reste de quoi lire le JSON
    expect(lignes.nth(1).locator(".appel-methode")).to_have_text("GET")
    expect(lignes.nth(1).locator(".appel-nom")).to_have_text("/api/produits.json?recherche=lampe")
    expect(lignes.nth(1).locator(".appel-note")).to_have_text("Envoyée par la page à l'étape 3 du test.")
    expect(lignes.nth(2).locator(".appel-verifications")).to_have_text(
        "Vérifie : Statut 200 · Réponse au format JSON · Champs de la réponse : id, nom, prix, stock, description")
    # Le JSON est intact et en couleurs
    assert texte_affiche(pw_page) == brut and pw_page.locator("#fichier-contenu").get_attribute("data-langage") == "json"
    assert '"info"' in couleurs(pw_page, "c-cle") and '"GET"' in couleurs(pw_page, "c-txt")
    # Une autre fenêtre ne garde rien de celle-ci
    pw_page.click("#fichier-fermer")
    ouvrir(pw_page, "Test pytest")
    expect(pw_page.locator("#fichier-appels")).to_be_hidden()
    expect(pw_page.locator("#fichier-plus")).to_be_hidden()
    expect(pw_page.locator("#fichier-appels li")).to_have_count(0)


def test_collection_postman_illisible_ou_rangee_en_dossiers(alfred, pw_page):
    """La liste des appels vient du fichier : elle suit les dossiers d'une collection, et se tait devant un fichier abîmé."""
    pw_page.goto(alfred.url)
    appels = "async (texte) => (await import('/js/fichiers.js')).appelsPostman(texte)"
    collection = {"item": [
        {"name": "Panier", "item": [{"name": "POST /api/panier", "request": {"method": "POST", "description": "Étape 2."},
                                    "event": [{"listen": "prerequest", "script": {"exec": ['pm.test("avant", () => {});']}},
                                              {"listen": "test", "script": {"exec": ['pm.test("Statut \\"201\\"", function () {', "});"]}}]}]},
        {"name": "Sans méthode", "request": {}},
        {"name": "<img src=x onerror=alert(1)>", "request": {"method": "GET"}},
        "pas un appel", None, 7, {"name": "Une note, sans requête"}, {"name": "Une adresse seule", "request": "https://exemple.test"},
        {"name": "Un dossier vide", "item": []},
    ]}
    assert pw_page.evaluate(appels, json.dumps(collection)) == [
        {"methode": "POST", "nom": "/api/panier", "note": "Étape 2.", "verifications": ['Statut "201"']},
        {"methode": "GET", "nom": "Sans méthode", "note": "", "verifications": []},
        {"methode": "GET", "nom": "<img src=x onerror=alert(1)>", "note": "", "verifications": []},
    ]
    for abime in ("", "{", "[]", "null", '{"item": 3}', '"texte"'):
        assert pw_page.evaluate(appels, abime) == [], abime

    # Dans la fenêtre : un seul appel s'écrit au singulier, et un fichier abîmé s'affiche quand même, sans liste
    dossier = alfred.missions.reports_dir / "20261225-090000_ct_08"
    dossier.mkdir(parents=True)
    seul = {"item": [{"name": "GET /api/stock", "request": {"method": "GET"},
                      "event": [{"listen": "test", "script": {"exec": ['pm.test("Statut 200", function () {', "});"]}}]}]}
    (dossier / "ct_08.postman_collection.json").write_text(json.dumps(seul), encoding="utf-8")
    (dossier / "abimee.postman_collection.json").write_text('{"item": [', encoding="utf-8")
    ouvrir_la_collection = """(adresse) => window.Alfred.executerAction({ type: "ouvrir", fichier: "postman", url: adresse, titre: "CT-08" })"""
    pw_page.evaluate(ouvrir_la_collection, "/rapports/20261225-090000_ct_08/ct_08.postman_collection.json")
    expect(pw_page.locator("#fichier-appels-resume")).to_have_text("1 appel d'API, 1 vérification")
    expect(pw_page.locator("#fichier-appels li")).to_have_text("GET/api/stockVérifie : Statut 200")
    expect(pw_page.locator("#fichier-appels .appel-note")).to_have_count(0)  # pas de note : pas de ligne vide
    pw_page.click("#fichier-fermer")
    pw_page.evaluate(ouvrir_la_collection, "/rapports/20261225-090000_ct_08/abimee.postman_collection.json")
    assert texte_affiche(pw_page) == '{"item": ['
    expect(pw_page.locator("#fichier-appels")).to_be_hidden()
    expect(pw_page.locator("#fichier-commande-texte")).to_contain_text("abimee.postman_environment.json")  # le mode d'emploi reste


def test_fenetre_de_la_fiche_d_anomalie_en_page(alfred, pw_page, monkeypatch):
    """La fiche d'anomalie s'ouvre mise en forme, comme le rapport. Son texte, pour un ticket, se copie d'un clic."""
    diagnostic = {"nature": "bug", "gravite": "majeure", "titre": "Le texte attendu manque",
                  "explication": "La page ne contient pas le texte. " + "Le titre attendu n'apparaît nulle part sur la page. " * 4,
                  "suggestion": "Signaler le bug."}
    scenario = [{"action": "check_text", "args": {"text": "Texte introuvable"}},
                {"action": "finish", "args": {"status": "FAIL", "summary": "Le texte attendu manque."}},
                {"raw": json.dumps(diagnostic, ensure_ascii=False)}]
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(scenario))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    pw_page.goto(alfred.url)
    pw_page.click("text=Autre cas")
    pw_page.check('input[name="moteur"][value="gemini"]')
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Échec", timeout=30_000)
    pw_page.evaluate(PRESSE_PAPIERS)

    ouvrir(pw_page, "Fiche d'anomalie")
    expect(pw_page.locator("#fichier-titre")).to_have_text("Fiche d'anomalie")
    fiche = pw_page.frame_locator("#fichier-page")
    expect(fiche.locator("h1")).to_have_text("Fiche d'anomalie : Le texte attendu manque")
    expect(fiche.locator(".verdict")).to_have_text("Échec")
    for cache in ("#fichier-contenu", "#fichier-usage", "#fichier-telecharger", "#fichier-appels"):
        expect(pw_page.locator(cache)).to_be_hidden()
    assert pw_page.locator("#fichier-onglet").get_attribute("href") == pw_page.evaluate("window.Alfred.etat.fichiers.anomalie_html")
    # Le texte de la fiche, pour un ticket : il se copie sans quitter la page
    copier = pw_page.locator("#fichier-copier")
    expect(copier).to_have_text("Copier le texte")
    copier.click()
    expect(copier).to_have_text("Copié")
    assert pw_page.evaluate("window.copies") == [fichier(pw_page, alfred, "anomalie")]
    assert pw_page.evaluate("window.copies[0]").startswith("# Fiche d'anomalie : Le texte attendu manque")
    # Dans la fiche, le lien vers le rapport s'ouvre dans un onglet : la fenêtre garde la fiche
    with pw_page.expect_popup() as ouverture:
        fiche.locator('a:has-text("Rapport complet")').click()
    assert ouverture.value.url.endswith("/rapport.html")
    ouverture.value.close()
    pw_page.click("#fichier-fermer")

    # Le rapport en page offre son texte de la même façon
    ouvrir(pw_page, "Lire le rapport")
    expect(pw_page.frame_locator("#fichier-page").locator("h1")).to_contain_text("Rapport de mission : CT-01")
    expect(copier).to_have_text("Copier le texte")
    copier.click()
    expect(copier).to_have_text("Copié")
    assert pw_page.evaluate("window.copies[1]") == fichier(pw_page, alfred, "rapport")
    pw_page.click("#fichier-fermer")

    # Une fiche d'avant sa page (une ancienne exécution) n'a que son texte : il s'affiche, à la ligne, sans numéros,
    # même juste après un fichier de code
    ouvrir(pw_page, "Test pytest")
    assert pw_page.locator("#fichier-contenu").get_attribute("data-langage") == "python"
    pw_page.click("#fichier-fermer")
    pw_page.evaluate("() => { delete window.Alfred.etat.fichiers.anomalie_html; }")
    ouvrir(pw_page, "Fiche d'anomalie")
    texte = fichier(pw_page, alfred, "anomalie")
    assert texte_affiche(pw_page) == texte and max(len(ligne) for ligne in texte.splitlines()) > 150  # une longue ligne au moins
    expect(pw_page.locator("#fichier-usage-phrase")).to_have_text("La fiche en texte : à coller dans un ticket.")
    expect(pw_page.locator("#fichier-commande")).to_be_hidden()
    expect(pw_page.locator("#fichier-page")).to_be_hidden()
    expect(copier).to_have_text("Copier")
    assert pw_page.locator("#fichier-contenu .ligne").count() == 0 and pw_page.locator("#fichier-contenu").get_attribute("data-langage") is None
    assert pw_page.locator("#fichier-contenu").evaluate("pre => pre.scrollWidth <= pre.clientWidth")  # un texte se lit sans défiler de côté
    with pw_page.expect_download() as telechargement:
        pw_page.click("#fichier-telecharger")
    assert telechargement.value.suggested_filename == "anomalie.md"


def test_fichier_d_une_execution_passee(alfred, pw_page):
    """« Ouvre le test pytest de CT-00 » : le fichier d'une exécution passée dit aussi où il est et comment le lancer."""
    lancer(pw_page, alfred)
    dossier = pw_page.evaluate("window.Alfred.etat.dossier")
    racine, nom = dossier.rsplit("/", 1)
    assert pw_page.evaluate("window.Alfred.etat.statut.dossier_rapports") == racine
    # Sous Windows, les fichiers écrits par l'agent ont des fins de ligne « retour chariot, saut de ligne ». Et un test joué
    # avec Firefox le dit dans sa commande.
    test = alfred.missions.reports_dir / nom / "test_ct_00_demo_locale_connexion_et_panier.py"
    source = test.read_text(encoding="utf-8")
    assert "Lancement : pytest test_ct_00_demo_locale_connexion_et_panier.py\n" in source
    windows = source.replace(".py\n", ".py --browser firefox\n", 1).replace("\n", "\r\n").removesuffix("\r\n")  # et sans saut final
    test.write_bytes(windows.encode("utf-8"))
    pw_page.reload()  # une autre séance : plus de mission en cours, le fichier vient du dossier des rapports
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    assert pw_page.evaluate("window.Alfred.etat.dossier") == ""
    pw_page.evaluate("""(adresse) => window.Alfred.executerAction({ type: "ouvrir", fichier: "pytest", url: adresse, titre: "CT-00 Démo locale" })""",
                     f"/rapports/{nom}/test_ct_00_demo_locale_connexion_et_panier.py")
    expect(pw_page.locator("#fichier-titre")).to_have_text("Test pytest généré : CT-00 Démo locale")
    expect(pw_page.locator("#fichier-commande-texte")).to_have_text(
        f'pytest "{dossier}/test_ct_00_demo_locale_connexion_et_panier.py" --browser firefox')
    assert texte_affiche(pw_page) == windows
    assert pw_page.locator("#fichier-contenu .ligne").count() == len(source.splitlines())
    assert couleurs(pw_page, "c-com") == ["# les mots de passe de test sont dans le fichier .env du projet"]  # sans le retour chariot
    assert "def" in couleurs(pw_page, "c-cle")
    pw_page.click("#fichier-fermer")

    # La commande ne reprend du fichier que le navigateur, parmi ceux que l'agent connaît : rien d'autre n'y entre
    adresse = f"/rapports/{nom}/test_ct_00_demo_locale_connexion_et_panier.py"
    ouvrir_le_test = """(adresse) => window.Alfred.executerAction({ type: "ouvrir", fichier: "pytest", url: adresse, titre: "CT-00" })"""
    for piege in (".py --browser firefox && echo piège\n", ".py --browser lynx\n", ".py --headed\n"):
        test.write_text(source.replace(".py\n", piege, 1), encoding="utf-8")
        pw_page.evaluate(ouvrir_le_test, adresse)
        expect(pw_page.locator("#fichier-contenu")).to_contain_text(piege.strip())
        expect(pw_page.locator("#fichier-commande-texte")).to_have_text(f'pytest "{dossier}/test_ct_00_demo_locale_connexion_et_panier.py"')
        pw_page.click("#fichier-fermer")
    # Un fichier qui n'existe plus : Alfred le dit, la fenêtre reste fermée
    pw_page.evaluate(ouvrir_le_test, f"/rapports/{nom}/test_absent.py")
    expect(pw_page.locator("#voix")).to_contain_text("Je n'arrive pas à ouvrir ce fichier.")
    expect(pw_page.locator("#fenetre-fichier")).to_be_hidden()

    # Le rapport d'une exécution passée, ouvert par sa page : son texte est à côté
    pw_page.evaluate(PRESSE_PAPIERS)
    pw_page.evaluate("""(adresse) => window.Alfred.executerAction({ type: "ouvrir", fichier: "rapport", url: adresse, titre: "CT-00" })""",
                     f"/rapports/{nom}/rapport.html")
    expect(pw_page.frame_locator("#fichier-page").locator("h1")).to_contain_text("Rapport de mission : CT-00")
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copier le texte")
    pw_page.click("#fichier-copier")
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copié")
    assert pw_page.evaluate("window.copies[0]").startswith("# Rapport : CT-00 Démo locale : connexion et panier")


def test_le_texte_d_une_page_arrive_trop_tard(alfred, pw_page):
    """Le texte du rapport se charge pendant que le testeur ouvre déjà un autre fichier : « Copier » donne le fichier affiché."""
    lancer(pw_page, alfred)
    retenues = []
    pw_page.route("**/rapport.md", lambda route: retenues.append(route))  # la réponse attend qu'on la libère
    try:
        ouvrir(pw_page, "Lire le rapport")
        expect(pw_page.frame_locator("#fichier-page").locator("h1")).to_contain_text("Rapport de mission : CT-00")
        expect(pw_page.locator("#fichier-copier")).to_be_hidden()  # pas de bouton tant que le texte n'est pas là
        # Sans fermer la fenêtre (une commande à la voix, par exemple), le testeur ouvre le test pytest
        pw_page.evaluate("() => window.Alfred.executer({ type: 'ouvrir', fichier: 'pytest' })")
        expect(pw_page.locator("#fichier-titre")).to_have_text("Test pytest généré")
        expect(pw_page.locator("#fichier-page")).not_to_have_attribute("src", re.compile(".*"))  # la page du rapport n'est plus chargée
        assert len(retenues) == 1
    finally:
        for retenue in retenues:  # libérée dans tous les cas : un test en échec ne laisse pas de requête en suspens
            retenue.continue_()
    pw_page.wait_for_timeout(400)  # le texte du rapport arrive maintenant, trop tard
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copier")
    pw_page.click("#fichier-copier")
    assert pw_page.evaluate("window.copies") == [fichier(pw_page, alfred, "pytest")]
