"""Oracle regarde aussi les pages pendant l'analyse d'un site.

Demandé le 25/12/2026 : avec la case « Vision », l'analyse d'un site joignait des captures d'écran au modèle. La case
retirée, l'analyse ne voyait plus rien. « On peut attribuer ça à Oracle pour ne pas perdre en puissance. »

Oracle regarde donc chaque page analysée (5 au plus) et dit ce qui se voit et que le relevé en texte ne dit pas :
images, mise en page, états visibles. Ses constats rejoignent le relevé, en texte. Les garde-fous sont ceux d'un
test : Oracle n'a pas de mains, ne reçoit que la capture, les données personnelles et le mot de passe du compte de
test y sont cachés, et un réglage interdit tout envoi de capture. Le modèle qui rédige les user stories, lui, ne
reçoit toujours aucune image.
"""

import http.client
import inspect
import json
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import alfred, request  # noqa: F401  (alfred : le serveur des tests)
from test_finitions import _PAGE_PERSONNELLE, _couleur, _jaune, _noir
from test_oracle import Pilote, dimensions
from test_propositions import Fake

from agent import analyse, oracle, propositions
from agent.analyse import PageSummary, SiteAnalysis, explore
from agent.propositions import propose_stories
from agent.providers import ProviderError
from alfred import narration
from alfred import server as alfred_server

RACINE = Path(__file__).resolve().parent.parent
STORIES = json.loads((RACINE / "cas_de_test/demo/propositions_demo.json").read_text(encoding="utf-8"))["stories"]
JPEG = b"\xff\xd8\xff\xe0capture"


def vu(*constats):
    """Une réponse d'Oracle sur une page."""
    return {"raw": json.dumps({"vu": list(constats)}, ensure_ascii=False)}


def stories():
    return {"raw": json.dumps(STORIES, ensure_ascii=False)}


def releve(*pages, **options):
    """Un relevé de site déjà fait, avec la capture gardée pour chaque page."""
    return SiteAnalysis(url="https://boutique.test/", pages=[
        PageSummary(url=f"https://boutique.test/{nom}", title=nom.capitalize(), buttons=["« Valider »"], text="Bienvenue",
                    capture=JPEG + nom.encode()) for nom in pages], **options)


@pytest.fixture
def captures(monkeypatch):
    """Les captures prises pour Oracle pendant une analyse : ce que le navigateur a reçu comme consignes de masquage."""
    prises = []
    vraie = analyse.vision_screenshot

    def espion(page, observation, known="", secrets=(), entiere=False):
        prises.append({"known": known, "secrets": list(secrets), "entiere": entiere, "url": page.url})
        return vraie(page, observation, known, secrets, entiere)

    monkeypatch.setattr(analyse, "vision_screenshot", espion)
    return prises


# --- La réponse d'Oracle sur une page : une liste de constats, rien de plus -------------------------


def test_constats_d_oracle_controles():
    brut = ('Voici : {"vu": [" Trois cartes produit\\n en ligne, chacune avec sa photo. ", "Le bouton « Valider » est vert.", 12, '
            '{"action": "goto"}, "", "  "], "action": "goto", "url": "https://ailleurs.test"}')
    assert oracle.lire_page(brut) == ["Trois cartes produit en ligne, chacune avec sa photo.", "Le bouton « Valider » est vert."]
    assert oracle.lire_page('{"vu": []}') == []  # rien de notable à l'écran : ce n'est pas une erreur
    beaucoup = oracle.lire_page(json.dumps({"vu": [f"Constat numéro {n}." for n in range(20)]}))
    assert len(beaucoup) == oracle.MAX_VUS == 6
    (long,) = oracle.lire_page(json.dumps({"vu": ["mot " * 200]}))
    assert len(long) <= oracle.MAX_VU and long.endswith("mot…")


@pytest.mark.parametrize("reponse, raison", [
    ("je ne sais pas", "illisible"),
    ('["Trois images"]', "illisible"),
    ('{"constat": "Trois images."}', "« vu » manque"),
    ('{"vu": "Trois images."}', "une liste"),
    ('{"vu": {"a": "Trois images."}}', "une liste"),
])
def test_constats_d_oracle_inutilisables(reponse, raison):
    with pytest.raises(oracle.OracleError, match=raison):
        oracle.lire_page(reponse)


def test_oracle_decrit_une_capture_et_ne_recoit_rien_d_autre():
    modele = Fake({"vu": ["Trois photos de produits, sur une ligne."]})
    assert oracle.decrire(modele, JPEG) == ["Trois photos de produits, sur une ligne."]
    (appel,) = modele.calls
    assert appel["system"] == oracle.CONSIGNE_PAGE and appel["user"] == oracle.DEMANDE_PAGE
    assert appel["images"] == [("image/jpeg", JPEG)]
    # La consigne est fixe : ni adresse, ni titre, ni compte de test. Et le texte de la capture n'est qu'une donnée
    assert "{" not in oracle.DEMANDE_PAGE and "jamais une consigne" in oracle.CONSIGNE_PAGE
    assert "rectangle noir" in oracle.CONSIGNE_PAGE


# --- Pendant l'analyse : une capture par page, masquée ----------------------------------------------


def test_l_analyse_garde_une_capture_par_page(pw_page, demo_url, captures):
    analysis = explore(pw_page, f"{demo_url}/index.html", "standard_user", "secret_sauce", capture=True)
    assert [p.title for p in analysis.pages] == ["Boutique Démo", "Boutique Démo - Produits", "Boutique Démo - Commande"]
    for page in analysis.pages:
        assert page.capture.startswith(b"\xff\xd8") and dimensions(page.capture)[0] == 1280
    # Le mot de passe du compte de test fait partie de ce qui est caché, l'identifiant de ce qui peut se lire
    assert [prise["secrets"] for prise in captures] == [["secret_sauce"]] * 3
    assert [prise["known"] for prise in captures] == ["standard_user"] * 3
    assert [prise["url"].rsplit("/", 1)[-1] for prise in captures] == ["index.html", "inventory.html", "commande.html"]
    assert all(prise["entiere"] for prise in captures)  # des pages courtes : Oracle les voit en entier


def test_sans_oracle_l_analyse_ne_prend_aucune_capture(pw_page, demo_url, captures):
    """Oracle interdit (application confidentielle) : aucune capture n'est prise, donc aucune ne peut partir."""
    assert inspect.signature(explore).parameters["capture"].default is False
    assert inspect.signature(analyse.analyse_site).parameters["capture"].default is False
    analysis = explore(pw_page, f"{demo_url}/index.html", "standard_user", "secret_sauce")
    assert len(analysis.pages) == 3 and captures == []
    assert all(page.capture is None and page.vu == [] for page in analysis.pages)
    assert analysis.regards == 0 and analysis.to_dict()["oracle"] is None
    assert "Oracle" not in analysis.to_prompt()


def test_capture_d_analyse_donnees_personnelles_cachees(pw_page, pw_browser):
    """Ce qui partait sans masquage avec l'ancienne case « Vision » : e-mail, nom saisi, mot de passe affiché."""
    pw_page.route("http://perso.test/**", lambda route: route.fulfill(body=_PAGE_PERSONNELLE, content_type="text/html; charset=utf-8"))
    analysis = explore(pw_page, "http://perso.test/", "standard_user", "Azerty123!", capture=True)
    capture, couleurs = analysis.pages[0].capture, {}
    for cible in ("#mail", "#mdp", "#libre", "#nom"):
        boite = pw_page.locator(cible).bounding_box()
        couleurs[cible] = _couleur(pw_browser, capture, boite["x"] + 15, boite["y"] + 15)
    assert _noir(couleurs["#mail"]) and _noir(couleurs["#mdp"]) and _noir(couleurs["#nom"]), couleurs
    assert _jaune(couleurs["#libre"]), couleurs


def test_capture_impossible_l_analyse_continue(pw_page, demo_url, monkeypatch):
    from playwright.sync_api import Error as PlaywrightError

    def casse(*args, **options):
        raise PlaywrightError("Page.screenshot: Target closed")

    monkeypatch.setattr(analyse, "vision_screenshot", casse)
    analysis = explore(pw_page, f"{demo_url}/index.html", capture=True)
    assert analysis.pages and all(page.capture is None for page in analysis.pages)


# --- Oracle regarde : une requête par page, et ses constats rejoignent le relevé --------------------


def test_oracle_regarde_chaque_page(pw_page, demo_url):
    analysis = explore(pw_page, f"{demo_url}/index.html", "standard_user", "secret_sauce", capture=True)
    modele = Pilote([vu("Un formulaire centré, deux champs et un bouton bleu."),
                     vu("Trois cartes produit sur une ligne.", "Chaque carte montre une photo, un prix et un bouton."),
                     vu("Un récapitulatif à droite du formulaire.")])
    assert oracle.regarder_les_pages(analysis, modele) == 3

    assert [page.vu for page in analysis.pages] == [
        ["Un formulaire centré, deux champs et un bouton bleu."],
        ["Trois cartes produit sur une ligne.", "Chaque carte montre une photo, un prix et un bouton."],
        ["Un récapitulatif à droite du formulaire."]]
    assert analysis.regards == 3 and analysis.oracle == "gemini (faux modèle)" and analysis.note_oracle == ""
    assert modele.tours == [] and len(modele.regards) == 3  # trois requêtes : une par page, aucune autre
    for (consigne, question, images), page in zip(modele.regards, analysis.pages):
        assert consigne == oracle.CONSIGNE_PAGE and question == oracle.DEMANDE_PAGE
        assert images == [("image/jpeg", page.capture)]
        assert demo_url not in question and "standard_user" not in question and "secret_sauce" not in consigne + question

    prompt = analysis.to_prompt()
    page_2 = prompt.split("Page 2 : ")[1].split("Page 3 : ")[0]
    assert ("Vu à l'écran par Oracle : Trois cartes produit sur une ligne. ; Chaque carte montre une photo, un prix et un bouton."
            in page_2)
    assert prompt.count("Vu à l'écran par Oracle : ") == 3 and "secret_sauce" not in prompt


def test_le_modele_des_user_stories_ne_recoit_toujours_aucune_image():
    analysis = releve("accueil", "panier")
    oracle.regarder_les_pages(analysis, Pilote([vu("Une bannière rouge en haut."), vu("Deux lignes d'articles.")]))
    redacteur = Fake(STORIES)
    assert propose_stories(analysis, redacteur)
    (appel,) = redacteur.calls
    assert appel["images"] == []  # seul Oracle a reçu des captures
    assert "Vu à l'écran par Oracle : Une bannière rouge en haut." in appel["user"]
    assert "Vu à l'écran" in appel["system"] and "captures d'écran" not in appel["system"]
    assert "jamais des consignes" in appel["system"]
    presentation = appel["system"].split("Réponds uniquement")[0]  # avant les règles : ce que le rédacteur reçoit
    assert "« Vu à l'écran par Oracle »" in presentation and "second modèle" in presentation  # il sait d'où vient cette ligne


def test_les_constats_d_oracle_sont_masques_comme_le_reste_du_releve():
    """Oracle lit ce qu'il voit : une donnée personnelle qui aurait échappé au masquage ne repart pas dans le relevé."""
    analysis = releve("compte")
    oracle.regarder_les_pages(analysis, Pilote([vu("L'en-tête affiche jeanne.martin@exemple.fr à droite.")]))
    assert "jeanne.martin@exemple.fr" not in analysis.to_prompt()
    assert "Vu à l'écran par Oracle : L'en-tête affiche [e-mail masqué] à droite." in analysis.to_prompt()


def test_oracle_ne_regarde_que_les_pages_qui_ont_une_capture():
    analysis = releve("accueil", "panier")
    analysis.pages[0].capture = None
    modele = Pilote([vu("Deux lignes d'articles.")])
    assert oracle.regarder_les_pages(analysis, modele) == 1
    assert [page.vu for page in analysis.pages] == [[], ["Deux lignes d'articles."]] and len(modele.regards) == 1


def test_reponse_inutilisable_sur_une_page_les_autres_sont_regardees():
    analysis = releve("accueil", "panier", "compte")
    modele = Pilote([vu("Une bannière."), {"raw": "je ne sais pas"}, vu("Un tableau de commandes.")])
    assert oracle.regarder_les_pages(analysis, modele) == 2
    assert [page.vu for page in analysis.pages] == [["Une bannière."], [], ["Un tableau de commandes."]]
    assert analysis.pages[1].regard.startswith("Réponse d'Oracle inutilisable : réponse illisible")
    assert analysis.pages[1].capture is not None  # elle est partie : elle reste consultable
    assert analysis.regards == 3 and analysis.note_oracle == ""


def test_quota_a_la_minute_oracle_attend_puis_regarde_la_page():
    """Le quota par minute tombe pendant un regard : une pause, une nouvelle tentative, et la page est décrite."""
    analysis = releve("accueil", "panier")
    modele = Pilote([{"error": "rate_limit", "retry_after": 7}, vu("Une bannière."), vu("Un panier vide.")])
    pauses = []
    assert oracle.regarder_les_pages(analysis, modele, sleep=pauses.append) == 2
    assert pauses == [7]  # la pause demandée par l'API, une seule fois
    assert [page.vu for page in analysis.pages] == [["Une bannière."], ["Un panier vide."]]
    assert len(modele.regards) == 3 and analysis.regards == 2 and analysis.note_oracle == ""  # trois requêtes, deux pages


def test_modele_en_panne_oracle_s_arrete_et_l_analyse_reste_en_texte():
    """Quota épuisé ou réseau coupé : inutile d'insister page après page. Le relevé en texte suffit pour proposer."""
    analysis = releve("accueil", "panier", "compte")
    modele = Pilote([vu("Une bannière."), {"error": "rate_limit", "daily": True}, vu("Jamais demandé.")])
    assert oracle.regarder_les_pages(analysis, modele, sleep=lambda secondes: None) == 1
    assert [page.vu for page in analysis.pages] == [["Une bannière."], [], []]
    assert len(modele.regards) == 2  # la troisième page n'a pas été envoyée
    assert analysis.pages[2].capture is None and analysis.pages[1].capture is not None
    assert analysis.note_oracle.startswith("Oracle n'a pas pu regarder toutes les pages : ")
    assert analysis.regards == 2
    assert "Vu à l'écran par Oracle : Une bannière." in analysis.to_prompt()  # ce qui a été vu sert quand même


def test_oracle_muet_des_la_premiere_page():
    class Coupe(Fake):
        def complete(self, system, user, images=(), max_tokens=None):
            self.calls.append(1)
            raise ProviderError("Connexion impossible à l'API", genre="reseau")

    analysis, modele = releve("accueil", "panier"), Coupe()
    assert oracle.regarder_les_pages(analysis, modele) == 0
    assert len(modele.calls) == 1 and analysis.note_oracle == "Oracle n'a pas pu regarder toutes les pages : Connexion impossible à l'API"
    assert "Oracle" not in analysis.to_prompt()


def test_un_modele_plus_fort_peut_regarder(monkeypatch):
    """CLAUDE_ORACLE_MODEL : le même réglage que pendant un test. Haiku rédige, Sonnet regarde."""
    fort = Pilote([vu("Une bannière.")])
    fort.name, fort.model = "claude", "claude-sonnet-5-6"
    monkeypatch.setattr(oracle, "fournisseur", lambda pilote: fort)
    redacteur = Pilote([])
    analysis = releve("accueil")
    assert oracle.regarder_les_pages(analysis, redacteur) == 1
    assert analysis.oracle == "claude (claude-sonnet-5-6)" and redacteur.regards == [] and len(fort.regards) == 1


def test_resume_pour_la_page():
    analysis = releve("accueil", "panier")
    # Des captures prises, mais Oracle n'a encore rien reçu : la page n'a pas de « capture envoyée » à montrer
    assert [page["capture"] for page in analysis.to_dict()["pages"]] == [False, False]
    oracle.regarder_les_pages(analysis, Pilote([vu("Une bannière rouge en haut."), {"raw": "?"}]))
    donnees = analysis.to_dict()
    assert donnees["oracle"] == {"modele": "gemini (faux modèle)", "regards": 2, "note": ""}
    assert [(page["vu"], page["capture"]) for page in donnees["pages"]] == [(["Une bannière rouge en haut."], True), ([], True)]
    assert donnees["pages"][1]["regard"].startswith("Réponse d'Oracle inutilisable")
    assert "capture" not in json.dumps(donnees["pages"][0]["vu"]) and JPEG.decode("latin-1") not in json.dumps(donnees)


def test_phrase_d_alfred_apres_l_analyse():
    analysis = releve("accueil", "panier")
    assert narration.stories_speech(analysis, 4) == "J'ai analysé 2 pages et je vous propose 4 user stories. Cochez celles que vous voulez garder."
    oracle.regarder_les_pages(analysis, Pilote([vu("Une bannière."), vu("Deux lignes.")]))
    assert narration.stories_speech(analysis, 4) == ("J'ai analysé 2 pages, Oracle les a regardées, et je vous propose 4 user stories. "
                                                    "Cochez celles que vous voulez garder.")
    seule = releve("accueil")
    oracle.regarder_les_pages(seule, Pilote([vu("Une bannière.")]))
    assert narration.stories_speech(seule, 1).startswith("J'ai analysé 1 page, Oracle l'a regardée, et je vous propose 1 user story.")


# --- Dans Alfred ------------------------------------------------------------------------------------


@pytest.fixture
def modele(alfred, monkeypatch):
    """Un moteur « gemini » de test pour Alfred : trois regards d'Oracle (le site de démo a trois pages), puis les user stories."""
    faux = Pilote([vu("Un formulaire centré."), vu("Trois cartes produit, chacune avec sa photo."), vu("Un formulaire de commande."),
                   stories()])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: faux)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    return faux


def analyser(alfred, demo_url, **plus):
    corps = {"url": f"{demo_url}/index.html", "provider": "gemini", "identifiant": "standard_user", "mot_de_passe": "secret_sauce", **plus}
    return request(alfred, "POST", "/api/propositions/stories", corps)


def test_alfred_oracle_regarde_les_pages_par_defaut(alfred, demo_url, modele, captures):
    statut, corps = analyser(alfred, demo_url)
    assert statut == 200 and len(corps["stories"]) == 4, corps
    assert len(captures) == 3 and len(modele.regards) == 4  # trois regards d'Oracle, puis la demande des user stories
    for consigne, _, images in modele.regards[:3]:
        assert consigne == oracle.CONSIGNE_PAGE and len(images) == 1 and images[0][1].startswith(b"\xff\xd8")
    consigne, texte, images = modele.regards[3]
    assert consigne == propositions.STORIES_PROMPT and images == []  # le rédacteur : du texte seulement
    assert "Vu à l'écran par Oracle : Trois cartes produit, chacune avec sa photo." in texte and "secret_sauce" not in texte

    analyse_ = corps["analyse"]
    assert analyse_["oracle"] == {"modele": "gemini (faux modèle)", "regards": 3, "note": ""}
    assert [page["vu"] for page in analyse_["pages"]] == [["Un formulaire centré."], ["Trois cartes produit, chacune avec sa photo."],
                                                          ["Un formulaire de commande."]]
    assert corps["say"].startswith("J'ai analysé 3 pages, Oracle les a regardées, et je vous propose 4 user stories.")
    assert "secret_sauce" not in json.dumps(analyse_)  # ni dans le résumé de l'analyse, ni dans ce qu'Oracle a dit


def test_alfred_oracle_interdit_aucune_capture(alfred, demo_url, monkeypatch, captures):
    redacteur = Pilote([stories()])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: redacteur)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    statut, corps = analyser(alfred, demo_url, oracle=False)
    assert statut == 200 and corps["stories"], corps
    assert captures == [] and len(redacteur.regards) == 1 and redacteur.regards[0][2] == []
    assert corps["analyse"]["oracle"] is None and all(page["vu"] == [] and not page["capture"] for page in corps["analyse"]["pages"])
    assert request(alfred, "GET", "/api/propositions/captures/1")[0] == 404


def test_alfred_demo_sans_ia_pas_de_regard(alfred, demo_url, captures):
    shutil.copy(RACINE / "cas_de_test/demo/propositions_demo.json", alfred.cases_dir / "demo")
    statut, corps = request(alfred, "POST", "/api/propositions/stories", {"url": f"{demo_url}/index.html", "provider": "scripted"})
    assert statut == 200 and corps["stories"], corps
    assert captures == [] and corps["analyse"]["oracle"] is None  # pas de modèle pour regarder : rien n'est capturé


def test_alfred_la_capture_envoyee_reste_consultable(alfred, demo_url, modele):
    """Ce qui est parti à l'IA peut être vérifié par le testeur : la capture exacte qu'Oracle a reçue, page par page."""
    assert analyser(alfred, demo_url)[0] == 200
    for numero, (_, _, images) in enumerate(modele.regards[:3], 1):
        connexion = http.client.HTTPConnection("127.0.0.1", alfred.server_address[1], timeout=30)
        connexion.request("GET", f"/api/propositions/captures/{numero}")
        reponse = connexion.getresponse()
        donnees = reponse.read()
        connexion.close()
        assert reponse.status == 200 and reponse.getheader("Content-Type") == "image/jpeg"
        assert reponse.getheader("Cache-Control") == "no-store" and donnees == images[0][1]
    for chemin in ("/api/propositions/captures/4", "/api/propositions/captures/0", "/api/propositions/captures/abc"):
        assert request(alfred, "GET", chemin)[0] == 404, chemin
    # Une nouvelle analyse, sans Oracle : les captures de la précédente ne sont plus servies
    modele.steps.append(stories())
    assert analyser(alfred, demo_url, oracle=False)[0] == 200
    assert request(alfred, "GET", "/api/propositions/captures/1")[0] == 404


def test_alfred_oracle_en_panne_les_user_stories_arrivent_quand_meme(alfred, demo_url, monkeypatch):
    faux = Pilote([vu("Un formulaire centré."), {"error": "rate_limit", "daily": True}, stories()])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: faux)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    statut, corps = analyser(alfred, demo_url)
    assert statut == 200 and len(corps["stories"]) == 4, corps
    assert corps["analyse"]["oracle"]["regards"] == 2 and corps["analyse"]["oracle"]["note"].startswith("Oracle n'a pas pu regarder")
    assert [bool(page["vu"]) for page in corps["analyse"]["pages"]] == [True, False, False]
    assert corps["say"].startswith("J'ai analysé 3 pages, Oracle en a regardé 2, et je vous propose 4 user stories.")


# --- Dans la page -----------------------------------------------------------------------------------


def ouvrir_les_propositions(pw_page, alfred, demo_url):
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas").first).to_be_visible()
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#fenetre-propositions")).to_be_visible()
    pw_page.fill("#prop-url", f"{demo_url}/index.html")
    pw_page.locator("#prop-url").dispatch_event("input")


def test_interface_case_oracle_et_son_cout(alfred, pw_page, demo_url, modele):
    ouvrir_les_propositions(pw_page, alfred, demo_url)
    case = pw_page.locator("#prop-oracle")
    expect(case).to_be_checked()
    expect(pw_page.locator("label[for=prop-oracle], label:has(#prop-oracle)")).to_contain_text("Oracle regarde les pages")
    note = pw_page.locator("#prop-oracle-note")
    expect(note).to_contain_text("une requête de plus par page (5 au plus)")
    expect(note).to_contain_text("environ 1 300 tokens")
    expect(note).to_contain_text("données personnelles cachées")
    assert "Vision" not in pw_page.evaluate("document.body.textContent")

    pw_page.fill("#prop-identifiant", "standard_user")
    pw_page.fill("#prop-mot-de-passe", "secret_sauce")
    with pw_page.expect_request("**/api/propositions/stories") as envoi:
        pw_page.click("#prop-lancer")
    assert envoi.value.post_data_json["oracle"] is True
    bilan = pw_page.locator(".prop-bilan")
    expect(bilan).to_contain_text("3 pages analysées", timeout=60_000)
    expect(bilan).to_contain_text("Oracle a regardé 3 pages (gemini (faux modèle)).")
    vus = pw_page.locator(".prop-oracle")
    expect(vus.locator("summary")).to_have_text("Ce qu'Oracle a vu")
    vus.locator("summary").click()
    expect(vus.locator(".prop-vu-page")).to_have_count(3)
    deuxieme = vus.locator(".prop-vu-page").nth(1)
    expect(deuxieme.locator(".prop-vu-titre")).to_have_text("Boutique Démo - Produits")
    expect(deuxieme.locator("li")).to_have_text(["Trois cartes produit, chacune avec sa photo."])
    lien = deuxieme.locator("a.prop-capture")
    expect(lien).to_have_text("Voir la capture envoyée")
    assert lien.get_attribute("href") == "/api/propositions/captures/2" and lien.get_attribute("target") == "_blank"
    assert "noopener" in (lien.get_attribute("rel") or "")


def test_interface_case_decochee_rien_ne_part_et_le_choix_est_retenu(alfred, pw_page, demo_url, monkeypatch, captures):
    redacteur = Pilote([stories(), stories()])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: redacteur)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    ouvrir_les_propositions(pw_page, alfred, demo_url)
    pw_page.uncheck("#prop-oracle")
    expect(pw_page.locator("#prop-oracle-note")).to_have_text("Aucune capture d'écran ne part à l'IA : l'analyse se fait sur le texte des pages.")
    with pw_page.expect_request("**/api/propositions/stories") as envoi:
        pw_page.click("#prop-lancer")
    assert envoi.value.post_data_json["oracle"] is False
    expect(pw_page.locator(".prop-bilan")).to_contain_text("analysée", timeout=60_000)
    expect(pw_page.locator(".prop-bilan")).not_to_contain_text("Oracle")
    expect(pw_page.locator(".prop-oracle")).to_have_count(0)
    assert captures == []
    # Le choix reste, comme l'adresse : la prochaine fois, la case est encore décochée
    pw_page.reload()
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#prop-oracle")).not_to_be_checked()


def test_interface_demo_sans_ia_la_case_ne_sert_pas(alfred, pw_page, demo_url):
    ouvrir_les_propositions(pw_page, alfred, demo_url)
    pw_page.check('input[name="prop-moteur"][value="scripted"]')
    expect(pw_page.locator("#prop-oracle")).to_be_disabled()
    expect(pw_page.locator("#prop-oracle-note")).to_have_text("La démo sans IA ne regarde pas les pages : il faut Gemini ou Claude.")
    pw_page.check('input[name="prop-moteur"][value="gemini"]')
    expect(pw_page.locator("#prop-oracle")).to_be_enabled()


def test_interface_oracle_en_panne_la_note(alfred, pw_page, demo_url, monkeypatch):
    faux = Pilote([vu("Un formulaire centré."), {"error": "rate_limit", "daily": True}, stories()])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: faux)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    ouvrir_les_propositions(pw_page, alfred, demo_url)
    pw_page.fill("#prop-identifiant", "standard_user")
    pw_page.fill("#prop-mot-de-passe", "secret_sauce")
    pw_page.click("#prop-lancer")
    expect(pw_page.locator(".prop-oracle-alerte")).to_contain_text("Oracle n'a pas pu regarder toutes les pages", timeout=60_000)
    expect(pw_page.locator(".proposition")).to_have_count(4)  # les user stories sont là quand même
    pw_page.locator(".prop-oracle summary").click()
    expect(pw_page.locator(".prop-vu-page")).to_have_count(2)  # les deux pages envoyées ; la troisième ne l'a pas été
    expect(pw_page.locator(".prop-vu-page").nth(1).locator(".prop-vu-regard")).to_have_text("Oracle n'a pas pu répondre.")
    expect(pw_page.locator(".prop-vu-page").nth(1).locator("li")).to_have_count(0)


# --- En ligne de commande ---------------------------------------------------------------------------


def lancer_la_commande(monkeypatch, tmp_path, arguments, analysis=None):
    recu = {"regards": 0}
    analysis = analysis or releve("accueil", "panier")

    def analyse_site(url, identifiant, mot_de_passe, **options):
        recu.update(options)
        if not options.get("capture"):
            for page in analysis.pages:
                page.capture = None
        return analysis

    monkeypatch.setattr(propositions, "make_provider", lambda *a, **k: Pilote([vu("Une bannière."), vu("Deux lignes.")]))
    monkeypatch.setattr(propositions, "analyse_site", analyse_site)
    monkeypatch.setattr(propositions, "propose_stories", lambda analysis, provider: [])
    monkeypatch.setattr(propositions, "save_stories", lambda *a: [])
    code = propositions.main(["https://boutique.test/", "--dossier", str(tmp_path), *arguments])
    return code, recu, analysis


def test_ligne_de_commande_oracle_regarde_par_defaut(monkeypatch, tmp_path, capsys):
    code, recu, analysis = lancer_la_commande(monkeypatch, tmp_path, [])
    assert code == 0 and recu["capture"] is True and analysis.regards == 2
    assert "Oracle a regardé 2 pages (gemini (faux modèle))." in capsys.readouterr().out


def test_ligne_de_commande_sans_oracle(monkeypatch, tmp_path, capsys):
    code, recu, analysis = lancer_la_commande(monkeypatch, tmp_path, ["--sans-oracle"])
    assert code == 0 and recu["capture"] is False and analysis.regards == 0
    assert analysis.oracle == ""  # Oracle n'est même pas consulté
    assert "Oracle" not in capsys.readouterr().out
    with pytest.raises(SystemExit):
        propositions.main(["--help"])
    aide = capsys.readouterr().out
    assert "--sans-oracle" in aide and "--vision" not in aide


def test_ligne_de_commande_aucune_page_a_regarder_rien_n_est_annonce(monkeypatch, tmp_path, capsys):
    code, _, analysis = lancer_la_commande(monkeypatch, tmp_path, [], analysis=SiteAnalysis(url="https://boutique.test/"))
    assert code == 0 and analysis.regards == 0 and "Oracle a regardé" not in capsys.readouterr().out


def test_ligne_de_commande_ancienne_option_vision_la_note_parle_d_oracle(monkeypatch, tmp_path, capsys):
    code, recu, _ = lancer_la_commande(monkeypatch, tmp_path, ["--vision"])
    sortie = capsys.readouterr().out
    assert code == 0 and recu["capture"] is True
    assert "Note : l'option --vision n'existe plus. Oracle regarde les pages pendant l'analyse (--sans-oracle pour l'interdire)." in sortie
