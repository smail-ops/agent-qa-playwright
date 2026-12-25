"""Alfred : narration, serveur local (API, flux en direct, sécurité) et interface web."""

import http.client
import json
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect

from agent.actions import Action
from agent.browser import Element
from agent.providers import ScriptedProvider
from alfred import maitre, narration
from alfred import server as alfred_server
from alfred.server import AlfredServer

DEMO_DIR = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"


def element(tag="input", type_=None, text="", **attrs):
    return Element(ref=1, tag=tag, type=type_, text=text, attrs=attrs, selector="#x")


# --- Narration ---------------------------------------------------------------------


def test_noms_des_elements():
    assert narration.element_name(element(placeholder="Username")) == "le champ « Username »"
    assert narration.element_name(element("input", "submit", text="Login")) == "le bouton « Login »"
    assert narration.element_name(element("a", text="Panier")) == "le lien « Panier »"
    assert narration.element_name(element("select", name="sort")) == "la liste « sort »"
    # Le texte du <label> associé l'emporte : c'est le nom que lit l'utilisateur
    q = narration.q
    assert narration.element_name(element(placeholder="ex. Jean", label="Prénom")) == f"le champ {q('Prénom')}"
    assert narration.element_name(element("input", "checkbox", label="Conditions de vente")) == f"la case {q('Conditions de vente')}"
    assert narration.element_name(element("input", "radio", label="Point relais")) == f"l'option {q('Point relais')}"


def test_verifications_racontees():
    """Ordre, nombre, valeur et état : libellé du journal et phrase dite, accordés au féminin si besoin."""
    q = narration.q
    ordre = Action("check_order", {"texts": ["Lampe", "Sac"]})
    assert narration.action_label(ordre) == f"Vérification de l'ordre : {q('Lampe')}, puis {q('Sac')}"
    assert narration.action_speech(ordre) == f"Je vérifie que {q('Lampe')} apparaît avant {q('Sac')}."
    compte = Action("check_count", {"text": "Retirer", "count": 1})
    assert narration.action_speech(compte) == f"Je vérifie que {q('Retirer')} apparaît une fois."
    assert narration.action_label(Action("check_count", {"text": "Erreur", "count": 0})) == f"Vérification : {q('Erreur')} n'apparaît pas"
    case = element("input", "checkbox", label="CGV")
    etat = Action("check_state", {"ref": 1, "state": "checked"})
    assert narration.action_speech(etat, case) == f"Je vérifie que la case {q('CGV')} est cochée."
    bouton = element("button", text="Continuer")
    grise = Action("check_state", {"ref": 1, "state": "disabled"})
    assert narration.action_label(grise, bouton) == f"Vérification : le bouton {q('Continuer')} est grisé"
    liste = element("select", name="tri")
    assert narration.action_label(Action("check_value", {"ref": 1, "value": "Prix"}), liste) == f"Vérification : la liste {q('tri')} indique {q('Prix')}"
    secret = element("input", "password", placeholder="Password")
    valeur = Action("check_value", {"ref": 1, "value": "secret_sauce"})
    assert "secret_sauce" not in narration.action_label(valeur, secret) + narration.action_speech(valeur, secret)


def test_le_mot_de_passe_reste_secret():
    champ = element("input", "password", placeholder="Password")
    action = Action("fill", {"ref": 1, "text": "secret_sauce"})
    assert "secret_sauce" not in narration.action_label(action, champ)
    assert narration.action_speech(action, champ) == "Je saisis le mot de passe."


def test_libelles_des_verifications():
    assert narration.action_label(Action("check_text", {"text": "Products"})) == "Vérification : « Products » s'affiche"
    negative = Action("check_url", {"contains": "inventory", "absent": True})
    assert narration.action_label(negative) == "Vérification : l'URL ne contient pas « inventory »"


def test_attente_fenetre_et_nouveaux_elements_racontes():
    """Attente, réponse prévue à une fenêtre JavaScript, motif, zone de texte riche, liste « maison » et icône."""
    from agent.browser import ActionResult
    from agent.runner import Step

    q = narration.q
    attente = Action("wait", {"seconds": 15, "text": "Data loaded"})
    assert narration.action_label(attente) == f"Attente de {q('Data loaded')}, 15 s au plus"
    assert narration.action_speech(attente) == f"J'attends que {q('Data loaded')} s'affiche."
    assert narration.action_label(Action("wait", {"seconds": 3})) == "Pause de 3 s"
    refus = Action("dialog", {"accept": False})
    assert narration.action_label(refus) == "Réponse prévue à la prochaine fenêtre : Annuler"
    assert narration.action_speech(refus) == "À la prochaine fenêtre, je répondrai Annuler."
    motif = Action("check_value", {"ref": 1, "value": "^PROMO-", "regex": True})
    assert narration.action_label(motif, element(aria="Code promo")) == f"Vérification : le champ {q('Code promo')} suit le motif {q('^PROMO-')}"
    assert narration.element_name(element("body", text="Votre note", editable=True, aria="Note")) == f"la zone de texte {q('Note')}"
    assert narration.element_name(element("div", text="-- Select --", field=True, label="User Role")) == f"le champ {q('User Role')}"
    assert narration.element_name(element("div", text="ESS", role="option")) == f"l'option {q('ESS')}"
    assert narration.element_name(element("button", text="⚙", aria="Générer un code")) == f"le bouton {q('Générer un code')}"
    message = "Confirmer l'envoi ?"
    fenetre = {"type": "confirm", "message": message, "accepted": True, "text": None}
    clic = Step(2, Action("click", {"ref": 1}), ActionResult(True, "Clic", dialog=fenetre))
    assert narration.step_speech(clic) == f"Une fenêtre affichait {q(message)}. J'ai répondu OK."


# --- Serveur -------------------------------------------------------------------------


@pytest.fixture
def alfred(tmp_path, demo_url, monkeypatch):
    """Alfred avec un dossier de cas de test : la démo pointe vers le site de démo des tests."""
    monkeypatch.delenv("ALFRED_MAITRE", raising=False)  # chaque test commence sans maître enregistré
    cases = tmp_path / "cas_de_test"
    (cases / "demo").mkdir(parents=True)
    text = (DEMO_DIR / "CT-00_demo_locale.md").read_text(encoding="utf-8")
    (cases / "demo" / "CT-00_demo_locale.md").write_text(text.replace("http://localhost:8000", demo_url), encoding="utf-8")
    shutil.copy(DEMO_DIR / "scenario_CT-00.json", cases / "demo")
    (cases / "CT-01_autre.md").write_text(f"# CT-01 Autre cas\nURL : {demo_url}/index.html\n", encoding="utf-8")
    # CT-05 : la démo, avec une erreur de quota simulée au premier appel du modèle
    (cases / "demo" / "CT-05_quota.md").write_text(f"# CT-05 Quota atteint\nURL : {demo_url}/index.html\n", encoding="utf-8")
    (cases / "demo" / "scenario_CT-05.json").write_text(json.dumps([
        {"error": "rate_limit", "retry_after": 2},
        {"action": "check_url", "args": {"contains": "index"}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Reprise après la pause"}},
    ]), encoding="utf-8")
    server = AlfredServer(("127.0.0.1", 0), cases, tmp_path / "rapports", env_path=tmp_path / ".env")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def request(server, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    sent = {"Content-Type": "application/json"} if body is not None else {}
    sent.update(headers or {})
    connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=sent)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    kind = response.getheader("Content-Type", "")
    return response.status, json.loads(data) if kind.startswith("application/json") else data


def politique(server, path):
    """L'en-tête Content-Security-Policy d'une page servie par Alfred."""
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    connection.request("GET", path)
    response = connection.getresponse()
    response.read()
    connection.close()
    return response.getheader("Content-Security-Policy", "")


def read_events(server, mission_id, until=("done", "fault"), on_event=None):
    """Lit le flux Server-Sent Events d'une mission jusqu'au verdict."""
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    connection.request("GET", f"/api/missions/{mission_id}/events")
    response = connection.getresponse()
    assert response.getheader("Content-Type").startswith("text/event-stream")
    events, kind = [], None
    for raw in response:
        line = raw.decode().rstrip("\n")
        if line.startswith("event: "):
            kind = line[len("event: "):]
        elif line.startswith("data: "):
            event = json.loads(line[len("data: "):])
            assert event["type"] == kind
            events.append(event)
            if on_event:
                on_event(event)
            if kind in until:
                break
    connection.close()
    return events


def test_liste_des_cas(alfred):
    status, data = request(alfred, "GET", "/api/cases")
    assert status == 200
    assert [(c["code"], c["demo"]) for c in data["cases"]] == [("CT-00", True), ("CT-01", False), ("CT-05", True)]
    assert data["cases"][0]["id"] == "demo/CT-00_demo_locale.md"


def test_les_fichiers_de_la_page(alfred):
    """La page charge ses feuilles de style et ses modules ; rien d'autre du disque n'est servi."""
    def lire(chemin):
        connexion = http.client.HTTPConnection("127.0.0.1", alfred.server_port, timeout=10)
        connexion.request("GET", chemin)
        reponse = connexion.getresponse()
        return reponse.status, reponse.getheader("Content-Type"), reponse.read().decode("utf-8", "replace"), reponse

    _, _, page, reponse = lire("/")
    assert "script-src 'self';" in reponse.getheader("Content-Security-Policy")  # aucun script écrit dans la page
    assert "<style" not in page and "<script>" not in page
    a_lire, vus = re.findall(r'(?:href|src)="(/(?:css|js)/[^"]+)"', page), set()
    while a_lire:  # la page, puis les modules que chaque module importe
        chemin = a_lire.pop()
        if chemin in vus:
            continue
        vus.add(chemin)
        status, genre, texte, _ = lire(chemin)
        assert status == 200 and genre.startswith("text/javascript" if chemin.endswith(".js") else "text/css"), chemin
        a_lire += [f"/js/{nom}" for nom in re.findall(r'from "\./([a-z]+\.js)"', texte)]
    dossier = Path(alfred_server.__file__).parent / "static"
    assert vus == {f"/{f.parent.name}/{f.name}" for genre in ("css", "js") for f in (dossier / genre).iterdir()}  # aucun fichier oublié
    for chemin in ("/js/absent.js", "/js/../../server.py", "/js/%2e%2e/index.html", "/css/", "/js/alfred.js.map", "/server.py"):
        assert lire(chemin)[0] == 404, chemin


@pytest.mark.parametrize("erreur, bruit", [(ConnectionAbortedError, False), (ConnectionResetError, False), (BrokenPipeError, False), (KeyError, True)])
def test_page_fermee_pendant_une_reponse(alfred, monkeypatch, capsys, erreur, bruit):
    """La page se ferme pendant qu'Alfred lui répond (WinError 10053 sous Windows) : rien à signaler dans le terminal."""
    def coupe(self, status, payload):
        raise erreur("connexion abandonnée")
    monkeypatch.setattr(alfred_server.AlfredHandler, "_json", coupe)
    with pytest.raises((http.client.HTTPException, OSError)):
        request(alfred, "GET", "/api/status")
    for _ in range(20):  # la trace, s'il y en a une, est écrite par le fil du serveur
        sortie = capsys.readouterr().err
        if sortie or not bruit:
            break
        time.sleep(0.05)
    assert ("Traceback" in sortie) is bruit  # une vraie erreur, elle, reste visible


def test_les_cles_ne_sortent_pas(alfred, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "cle-secrete-de-test")
    status, data = request(alfred, "GET", "/api/status")
    assert status == 200 and data["providers"]["gemini"]["ready"] is True
    assert "cle-secrete-de-test" not in json.dumps(data)


def test_mission_complete_en_direct(alfred):
    status, data = request(alfred, "POST", "/api/missions", {"case": "demo/CT-00_demo_locale.md", "provider": "scripted"})
    assert status == 201, data
    events = read_events(alfred, data["id"])

    assert events[0]["type"] == "start" and events[-1]["type"] == "done"
    assert [e["id"] for e in events] == list(range(len(events)))
    steps = [e for e in events if e["type"] == "step"]
    assert [s["number"] for s in steps] == list(range(1, 9))
    assert [s["check"] for s in steps].count(True) == 3
    assert "secret_sauce" not in json.dumps(events)  # le mot de passe n'est jamais diffusé
    phases = [e["phase"] for e in events if e["type"] == "phase"]
    assert phases[:4] == ["act", "observe", "think", "act"]

    done = events[-1]
    assert done["status"] == "PASS" and done["stopped"] is False
    status, robot = request(alfred, "GET", done["files"]["robot"])
    assert status == 200 and "La page a pour titre    Produits" in robot.decode()  # le cas dit « La page « Produits » »
    status, feature = request(alfred, "GET", done["files"]["gherkin"])
    assert status == 200 and feature.decode().startswith("# language: fr\n")
    status, bdd = request(alfred, "GET", done["files"]["robot_bdd"])
    assert status == 200 and "Alors la page affiche" in bdd.decode()
    status, image = request(alfred, "GET", steps[1]["screenshot"])
    assert status == 200 and image.startswith(b"\x89PNG")


def test_site_a_tester(alfred, demo_url):
    """Le même cas sur une autre adresse : le fichier du cas ne change pas."""
    autre = f"{demo_url}/index.html?env=recette"
    corps = {"case": "demo/CT-00_demo_locale.md", "provider": "scripted", "url": autre}
    status, data = request(alfred, "POST", "/api/missions", corps)
    assert status == 201, data
    events = read_events(alfred, data["id"])
    assert events[0]["url"] == autre
    first_step = next(e for e in events if e["type"] == "step")
    assert first_step["label"] == f"Ouverture de {autre}"
    assert events[-1]["status"] == "PASS"
    assert "env=recette" not in (alfred.cases_dir / "demo" / "CT-00_demo_locale.md").read_text(encoding="utf-8")

def test_une_seule_mission_a_la_fois_et_arret(alfred):
    corps = {"case": "demo/CT-00_demo_locale.md", "provider": "scripted", "pause": 5}
    status, data = request(alfred, "POST", "/api/missions", corps)
    assert status == 201
    assert request(alfred, "POST", "/api/missions", corps)[0] == 409

    def stop_after_first_step(event):
        if event["type"] == "step" and event["number"] == 2:
            assert request(alfred, "POST", f"/api/missions/{data['id']}/stop", {})[0] == 202

    done = read_events(alfred, data["id"], on_event=stop_after_first_step)[-1]
    assert done["status"] == "BLOQUE" and done["stopped"] is True
    assert done["say"].startswith("Mission arrêtée")


def test_reprise_apres_rechargement(alfred):
    """Un flux rouvert après la fin renvoie tout ; avec Last-Event-ID final, il répond 204 (fin du flux)."""
    data = request(alfred, "POST", "/api/missions", {"case": "demo/CT-00_demo_locale.md", "provider": "scripted"})[1]
    events = read_events(alfred, data["id"])
    assert read_events(alfred, data["id"]) == events
    status, _ = request(alfred, "GET", f"/api/missions/{data['id']}/events", headers={"Last-Event-ID": str(events[-1]["id"])})
    assert status == 204


@pytest.mark.parametrize(
    "corps, message",
    [
        ({"case": "../../etc/passwd", "provider": "scripted"}, "introuvable"),
        ({"case": "CT-01_autre.md", "provider": "scripted"}, "scénario"),
        ({"markdown": "# CT-09 Sans URL", "provider": "scripted"}, "URL introuvable"),
        ({"case": "CT-01_autre.md", "provider": "gemini"}, "GEMINI_API_KEY"),
        ({"case": "CT-01_autre.md", "provider": "inconnu"}, "Moteur inconnu"),
        ({}, "Choisissez"),
        ({"case": "demo/CT-00_demo_locale.md", "provider": "scripted", "url": "ftp://serveur"}, "http:// ou https://"),
    ],
)
def test_demandes_refusees(alfred, monkeypatch, corps, message):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    status, data = request(alfred, "POST", "/api/missions", corps)
    assert status == 400 and message in data["error"]


def test_protections(alfred):
    assert request(alfred, "GET", "/api/cases", headers={"Host": "pirate.example:80"})[0] == 403  # DNS rebinding
    corps = {"case": "demo/CT-00_demo_locale.md", "provider": "scripted"}
    assert request(alfred, "POST", "/api/missions", corps, headers={"Origin": "https://pirate.example"})[0] == 403
    assert request(alfred, "POST", "/api/missions", corps, headers={"Content-Type": "text/plain"})[0] == 415
    data = request(alfred, "POST", "/api/missions", corps)[1]
    read_events(alfred, data["id"])
    for chemin in ("../../../../etc/passwd", "%2e%2e/%2e%2e/rapport.md", "captures/../../autre/rapport.md"):
        assert request(alfred, "GET", f"/missions/{data['id']}/{chemin}")[0] == 404
    assert request(alfred, "GET", "/missions/inconnue/rapport.md")[0] == 404


def test_enregistrer_un_cas(alfred):
    texte = "# CT-12 Tri des produits\nURL : https://www.saucedemo.com/\n\n## Étapes\n1. Trier par prix\n"
    status, data = request(alfred, "POST", "/api/cases", {"markdown": texte})
    assert status == 201 and data["id"] == "CT-12_tri_des_produits.md"
    assert (alfred.cases_dir / data["id"]).read_text(encoding="utf-8") == texte
    assert request(alfred, "POST", "/api/cases", {"markdown": texte})[0] == 409
    codes = [c["code"] for c in request(alfred, "GET", "/api/cases")[1]["cases"]]
    assert codes == ["CT-00", "CT-01", "CT-05", "CT-12"]


# --- Interface -----------------------------------------------------------------------


def _ecran_au_depart(pw_page, phrase):
    """Plus rien de la mission précédente : cadran au repos, journal vide, grande mise en page du départ."""
    expect(pw_page.locator("#voix")).to_have_text(phrase)
    expect(pw_page.locator("#cadran-mot")).to_have_text("PRÊT")
    expect(pw_page.locator("#cadran-compteur")).to_have_text("0 / 20")
    expect(pw_page.locator("#verdict")).to_be_hidden()
    expect(pw_page.locator(".etape")).to_have_count(0)
    expect(pw_page.locator("#vue")).to_be_hidden()
    expect(pw_page.locator("#journal-vide")).to_be_visible()
    expect(pw_page.locator("#chrono")).to_have_text("")
    assert pw_page.locator("body").get_attribute("data-etat") == "pret"
    assert "en-mission" not in (pw_page.locator("body").get_attribute("class") or "")
    assert pw_page.evaluate("[...document.querySelectorAll('#cases path')].every((c) => c.getAttribute('class') === 'case')")
    assert pw_page.evaluate("window.Alfred.etat.fichiers") == {}


def test_interface_l_ecran_suit_le_cas_choisi(alfred, pw_page):
    """Après une mission, un clic sur un autre cas ne laisse pas à l'écran le résultat du cas d'avant."""
    pw_page.goto(alfred.url)
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    expect(pw_page.locator("#cadran-mot")).to_have_text("RÉUSSI")
    assert "en-mission" in pw_page.locator("body").get_attribute("class")
    # Ce qui restait de la mission et de la conversation : la phrase tapée, les sources citées, la voix en train de parler
    pw_page.evaluate("""() => {
      Object.assign(document.getElementById('vous'), { hidden: false, textContent: 'Vous : « bonjour »' });
      document.getElementById('sources').hidden = false;
      speechSynthesis.cancel = () => { window.voixCoupee = true; };
    }""")

    pw_page.click('.carte-cas:has-text("CT-01")')
    _ecran_au_depart(pw_page, "CT-01 Autre cas. Je suis prêt.")
    assert pw_page.evaluate("[document.getElementById('vous').hidden, document.getElementById('sources').hidden]") == [True, True]
    assert pw_page.evaluate("window.voixCoupee") is True  # Alfred ne continue pas à lire le verdict du cas d'avant
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("CT-01")
    expect(pw_page.locator("#detail h3")).to_have_text("CT-01 Autre cas")


def test_interface_bouton_accueil(alfred, pw_page):
    """Le bouton Accueil ramène l'écran du départ. Pendant une mission, il attend : on arrête d'abord la mission."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator("#voix")).to_contain_text("Alfred, votre assistant de test")  # la page a fini de démarrer
    salutation = pw_page.evaluate("window.Alfred.etat.statut.salutation")
    expect(pw_page.locator("#bouton-accueil")).to_be_enabled()
    pw_page.fill("#option-pause", "2")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".etape").first).to_be_visible(timeout=30_000)
    expect(pw_page.locator("#bouton-accueil")).to_be_disabled()
    # Même forcé, le retour à l'accueil n'efface pas une mission en cours
    pw_page.evaluate("() => { const b = document.getElementById('bouton-accueil'); b.disabled = false; b.click(); }")
    assert "en-mission" in pw_page.locator("body").get_attribute("class")
    assert pw_page.locator(".etape").count() >= 1 and pw_page.locator("#journal-vide").is_hidden()
    pw_page.click("#bouton-arret")
    expect(pw_page.locator(".verdict-mot")).to_be_visible(timeout=30_000)
    expect(pw_page.locator("#bouton-accueil")).to_be_enabled()

    assert pw_page.evaluate("window.Alfred.etat.dossier").endswith("_ct_00_demo_locale_connexion_et_panier")
    pw_page.click("#bouton-accueil")
    _ecran_au_depart(pw_page, salutation)
    assert pw_page.evaluate("[window.Alfred.etat.dossier, Object.keys(window.Alfred.etat.fichiers).length]") == ["", 0]
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("CT-00")  # le cas choisi reste choisi
    expect(pw_page.locator("#bouton-lancer")).to_be_enabled()


def _adresses_proposees(pw_page) -> list:
    return pw_page.evaluate("[...document.querySelectorAll('#adresses-connues option')].map((o) => o.value)")


def test_interface_adresses_proposees_sous_chaque_champ(alfred, pw_page, demo_url):
    """Les adresses déjà lancées sont proposées sous les champs d'adresse, les plus récentes d'abord."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    # Dès le départ : les sites des cas de test
    assert _adresses_proposees(pw_page) == [f"{demo_url}/index.html"]
    for champ in ("smoke-url", "audit-url", "tension-url", "prop-url", "url-mission"):
        assert pw_page.locator(f"#{champ}").get_attribute("list") == "adresses-connues", champ

    # Une mission lancée sur une autre adresse : elle est retenue, sans ses paramètres (un jeton peut s'y trouver)
    pw_page.fill("#url-mission", f"{demo_url}/index.html?jeton=abc123#haut")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    assert pw_page.evaluate("window.Alfred.Adresses.lire()") == [f"{demo_url}/index.html"]
    assert _adresses_proposees(pw_page) == [f"{demo_url}/index.html"]  # une seule fois, même si c'est aussi le site d'un cas
    assert "jeton" not in pw_page.evaluate("JSON.stringify(localStorage)")

    # Le test de tension retient aussi son adresse ; la plus récente passe devant
    pw_page.click("#bouton-tension")
    pw_page.fill("#tension-url", f"{demo_url}/catalogue.html")
    pw_page.click("#tension-lancer")
    expect(pw_page.locator("#tension-arreter")).to_be_visible(timeout=10_000)
    assert _adresses_proposees(pw_page) == [f"{demo_url}/catalogue.html", f"{demo_url}/index.html"]
    pw_page.click("#tension-arreter")

    # La liste survit au rechargement de la page : elle est gardée par le navigateur de cet ordinateur
    pw_page.reload()
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    assert _adresses_proposees(pw_page) == [f"{demo_url}/catalogue.html", f"{demo_url}/index.html"]


def test_interface_adresses_nettoyees_bornees_et_oubliees(alfred, pw_page, demo_url):
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    retenir = "(adresses) => { for (const a of adresses) window.Alfred.Adresses.retenir(a); return window.Alfred.Adresses.lire(); }"
    # Ni identifiants, ni paramètres, ni ancre ; rien qui ne soit une adresse http(s)
    assert pw_page.evaluate(retenir, ["https://moi:secret@site.test/compte?jeton=1#bas", "javascript:alert(1)", "pas une adresse",
                                      "ftp://site.test/", "  https://autre.test  "]) == ["https://autre.test/", "https://site.test/compte"]
    # Une adresse relancée remonte en tête, sans doublon
    assert pw_page.evaluate(retenir, ["https://site.test/compte?x=2"]) == ["https://site.test/compte", "https://autre.test/"]
    # Pas plus de 30 adresses : les plus anciennes sortent
    retenues = pw_page.evaluate(retenir, [f"https://site{n}.test/" for n in range(40)])
    assert len(retenues) == 30 and retenues[0] == "https://site39.test/" and "https://autre.test/" not in retenues

    # Réglages : tout oublier. Il ne reste que les sites des cas de test
    pw_page.click("#bouton-reglages")
    pw_page.click("#reglage-oublier-adresses")
    expect(pw_page.locator("#reglage-adresses-message")).to_have_text("Adresses oubliées.")
    assert pw_page.evaluate("window.Alfred.Adresses.lire()") == []
    assert _adresses_proposees(pw_page) == [f"{demo_url}/index.html"]


def test_interface_lire_le_rapport_affiche_la_page_dans_alfred(alfred, pw_page):
    """« Lire le rapport » montre la page mise en forme dans la fenêtre d'Alfred : plus jamais le Markdown brut.

    Vu le 24/12/2026 : quand l'onglet ne s'ouvrait pas (commande vocale, bloqueur de fenêtres), la fenêtre retombait sur le texte brut.
    """
    pw_page.goto(alfred.url)
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    pw_page.evaluate("() => { window.open = () => null; }")  # un navigateur qui refuse tout nouvel onglet
    pw_page.click('.bouton-fichier:has-text("Lire le rapport")')
    expect(pw_page.locator("#fenetre-fichier")).to_be_visible()
    expect(pw_page.locator("#fichier-titre")).to_have_text("Rapport de la mission")
    expect(pw_page.locator("#fichier-contenu")).to_be_hidden()  # pas de texte brut
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copier le texte")  # le Markdown du rapport, pour un ticket ou un mail
    rapport = pw_page.frame_locator("#fichier-page")
    expect(rapport.locator("h1")).to_have_text("Rapport de mission : CT-00 Démo locale : connexion et panier")
    expect(rapport.locator(".verdict")).to_have_text("Réussi")
    expect(rapport.locator(".etapes li")).to_have_count(8)
    # Les captures s'affichent dans la fenêtre, qui occupe l'essentiel de l'écran
    rapport.locator(".etapes img").first.scroll_into_view_if_needed()
    expect(rapport.locator(".etapes img").first).to_have_js_property("complete", True)
    assert rapport.locator(".etapes img").first.evaluate("image => image.naturalWidth") > 0
    largeur, hauteur = pw_page.evaluate("() => { const r = document.getElementById('fichier-page').getBoundingClientRect(); "
                                         "return [r.width / innerWidth, r.height / innerHeight]; }")
    assert largeur > 0.7 and hauteur > 0.6
    # Le lien mène à la même page, en grand, dans un onglet : un vrai lien, qu'aucun bloqueur n'arrête
    lien = pw_page.locator("#fichier-onglet")
    expect(lien).to_have_text("Ouvrir en grand")
    assert lien.get_attribute("href") == pw_page.evaluate("window.Alfred.etat.fichiers.rapport_html")
    assert (lien.get_attribute("target"), lien.get_attribute("rel")) == ("_blank", "noopener")
    # Dans la page, un lien (ici une capture) s'ouvre dans un onglet : la fenêtre garde le rapport
    with pw_page.expect_popup() as ouverture:
        rapport.locator(".etapes a").first.click()
    assert ouverture.value.url.endswith("/captures/etape-01.png")
    ouverture.value.close()
    expect(rapport.locator("h1")).to_have_text("Rapport de mission : CT-00 Démo locale : connexion et panier")

    # Un fichier texte s'affiche ensuite comme avant : la fenêtre ne garde rien du rapport
    pw_page.click("#fichier-fermer")
    expect(pw_page.locator("#fichier-page")).not_to_have_attribute("src", re.compile(".*"))  # vidé à la fermeture
    pw_page.click('.bouton-fichier:has-text("Test pytest")')
    expect(pw_page.locator("#fichier-contenu")).to_contain_text("def test_")
    expect(pw_page.locator("#fichier-page")).to_be_hidden()
    expect(pw_page.locator("#fichier-onglet")).to_be_hidden()
    expect(pw_page.locator("#fichier-copier")).to_be_visible()
    # Le rapport d'une exécution passée, qu'Alfred retrouve par sa page (« ouvre le rapport de CT-00 »). La fenêtre est
    # fermée puis rouverte dans le même instant : le signal de fermeture, qui arrive après, ne doit pas vider le rapport
    pw_page.evaluate("""() => { document.getElementById("fenetre-fichier").close();
      window.Alfred.executerAction({ type: "ouvrir", fichier: "rapport",
        url: window.Alfred.etat.fichiers.rapport_html, titre: "CT-00 Démo locale" }); }""")
    expect(pw_page.locator("#fichier-titre")).to_have_text("Rapport de la mission : CT-00 Démo locale")
    expect(pw_page.frame_locator("#fichier-page").locator("h1")).to_contain_text("Rapport de mission : CT-00")
    # Une exécution d'avant la page du rapport n'a que son texte
    pw_page.click("#fichier-fermer")
    pw_page.evaluate("() => { delete window.Alfred.etat.fichiers.rapport_html; }")
    pw_page.click('.bouton-fichier:has-text("Lire le rapport")')
    expect(pw_page.locator("#fichier-contenu")).to_contain_text("# Rapport : CT-00 Démo locale : connexion et panier")
    expect(pw_page.locator("#fichier-page")).to_be_hidden()


def test_interface_page_rechargee_quand_alfred_a_redemarre(alfred, pw_page):
    """Un onglet resté ouvert pendant une mise à jour garde ses anciens scripts : il se recharge dès qu'il voit qu'Alfred a redémarré."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    signaler = "() => { window.avantRedemarrage = true; document.dispatchEvent(new Event('visibilitychange')); }"
    with pw_page.expect_response("**/api/presence"):
        pw_page.evaluate(signaler)
    pw_page.wait_for_timeout(200)
    assert pw_page.evaluate("window.avantRedemarrage") is True  # le même Alfred : la page reste

    alfred.depart = "un autre démarrage"
    pw_page.evaluate(signaler)
    pw_page.wait_for_function("() => window.avantRedemarrage === undefined && document.querySelectorAll('.carte-cas').length === 3")
    assert pw_page.evaluate("window.Alfred.etat.statut.depart") == "un autre démarrage"

    # Une fenêtre est ouverte (un cas en cours de rédaction, un réglage) : pas de rechargement, Alfred prévient
    alfred.depart = "encore un autre"
    pw_page.click("#bouton-reglages")
    with pw_page.expect_response("**/api/presence"):
        pw_page.evaluate(signaler)
    expect(pw_page.locator("#voix")).to_have_text("Alfred a redémarré : rechargez cette page (touche F5) pour retrouver sa dernière version.")
    assert pw_page.evaluate("window.avantRedemarrage") is True


def test_rapport_d_une_mission_servi_avec_ses_captures(alfred):
    """La page du rapport, d'une mission en cours comme d'une exécution passée, avec ses captures. Rien d'autre en HTML."""
    status, data = request(alfred, "POST", "/api/missions", {"case": "demo/CT-00_demo_locale.md", "provider": "scripted", "pause": 0})
    assert status == 201, data
    events = read_events(alfred, data["id"])
    fichiers = next(e for e in events if e["type"] == "done")["files"]
    assert fichiers["rapport_html"].endswith("/rapport.html") and fichiers["rapport"].endswith("/rapport.md")
    status, page = request(alfred, "GET", fichiers["rapport_html"])
    assert status == 200 and b"<h1>Rapport de mission : CT-00" in page and b"<script" not in page
    # Seule la page du rapport peut s'afficher dans un cadre, et seulement dans Alfred lui-même
    assert "frame-ancestors 'self'" in politique(alfred, fichiers["rapport_html"])
    assert "frame-ancestors 'none'" in politique(alfred, "/") and "script-src 'self'" in politique(alfred, fichiers["rapport_html"])
    dossier = fichiers["rapport_html"].split("/")[2]
    execution = next(alfred.missions.reports_dir.glob("*_ct_00_*"))
    assert request(alfred, "GET", f"/rapports/{execution.name}/rapport.html")[0] == 200
    status, capture = request(alfred, "GET", f"/rapports/{execution.name}/captures/etape-01.png")
    assert status == 200 and capture.startswith(b"\x89PNG")
    # Un autre fichier HTML posé dans le dossier (un fichier joint par un test, par exemple) n'est pas servi
    (execution / "piece.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    assert request(alfred, "GET", f"/missions/{dossier}/piece.html")[0] == 404
    assert request(alfred, "GET", f"/rapports/{execution.name}/piece.html")[0] == 404
    for chemin in ("captures/../../../.env", "captures/%2e%2e/rapport.md", "autre/etape-01.png"):
        assert request(alfred, "GET", f"/rapports/{execution.name}/{chemin}")[0] == 404, chemin


def test_interface_mission_de_demo(alfred, pw_page):
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred.url)

    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("CT-00")
    expect(pw_page.locator('input[name="moteur"][value="scripted"]')).to_be_checked()
    expect(pw_page.locator("#voix")).to_contain_text("Alfred, votre assistant de test")

    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    expect(pw_page.locator(".etape")).to_have_count(8)
    expect(pw_page.locator('.etape[data-type="verifie"]')).to_have_count(3)
    expect(pw_page.locator("#cadran-mot")).to_have_text("RÉUSSI")
    assert pw_page.locator("#vue-image").get_attribute("src").endswith("captures/etape-08.png")
    assert pw_page.locator("body").get_attribute("data-etat") == "pass"

    pw_page.click("text=Test Robot")
    expect(pw_page.locator("#fichier-contenu")).to_contain_text("*** Test Cases ***")
    pw_page.click("#fichier-fermer")
    assert errors == []


def test_interface_comprend_les_commandes_vocales(alfred, pw_page):
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    phrases = {
        "Alfred, lance la démo": {"type": "lancer", "code": "CT-00", "demo": True},
        "lance le cas numéro deux": {"type": "lancer", "code": "CT-02"},
        "C T 3": {"type": "lancer", "code": "CT-03"},
        "test 12": {"type": "lancer", "code": "CT-12"},
        "Arrête !": {"type": "arreter"},
        "ouvre le rapport": {"type": "ouvrir", "fichier": "rapport"},
        "montre-moi le test Robot": {"type": "ouvrir", "fichier": "robot"},
        "ouvre le scénario Gherkin": {"type": "ouvrir", "fichier": "gherkin"},
        "bonsoir": {"type": "saluer"},
        "Alfred, qui es-tu ?": {"type": "presenter"},
        "présente-toi": {"type": "presenter"},
        "comment tu t'appelles ?": {"type": "presenter"},
        "qui t'a créé ?": {"type": "presenter"},
        # ce que le micro entend vraiment : « es » devient « est », le prénom arrive à la fin
        "qui est tu": {"type": "presenter"},
        "Qui es-tu Alfred ?": {"type": "presenter"},
        "tu es qui toi": {"type": "presenter"},
        "qui est Alfred ?": {"type": "presenter"},
        "qui est le chef de projet ?": {"type": "inconnu"},  # une autre question : elle part au modèle
        "qui t'a créé ce matin": {"type": "inconnu"},
        "fais-moi un café": {"type": "inconnu"},
    }
    for phrase, attendu in phrases.items():
        assert pw_page.evaluate("(t) => Alfred.comprendre(t)", phrase) == attendu, phrase


def test_interface_explique_un_moteur_indisponible(alfred, pw_page, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pw_page.goto(alfred.url)
    pw_page.click("text=Autre cas")
    expect(pw_page.locator("#bouton-lancer")).to_be_disabled()
    expect(pw_page.locator('input[name="moteur"][value="scripted"]')).to_be_disabled()
    expect(pw_page.locator("#indice")).to_contain_text("GEMINI_API_KEY")


def test_interface_site_a_tester(alfred, pw_page, demo_url):
    pw_page.goto(alfred.url)
    champ = pw_page.locator("#url-mission")
    expect(champ).to_have_value(f"{demo_url}/index.html")
    expect(pw_page.locator("#url-retablir")).to_be_hidden()

    champ.fill("pas une adresse")
    expect(pw_page.locator("#bouton-lancer")).to_be_disabled()
    expect(pw_page.locator("#indice")).to_contain_text("http:// ou https://")

    autre = f"{demo_url}/index.html?env=recette"
    champ.fill(autre)
    expect(pw_page.locator("#url-note")).to_contain_text("Adresse modifiée pour cette mission")
    expect(pw_page.locator("#url-retablir")).to_be_visible()
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    expect(pw_page.locator(".etape-libelle").first).to_have_text(f"Ouverture de {autre}")

    pw_page.click("#url-retablir")
    expect(champ).to_have_value(f"{demo_url}/index.html")
    expect(pw_page.locator("#url-retablir")).to_be_hidden()



# --- Reconnaissance du maître ----------------------------------------------------------


def test_salutation():
    soir, matin = datetime(2026, 10, 17, 20, 30), datetime(2026, 10, 17, 9, 0)
    assert maitre.salutation("Smail", soir) == "Bonsoir Smail. Ici Alfred, votre assistant de test. Quel cas de test dois-je exécuter ?"
    assert maitre.salutation(None, matin) == "Bonjour. Je suis Alfred, votre assistant de test. Comment dois-je vous appeler ?"


def test_alfred_se_presente():
    """« Qui es-tu ? » : la réponse ne dépend pas de l'IA. Au créateur du projet, Alfred le dit autrement."""
    assert maitre.identite(None).startswith("Je suis Alfred, l'agent de test conçu par Smail Zaich.")
    assert "conçu par Smail Zaich" in maitre.identite("Léa")
    assert maitre.identite("Smail").startswith("Je suis Alfred, l'agent de test que vous avez conçu.")
    assert all(len(maitre.identite(nom)) <= 450 for nom in (None, "Smail"))  # lue à voix haute, comme une réponse du modèle


def test_enregistrer_le_maitre(tmp_path, monkeypatch):
    """Le prénom va dans le .env de cet ordinateur, sans toucher à la clé d'API."""
    monkeypatch.delenv("ALFRED_MAITRE", raising=False)
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=cle-de-test\nALFRED_MAITRE=Ancien\n", encoding="utf-8")
    assert maitre.enregistrer("  Jean-Pierre  ", env) == "Jean-Pierre"
    assert env.read_text(encoding="utf-8") == "GEMINI_API_KEY=cle-de-test\nALFRED_MAITRE=Jean-Pierre\n"
    assert maitre.nom_du_maitre() == "Jean-Pierre"


@pytest.mark.parametrize("nom", ["", "42", "Smail\nGEMINI_API_KEY=pirate", "<script>", "x" * 41, "Smail="])
def test_prenom_refuse(tmp_path, nom):
    with pytest.raises(ValueError, match="prénom"):
        maitre.enregistrer(nom, tmp_path / ".env")
    assert not (tmp_path / ".env").exists()


def test_choix_de_la_voix_du_mac():
    sortie = (
        "Amélie              fr_CA    # Bonjour, je m’appelle Amélie.\n"
        "Daniel              en_GB    # Hello! My name is Daniel.\n"
        "Jacques             fr_FR    # Bonjour, je m’appelle Jacques.\n"
        "Thomas (Enhanced)   fr_FR    # Bonjour, je m’appelle Thomas.\n"
    )
    assert maitre.choisir_voix(sortie) == "Thomas (Enhanced)"
    assert maitre.choisir_voix(sortie.replace("Thomas (Enhanced)", "Audrey           ")) == "Jacques"
    assert maitre.choisir_voix("Daniel              en_GB    # Hello!\n") is None


def test_salutation_silencieuse(monkeypatch):
    monkeypatch.setenv("ALFRED_VOIX", "off")
    assert maitre.saluer_a_voix_haute("Bonjour") == "voix coupée (ALFRED_VOIX=off)"


def test_api_du_maitre(alfred):
    status, data = request(alfred, "GET", "/api/status")
    assert data["maitre"]["nom"] is None and data["salutation"].endswith("Comment dois-je vous appeler ?")
    assert data["maitre"]["ordinateur"]
    assert "conçu par Smail Zaich" in data["identite"]
    status, data = request(alfred, "POST", "/api/maitre", {"nom": "Smail"})
    assert status == 200 and data["nom"] == "Smail" and "Smail. Ici Alfred" in data["salutation"]
    assert "que vous avez conçu" in data["identite"]
    assert "ALFRED_MAITRE=Smail" in alfred.env_path.read_text(encoding="utf-8")
    assert request(alfred, "GET", "/api/status")[1]["maitre"]["nom"] == "Smail"
    assert request(alfred, "POST", "/api/maitre", {"nom": "Smail\nX=1"})[0] == 400


def test_interface_premier_lancement(alfred, pw_page):
    """Sans maître enregistré, Alfred demande le prénom, puis le retient pour cet ordinateur."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator("#voix")).to_contain_text("Comment dois-je vous appeler ?")
    expect(pw_page.locator("#presentation")).to_be_visible()
    pw_page.fill("#presentation-nom", "Smail")
    pw_page.click("#presentation-enregistrer")
    expect(pw_page.locator("#marque-role")).to_have_text("au service de Smail")
    expect(pw_page.locator("#voix")).to_contain_text("Très bien, Smail. Je m'en souviendrai sur cet ordinateur.")
    expect(pw_page.locator("#presentation")).to_be_hidden()

    pw_page.reload()  # au prochain lancement, Alfred le reconnaît
    expect(pw_page.locator("#voix")).to_contain_text("Smail. Ici Alfred, votre assistant de test.")
    expect(pw_page.locator("#presentation")).to_be_hidden()



# --- Quota de l'API ----------------------------------------------------------------------


def test_pause_de_quota_annoncee(alfred):
    data = request(alfred, "POST", "/api/missions", {"case": "demo/CT-05_quota.md", "provider": "scripted"})[1]
    events = read_events(alfred, data["id"])
    wait = next(e for e in events if e["type"] == "wait")
    assert wait["seconds"] == 2 and wait["attempt"] == 1
    assert wait["say"] == "Le quota du modèle est atteint pour cette minute. Je patiente 2 secondes, puis je reprends."
    assert events[-1]["status"] == "PASS"


def test_interface_compte_a_rebours_du_quota(alfred, pw_page):
    pw_page.goto(alfred.url)
    pw_page.click("text=Quota atteint")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator("#cadran-mot")).to_have_text("PATIENTE")
    expect(pw_page.locator("#indice")).to_contain_text("Reprise dans")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    expect(pw_page.locator("#indice")).not_to_contain_text("Reprise")


# --- Mémoire des parcours --------------------------------------------------------------

class FauxGemini(ScriptedProvider):
    """Un « vrai » modèle pour Alfred (la mémoire ne sert pas à la démo sans IA), qui rejoue un scénario."""

    name = "gemini"
    model = "faux modèle"


PARCOURS_CT01 = [
    {"action": "check_url", "args": {"contains": "index"}},
    {"action": "finish", "args": {"status": "PASS", "summary": "Page ouverte"}},
]


def test_memoire_des_parcours(alfred, monkeypatch):
    """Première mission avec le modèle, deuxième rejouée depuis la mémoire, puis mémoire ignorée sur demande."""
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(PARCOURS_CT01))
    corps = {"case": "CT-01_autre.md", "provider": "gemini"}

    premiere = read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])
    assert premiere[-1]["status"] == "PASS" and premiere[-1]["model_calls"] == 2
    assert premiere[-1]["memory"] == "Parcours enregistré : la prochaine exécution se fera sans IA."
    cas = next(c for c in request(alfred, "GET", "/api/cases")[1]["cases"] if c["code"] == "CT-01")
    assert cas["memory"]["steps"] == 1

    deuxieme = read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])
    annonce = next(e for e in deuxieme if e["type"] == "memory")
    assert annonce["steps"] == 1 and "sans faire appel à l'IA" in annonce["say"]
    assert [e["memory"] for e in deuxieme if e["type"] == "step"] == [False, True]
    fin = deuxieme[-1]
    assert fin["status"] == "PASS" and fin["model_calls"] == 0
    assert fin["say"] == "Mission accomplie, sans aucun appel à l'IA : j'ai rejoué le parcours en mémoire."

    troisieme = read_events(alfred, request(alfred, "POST", "/api/missions", {**corps, "memoire": False})[1]["id"])
    assert troisieme[-1]["model_calls"] == 2 and not any(e["type"] == "memory" for e in troisieme)


def test_memoire_qui_ne_prouve_pas_tout_alfred_ne_dit_pas_que_le_site_a_change(alfred, demo_url, monkeypatch):
    """Un parcours gardé par une version d'avant ne dit pas quel résultat chaque vérification prouve. Rejoué, il ne prouve
    pas tout : le modèle complète. Le site, lui, n'a pas changé, et Alfred ne le prétend pas."""
    (alfred.cases_dir / "CT-02_preuve.md").write_text(
        f"# CT-02 Page de connexion\nURL : {demo_url}/index.html\n\n## Résultats attendus\n- La page de connexion est affichée\n",
        encoding="utf-8")
    parcours = [{"action": "check_url", "args": {"contains": "index", "resultat": 1}},
                {"action": "finish", "args": {"status": "PASS", "summary": "Page ouverte"}}]
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(parcours))
    corps = {"case": "CT-02_preuve.md", "provider": "gemini"}
    assert read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])[-1]["status"] == "PASS"
    (garde,) = alfred.missions.memory_dir.glob("*.json")
    plan = json.loads(garde.read_text(encoding="utf-8"))
    for etape in plan["steps"]:
        etape["args"].pop("resultat", None)  # comme l'aurait gardé une version d'avant
    garde.write_text(json.dumps(plan), encoding="utf-8")

    suite = read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])
    reprise = next(e for e in suite if e["type"] == "heal")
    assert reprise["incomplet"] is True and reprise["reason"] == "le parcours en mémoire ne prouve pas tous les résultats attendus"
    assert reprise["say"] == ("Le parcours en mémoire ne prouve pas tous les résultats attendus. "
                              "Je demande à Gemini de vérifier ce qui manque.")
    fin = suite[-1]
    assert fin["status"] == "PASS" and fin["model_calls"] == 2
    assert fin["say"] == ("Mission accomplie. J'ai complété le parcours en mémoire avec les vérifications qui manquaient. "
                          "Les tests générés sont prêts.")
    assert fin["memory"] == ("Parcours rejoué depuis la mémoire, puis complété par le modèle à partir de l'étape 3 : il ne prouvait "
                             "pas tous les résultats attendus. Le parcours complété est enregistré.")
    # La fois suivante, la mémoire prouve tout : plus aucun appel au modèle
    assert read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])[-1]["model_calls"] == 0


def test_interface_memoire(alfred, pw_page, monkeypatch):
    """Le cas affiche son parcours en mémoire ; le journal signale les étapes rejouées."""
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(PARCOURS_CT01))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    read_events(alfred, request(alfred, "POST", "/api/missions", {"case": "CT-01_autre.md", "provider": "gemini"})[1]["id"])

    pw_page.goto(alfred.url)
    pw_page.click("text=Autre cas")
    expect(pw_page.locator(".detail-memoire")).to_contain_text("Parcours en mémoire depuis le")
    pw_page.check('input[name="moteur"][value="gemini"]')
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=20_000)
    expect(pw_page.locator(".note-journal").first).to_contain_text("rejoué depuis la mémoire, sans IA")
    expect(pw_page.locator(".etape-memoire")).to_have_count(1)
    expect(pw_page.locator(".verdict-chiffres")).to_contain_text("0 appel au modèle")


# --- Le verdict : Alfred dit ce qui a été constaté ---------------------------------------------------

IMAGES_CASSEES = ("Avis de l'IA sur la capture d'écran (non conforme) : Les deux premières images (à gauche) affichent l'icône "
                  "d'image cassée. Seule la troisième image, à droite, affiche une silhouette grise correcte.")
AVIS_TEST = {"nature": "test", "gravite": "mineure", "titre": "CT-30 : deux images affichent l'icône d'image cassée"}


def bilan(statut, resume="", constats=(), avis=None, fiche=True, **champs):
    """Un bilan d'exécution réduit à ce que lit la phrase du verdict. constats : (détail, réussie ?, avis de l'IA ?)."""
    from types import SimpleNamespace

    from agent.browser import ActionResult
    from agent.runner import Step

    etapes = [Step(numero, None, ActionResult(True, detail, check=reussie, by_ai=par_ia))
              for numero, (detail, reussie, par_ia) in enumerate(constats, start=1)]
    return SimpleNamespace(status=statut, summary=resume, steps=etapes, diagnosis=avis, anomaly_path=Path("anomalie.md") if fiche else None,
                           **{"healed_at": None, "memory_replayed": 0, "model_calls": 4, **champs})


def test_verdict_echec_alfred_dit_ce_que_le_programme_a_constate():
    """« Le test a échoué » ne suffit pas : la raison passe avant l'avis de l'IA. Vu le 24/12/2026 sur CT-30."""
    run = bilan("FAIL", "Le texte attendu manque.", [("Titre « Produits » présent", True, False),
                                                    ("Texte « Bienvenue » absent de la page", False, False)],
                {"nature": "bug", "gravite": "majeure", "titre": "Le message d'accueil manque"})
    assert narration.done_speech(run, False) == (
        "Le test a échoué : texte « Bienvenue » absent de la page. "
        "D'après mon analyse, il s'agit probablement d'un bug de l'application. La fiche d'anomalie est prête.")
    # Sans diagnostic (démo sans IA, quota) : le constat quand même
    run.diagnosis = None
    assert narration.done_speech(run, False) == "Le test a échoué : texte « Bienvenue » absent de la page. La fiche d'anomalie est prête."


def test_verdict_echec_sur_une_verification_visuelle():
    """Ce que l'IA a vu à l'écran, sans le libellé technique de la vérification : sa première phrase suffit."""
    run = bilan("FAIL", "Deux images cassées.", [("Titre « Broken Images » présent", True, False), (IMAGES_CASSEES, False, True)], AVIS_TEST)
    assert narration.done_speech(run, False) == (
        "Le test a échoué : à l'écran, les deux premières images (à gauche) affichent l'icône d'image cassée. "
        "D'après mon analyse, il s'agit probablement d'un problème du test lui-même. La fiche d'anomalie est prête.")


def test_verdict_echec_plusieurs_verifications_et_sigles():
    run = bilan("FAIL", "", [("URL actuelle « /panier » : « commande » attendu", False, False), ("Texte « Merci » absent de la page", False, False),
                             ("Texte « Total » absent de la page", False, False)])
    assert narration.done_speech(run, False) == (
        "Le test a échoué : URL actuelle « /panier » : « commande » attendu, et 2 autres vérifications en échec. "
        "La fiche d'anomalie est prête.")
    run.steps = run.steps[:2]
    assert ", et 1 autre vérification en échec. " in narration.done_speech(run, False)


def test_verdict_echec_declare_sans_verification_et_blocage():
    """Sans vérification en échec, la raison est la conclusion de l'exécution : elle passe avant le reste."""
    run = bilan("FAIL", "Le bouton « Payer » reste grisé après la saisie de la carte.", [], AVIS_TEST)
    assert narration.done_speech(run, False) == (
        "Le test a échoué. Le bouton « Payer » reste grisé après la saisie de la carte. "
        "D'après mon analyse, il s'agit probablement d'un problème du test lui-même. La fiche d'anomalie est prête.")
    bloque = bilan("BLOQUE", "Impossible de vérifier les trois images : aucune capture d'écran n'est fournie.", [], AVIS_TEST)
    assert narration.done_speech(bloque, False) == (
        "Je n'ai pas pu aller au bout. Impossible de vérifier les trois images : aucune capture d'écran n'est fournie. "
        "D'après mon analyse, il s'agit probablement d'un problème du test lui-même. L'analyse du blocage est prête.")
    # Sans fiche ni diagnostic (arrêt du modèle) : comme avant, l'ouverture et la conclusion
    assert narration.done_speech(bilan("BLOQUE", "Le modèle n'a pas pu répondre : quota.", fiche=False), False) == (
        "Je n'ai pas pu aller au bout. Le modèle n'a pas pu répondre : quota.")


def test_verdict_la_raison_passe_avant_le_reste_quand_la_place_manque():
    """Une longue raison est coupée à un mot ; l'avis puis la fiche ne sont dits que s'ils tiennent en entier."""
    long = "Texte « " + "mot " * 60 + "» absent de la page"
    phrase = narration.done_speech(bilan("FAIL", "", [(long, False, False)], AVIS_TEST), False)
    assert phrase.startswith("Le test a échoué : texte « mot mot") and len(phrase) <= narration.MAX_VERDICT
    assert "mot… D'après mon analyse, il s'agit probablement d'un problème du test lui-même." in phrase  # coupée à un mot
    conclusion = "Phrase. " * 80
    bloque = narration.done_speech(bilan("BLOQUE", conclusion, [], AVIS_TEST), False)
    assert bloque.startswith("Je n'ai pas pu aller au bout. Phrase. Phrase.") and len(bloque) <= narration.MAX_VERDICT
    assert bloque.endswith("D'après mon analyse, il s'agit probablement d'un problème du test lui-même.")  # la fiche ne tenait plus


def test_fiche_d_anomalie_annoncee(alfred, monkeypatch):
    """Test en échec avec un modèle : Alfred annonce l'analyse, puis le diagnostic, et sert la fiche."""
    diagnostic = {"nature": "bug", "gravite": "majeure", "titre": "Le texte attendu manque",
                  "explication": "La page ne contient pas le texte.", "suggestion": "Signaler le bug."}
    scenario = [
        {"action": "check_text", "args": {"text": "Texte introuvable"}},
        {"action": "finish", "args": {"status": "FAIL", "summary": "Le texte attendu manque."}},
        {"raw": json.dumps(diagnostic, ensure_ascii=False)},  # réponse du modèle à la demande de diagnostic
    ]
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(scenario))
    events = read_events(alfred, request(alfred, "POST", "/api/missions", {"case": "CT-01_autre.md", "provider": "gemini"})[1]["id"])
    analyse = next(e for e in events if e["type"] == "analysis")
    assert analyse["say"] == "J'analyse l'échec pour rédiger la fiche d'anomalie."
    fin = events[-1]
    assert fin["status"] == "FAIL" and fin["model_calls"] == 3
    assert fin["diagnosis"] == {"nature": "Bug de l'application", "gravite": "Majeure", "titre": "Le texte attendu manque"}
    assert fin["say"] == ("Le test a échoué : texte « Texte introuvable » absent de la page. "
                          "D'après mon analyse, il s'agit probablement d'un bug de l'application. La fiche d'anomalie est prête.")
    status, fiche = request(alfred, "GET", fin["files"]["anomalie"])
    assert status == 200 and fiche.decode().startswith("# Fiche d'anomalie : Le texte attendu manque")
    # La fiche a aussi sa page, qui s'affiche dans la fenêtre d'Alfred comme le rapport
    status, page = request(alfred, "GET", fin["files"]["anomalie_html"])
    assert status == 200 and fin["files"]["anomalie_html"].endswith("/anomalie.html")
    assert "<h1>Fiche d&#x27;anomalie : Le texte attendu manque</h1>" in page.decode()
    assert "frame-ancestors 'self'" in politique(alfred, fin["files"]["anomalie_html"])


# --- Propositions : user stories et cas de test ---------------------------------------------


@pytest.fixture
def alfred_propositions(alfred):
    """Alfred avec les réponses enregistrées de la démo sans IA des propositions."""
    shutil.copy(DEMO_DIR / "propositions_demo.json", alfred.cases_dir / "demo")
    return alfred


def test_propositions_de_la_demo(alfred_propositions, demo_url):
    """Analyse du site de démo, user stories, cas de test, enregistrement, puis lancement d'un scénario."""
    alfred, url = alfred_propositions, f"{demo_url}/index.html"
    corps = {"url": url, "provider": "scripted", "identifiant": "standard_user", "mot_de_passe": "secret_sauce"}
    status, data = request(alfred, "POST", "/api/propositions/stories", corps)
    assert status == 200, data
    assert data["analyse"]["logged_in"] and len(data["analyse"]["pages"]) == 3
    assert [s["priorite"] for s in data["stories"]] == ["haute", "haute", "moyenne", "moyenne"]
    assert data["say"].startswith("J'ai analysé 3 pages et je vous propose 4 user stories.")
    assert "localhost:8000" not in json.dumps(data)  # l'adresse réelle du site de démo remplace celle des réponses

    status, data_cas = request(alfred, "POST", "/api/propositions/cas", {"url": url, "provider": "scripted",
                                                                        "story": data["stories"][0]})
    assert status == 200 and len(data_cas["cas"]) == 3
    titre = narration.q("Connexion à la boutique")  # guillemets avec espaces insécables
    assert data_cas["say"] == f"Voici 3 cas de test pour {titre}. Gardez ceux qui vous conviennent."

    status, saved = request(alfred, "POST", "/api/propositions/enregistrer", {"url": url, "stories": data["stories"][:1],
                                                                             "cas": data_cas["cas"][:1]})
    assert status == 201
    assert saved["files"] == ["US-01_connexion_a_la_boutique.feature", "CT-06_connexion_avec_un_utilisateur_valide.md"]  # après CT-05, le plus grand numéro
    assert saved["first"] == "US-01_connexion_a_la_boutique.feature#1"
    cases = request(alfred, "GET", "/api/cases")[1]["cases"]
    scenarios = [c for c in cases if c["gherkin"]]
    assert [c["id"] for c in scenarios] == ["US-01_connexion_a_la_boutique.feature#1", "US-01_connexion_a_la_boutique.feature#2"]
    assert scenarios[1]["title"] == "US-01 Connexion à la boutique : Mot de passe incorrect"

    # Un scénario Gherkin se lance comme un cas de test (ici avec le scénario enregistré de la démo)
    (alfred.cases_dir / "scenario_US-01.json").write_text(json.dumps([
        {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
        {"action": "fill", "target": "#password", "args": {"text": "mauvais"}},
        {"action": "click", "target": '[data-test="login-button"]'},
        {"action": "check_text", "args": {"text": "Identifiant ou mot de passe incorrect"}},
        {"action": "check_url", "args": {"contains": "inventory", "absent": True}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Connexion refusée"}},
    ]), encoding="utf-8")
    status, mission = request(alfred, "POST", "/api/missions", {"case": scenarios[1]["id"], "provider": "scripted"})
    assert status == 201, mission
    assert read_events(alfred, mission["id"])[-1]["status"] == "PASS"


def test_le_mot_de_passe_de_test_ne_ressort_jamais(alfred_propositions, demo_url):
    corps = {"url": f"{demo_url}/index.html", "provider": "scripted", "identifiant": "standard_user", "mot_de_passe": "Zx9-secret"}
    status, data = request(alfred_propositions, "POST", "/api/propositions/stories", corps)
    assert status == 200 and not data["analyse"]["logged_in"]  # mauvais mot de passe pour le site de démo
    assert "Zx9-secret" not in json.dumps(data) and "Zx9-secret" not in alfred_propositions.last_analysis.to_prompt()


@pytest.mark.parametrize("chemin, corps, code, message", [
    ("/api/propositions/stories", {"url": "https://www.saucedemo.com/", "provider": "scripted"}, 400, "site de démo local"),
    ("/api/propositions/stories", {"url": "saucedemo.com", "provider": "scripted"}, 400, "http:// ou https://"),
    ("/api/propositions/stories", {"url": "https://www.saucedemo.com/", "provider": "inconnu"}, 400, "Moteur inconnu"),
    ("/api/propositions/cas", {"url": "http://localhost:8000/", "provider": "scripted", "texte": "court"}, 400, "Écrivez la user story"),
    ("/api/propositions/enregistrer", {"url": "http://localhost:8000/", "stories": [{"titre": "Sans critère"}]}, 400, "critère"),
    ("/api/propositions/enregistrer", {"url": "http://localhost:8000/"}, 400, "Cochez au moins"),
])
def test_propositions_refusees(alfred_propositions, chemin, corps, code, message):
    status, data = request(alfred_propositions, "POST", chemin, corps)
    assert status == code and message in data["error"]


def test_reponse_du_modele_inutilisable(alfred_propositions, monkeypatch):
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: ScriptedProvider([{"raw": "Désolé, je ne peux pas."}]))
    status, data = request(alfred_propositions, "POST", "/api/propositions/cas",
                           {"url": "https://www.saucedemo.com/", "provider": "gemini", "texte": "En tant que client, je veux payer."})
    assert status == 502 and "réponse du modèle est inutilisable" in data["error"]


def test_interface_propositions(alfred_propositions, pw_page, demo_url):
    """Analyse du site de démo depuis la page, choix des user stories, enregistrement en Gherkin."""
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred_propositions.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#fenetre-propositions")).to_be_visible()
    pw_page.fill("#prop-url", f"{demo_url}/index.html")
    pw_page.check('input[name="prop-moteur"][value="scripted"]')
    pw_page.fill("#prop-identifiant", "standard_user")
    pw_page.fill("#prop-mot-de-passe", "secret_sauce")
    pw_page.click("#prop-lancer")
    expect(pw_page.locator(".proposition")).to_have_count(4, timeout=30_000)
    expect(pw_page.locator(".prop-bilan")).to_contain_text("3 pages analysées")
    assert pw_page.input_value("#prop-mot-de-passe") == ""  # effacé après l'analyse
    assert pw_page.evaluate("window.Alfred.Adresses.lire()") == [f"{demo_url}/index.html"]  # proposée la prochaine fois

    # Les cas de test d'une user story, puis retour aux user stories
    pw_page.locator(".proposition").nth(2).locator("text=Proposer des cas de test").click()
    expect(pw_page.locator(".prop-bilan")).to_have_text("Cas de test proposés pour « Tri des produits par prix » :")
    expect(pw_page.locator(".proposition")).to_have_count(2)
    pw_page.click("text=Revenir aux user stories")

    for index in (1, 2, 3):  # on ne garde que la première user story
        pw_page.locator(".proposition").nth(index).locator("input[type=checkbox]").uncheck()
    pw_page.click("text=Enregistrer la sélection en Gherkin")
    expect(pw_page.locator("#fenetre-propositions")).to_be_hidden()
    expect(pw_page.locator(".carte-cas")).to_have_count(5)
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("Scénario Gherkin")
    expect(pw_page.locator(".detail .gherkin-ligne").first).to_contain_text("Étant donné que je suis sur la page de connexion")
    assert errors == []


# --- Conversation libre -------------------------------------------------------------------


def conversation(reponse, action):
    """Le faux modèle répond à une phrase du testeur."""
    return FauxGemini([{"raw": json.dumps({"reponse": reponse, "action": action}, ensure_ascii=False)}])


def test_conversation_libre(alfred, monkeypatch):
    """La phrase part au modèle avec le contexte (cas, résultats) ; l'action revient contrôlée."""
    read_events(alfred, request(alfred, "POST", "/api/missions", {"case": "demo/CT-00_demo_locale.md", "provider": "scripted"})[1]["id"])
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    sent = {}
    faux = conversation("Très bien, je relance l'autre cas.", {"type": "lancer", "cas": "CT-01"})
    original = faux.complete
    monkeypatch.setattr(faux, "complete", lambda system, user, images=(), max_tokens=None: sent.update(user=user) or original(system, user))
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: faux)

    status, data = request(alfred, "POST", "/api/conversation", {"texte": "relance l'autre cas sur le même site",
                                                                  "provider": "scripted", "historique": []})
    assert status == 200, data
    assert data == {"reponse": "Très bien, je relance l'autre cas.",
                    "action": {"type": "lancer", "cas": "CT-01_autre.md", "code": "CT-01"}}
    assert "- CT-01 | Autre cas |" in sent["user"]
    assert "CT-00 Démo locale : connexion et panier | PASS" in sent["user"]  # résultat de la mission précédente (resultat.json)


def test_conversation_sans_cle(alfred, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    status, data = request(alfred, "POST", "/api/conversation", {"texte": "quels tests ont échoué aujourd'hui ?"})
    assert status == 503 and "clé Gemini ou Claude" in data["error"] and "lance la démo" in data["error"]
    assert request(alfred, "POST", "/api/conversation", {"texte": "  "})[0] == 400


@pytest.mark.parametrize("chemin, demande", [
    ("/api/conversation", {"texte": "  "}),  # la parole
    ("/api/propositions/stories", {"url": "pas une adresse"}),  # les propositions : user stories et cas de test
    ("/api/batrang/variantes", {"nombre": "beaucoup"}),  # les propositions : variantes de Batrang
])
def test_la_reponse_part_verrou_rendu(alfred, monkeypatch, chemin, demande):
    """Une demande à la fois, mais la suivante n'est jamais refusée à tort : le verrou est rendu avant que la réponse parte.

    Sinon, le fil qui répond peut perdre la main juste après l'envoi : la page reçoit sa réponse, enchaîne, et se voit
    répondre « un instant » alors que plus rien n'est en cours.
    """
    envoyer = alfred_server.AlfredHandler._json

    def s_attarde(self, status, payload):
        envoyer(self, status, payload)
        time.sleep(0.3)  # le fil perd la main juste après l'envoi

    monkeypatch.setattr(alfred_server.AlfredHandler, "_json", s_attarde)
    premiere = request(alfred, "POST", chemin, demande)
    seconde = request(alfred, "POST", chemin, demande)
    assert (premiere[0], seconde[0]) == (400, 400), (premiere, seconde)


@pytest.mark.parametrize("chemin, panne, demande, ensuite", [
    ("/api/conversation", (alfred_server.documentation, "question_pages"), {"texte": "bonjour"}, {"texte": "  "}),
    ("/api/propositions/stories", (alfred_server.AlfredHandler, "_stories"), {"url": "http://exemple.test"}, {"url": "pas une adresse"}),
    ("/api/batrang/variantes", (alfred_server.AlfredHandler, "_case_from"), {"nombre": 3}, {"nombre": "beaucoup"}),
])
def test_une_panne_inattendue_rend_quand_meme_le_verrou(alfred, monkeypatch, chemin, panne, demande, ensuite):
    """Une erreur que personne n'attendait coupe la demande, pas Alfred : la demande suivante est servie."""
    def casse(*args, **kwargs):
        raise RuntimeError("panne inattendue")

    monkeypatch.setattr(*panne, casse)
    with pytest.raises((http.client.HTTPException, ConnectionError)):  # la connexion est coupée, sans réponse
        request(alfred, "POST", chemin, demande)
    status, data = request(alfred, "POST", chemin, ensuite)
    assert status == 400, data


def test_question_sur_un_outil_sans_cle(alfred, monkeypatch):
    """Sans clé, une question sur un outil reçoit au moins les pages officielles qui en parlent."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    status, data = request(alfred, "POST", "/api/conversation", {"texte": "comment on gère une iframe avec Robot Framework ?"})
    assert status == 200 and "clé Gemini ou Claude" in data["reponse"] and data["action"] == {"type": "aucune"}
    assert data["sources"] == [{"titre": "Robot Framework : SeleniumLibrary : les mots-clés",
                                "url": "https://robotframework.org/SeleniumLibrary/SeleniumLibrary.html"}]


def test_question_sur_un_outil_avec_la_documentation(alfred, monkeypatch):
    """Avec une clé : une seule requête, des extraits de la page officielle, et le lien de l'extrait cité."""
    from agent import documentation
    from test_documentation import LIBDOC

    monkeypatch.setattr(documentation, "fetch", lambda url, timeout=None: LIBDOC)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    sent = {}
    faux = FauxGemini([{"raw": '{"reponse": "Avec le mot-clé Select Frame, Monsieur.", "sources": [1]}'}])
    original = faux.complete
    monkeypatch.setattr(faux, "complete", lambda system, user, images=(), max_tokens=None: sent.update(user=user) or original(system, user))
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: faux)
    status, data = request(alfred, "POST", "/api/conversation", {"texte": "comment on gère une iframe avec Robot Framework ?",
                                                                  "provider": "gemini", "historique": []})
    assert status == 200, data
    assert data == {"reponse": "Avec le mot-clé Select Frame, Monsieur.", "action": {"type": "aucune"},
                    "sources": [{"titre": "Robot Framework : SeleniumLibrary : les mots-clés, Select Frame",
                                 "url": "https://robotframework.org/SeleniumLibrary/SeleniumLibrary.html#Select%20Frame"}]}
    assert "[1] Robot Framework : SeleniumLibrary : les mots-clés, Select Frame" in sent["user"]
    assert "CT-01" not in sent["user"]  # la liste des cas ne part pas avec une question sur un outil


def test_interface_sources_de_la_documentation(alfred, pw_page, monkeypatch):
    """Les liens de la documentation officielle s'affichent sous la réponse, et s'effacent à la phrase suivante."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.fill("#dialogue-texte", "Alfred, comment on gère une iframe avec Robot Framework ?")
    pw_page.press("#dialogue-texte", "Enter")
    expect(pw_page.locator("#voix")).to_contain_text("Voici déjà les pages de la documentation officielle")
    lien = pw_page.locator("#sources a")
    expect(lien).to_have_text(["Robot Framework : SeleniumLibrary : les mots-clés"])
    expect(lien).to_have_attribute("href", "https://robotframework.org/SeleniumLibrary/SeleniumLibrary.html")
    expect(lien).to_have_attribute("target", "_blank")

    pw_page.fill("#dialogue-texte", "quels tests ont échoué aujourd'hui ?")
    pw_page.press("#dialogue-texte", "Enter")
    expect(pw_page.locator("#voix")).to_contain_text("clé Gemini ou Claude")
    expect(pw_page.locator("#sources")).to_be_hidden()
    assert errors == []


def test_interface_conversation_et_cas_dicte(alfred, pw_page, monkeypatch, demo_url):
    """Un cas dicté à Alfred s'affiche, puis « vas-y » le lance."""
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    dicte = conversation("Voici le cas. Dites vas-y pour le lancer.", {
        "type": "rediger", "titre": "Page de connexion", "url": f"{demo_url}/index.html",
        "etapes": ["Ouvrir la page de connexion"], "resultats": ["Le titre « Boutique Démo » s'affiche"]})
    mission = FauxGemini([{"action": "check_text", "args": {"text": "Boutique Démo"}},
                          {"action": "finish", "args": {"status": "PASS", "summary": "Titre affiché"}}])
    fournisseurs = iter([dicte, mission])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: next(fournisseurs))

    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.fill("#dialogue-texte", "rédige un cas qui vérifie le titre de la page de connexion de la démo")
    pw_page.press("#dialogue-texte", "Enter")
    expect(pw_page.locator("#vous")).to_have_text("Vous : « rédige un cas qui vérifie le titre de la page de connexion de la démo »")
    expect(pw_page.locator("#editeur-texte")).to_have_value(
        f"# CT-06 Page de connexion\nURL : {demo_url}/index.html\n\n## Étapes\n1. Ouvrir la page de connexion\n\n"
        "## Résultats attendus\n- Le titre « Boutique Démo » s'affiche\n", timeout=15_000)
    expect(pw_page.locator("#voix")).to_have_text("Voici le cas. Dites vas-y pour le lancer.")

    pw_page.fill("#option-pause", "0")
    pw_page.fill("#dialogue-texte", "vas-y")
    pw_page.press("#dialogue-texte", "Enter")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    assert pw_page.evaluate("Alfred.etat.historique.length") == 2
    assert errors == []


def test_interface_alfred_se_presente_sans_ia(alfred, pw_page, monkeypatch):
    """« Qui es-tu ? » reçoit une réponse même sans clé d'API : aucune requête ne part au modèle."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.fill("#dialogue-texte", "Alfred, qui es-tu ?")
    pw_page.press("#dialogue-texte", "Enter")
    expect(pw_page.locator("#voix")).to_contain_text("Je suis Alfred, l'agent de test")
    assert pw_page.evaluate("Alfred.etat.historique.length") == 0  # rien n'est parti au modèle


def test_commandes_simples_et_phrases_libres(alfred, pw_page):
    """Les questions et les phrases longues partent au modèle ; « vas-y » lance le cas affiché."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    phrases = {
        "pourquoi le dernier test a échoué ?": {"type": "inconnu"},
        "quels tests ont échoué aujourd'hui": {"type": "inconnu"},
        "lance le cas 3 sur le site de recette, s'il te plaît": {"type": "inconnu"},
        "vas-y": {"type": "lancer_courant"},
        "Alfred, c'est parti !": {"type": "lancer_courant"},
        "ouvre le rapport du test 3": {"type": "ouvrir", "fichier": "rapport"},
        "bonjour Alfred": {"type": "saluer"},
    }
    for phrase, attendu in phrases.items():
        assert pw_page.evaluate("(t) => Alfred.comprendre(t)", phrase) == attendu, phrase


def test_fichiers_des_executions_passees(alfred):
    """Alfred ouvre le rapport d'une exécution passée, et rien d'autre."""
    dossier = alfred.missions.reports_dir / "20261017-234105_ct_14"
    dossier.mkdir(parents=True)
    (dossier / "anomalie.md").write_text("# Fiche d'anomalie : test\n", encoding="utf-8")
    (dossier / "resultat.json").write_text("{}", encoding="utf-8")
    for page in ("anomalie.html", "rapport.html", "autre.html", "batrang.html"):
        (dossier / page).write_text("<!DOCTYPE html><p>page</p>", encoding="utf-8")
    # Les deux pages écrites par l'agent, et aucune autre : un fichier joint par un test n'est pas une page d'Alfred
    assert [request(alfred, "GET", f"/rapports/20261017-234105_ct_14/{page}")[0]
            for page in ("anomalie.html", "rapport.html", "autre.html", "batrang.html")] == [200, 200, 404, 404]
    status, data = request(alfred, "GET", "/rapports/20261017-234105_ct_14/anomalie.md")
    assert status == 200 and data.decode().startswith("# Fiche d'anomalie")
    assert request(alfred, "GET", "/rapports/20261017-234105_ct_14/resultat.json")[0] == 404  # type de fichier non servi
    assert request(alfred, "GET", "/rapports/20261017-234105_ct_14/..%2F..%2F.env")[0] == 404
    assert request(alfred, "GET", "/rapports/../.env")[0] == 404
