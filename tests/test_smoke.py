"""Smoke test d'un site et choix du modèle : sans clé d'API ni Internet.

Les réponses de Claude sont rejouées à la place de l'API (post_json), pendant que Playwright
vérifie pour de vrai un petit site local : une page saine, une erreur JavaScript, une page
absente et une page protégée par une authentification du navigateur.
"""

import base64
import json
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import expect

from agent import providers, smoke
from alfred import modeles
from alfred.server import AlfredServer

PAGES = {
    "index.html": '<meta charset="utf-8"><title>Accueil</title><a href="/page1.html">Page 1</a> '
                  '<a href="/page2.html">Page 2</a> <a href="/absent.html">Absent</a> '
                  '<a href="/protege/index.html">Espace protégé</a> <a href="https://example.com/">Externe</a>',
    "page1.html": '<meta charset="utf-8"><title>Page 1</title><p>OK</p>',
    "page2.html": '<meta charset="utf-8"><title>Page 2</title><script>fonctionInexistante()</script>',
    "protege/index.html": '<meta charset="utf-8"><title>Protégé</title><p>Bienvenue</p>',
}
SYNTHESE = ("SYNTHÈSE : Le site est utilisable, mais une page est introuvable et une autre affiche une erreur "
            "technique.\nRECOMMANDATIONS :\n- Corriger la page absente.\n- Corriger l'erreur de la page 2.")


class SiteDeTest(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        attendu = "Basic " + base64.b64encode(b"admin:secret").decode()
        if self.path.startswith("/protege/") and self.headers.get("Authorization") != attendu:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="test"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        super().do_GET()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    racine = tmp_path_factory.mktemp("site")
    for nom, contenu in PAGES.items():
        (racine / nom).parent.mkdir(parents=True, exist_ok=True)
        (racine / nom).write_text(contenu, encoding="utf-8")
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), partial(SiteDeTest, directory=str(racine)))
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{serveur.server_port}"
    serveur.shutdown()


class FausseAPI:
    """Remplace post_json : vérifie chaque requête envoyée à l'API, puis rejoue la réponse de Claude."""

    def __init__(self, base):
        self.base = base
        self.requetes = []

    def __call__(self, url, headers, payload, timeout=60, retries=3):
        assert url == smoke.API_URL and headers == {"authorization": "Bearer cle-de-test", "anthropic-version": smoke.API_VERSION}
        json.dumps(payload)  # la conversation renvoyée à l'API doit rester du JSON
        assert [o["name"] for o in payload["tools"]] == ["verifier_page", "lister_liens", "lire_formulaires",
                                                          "soumettre_formulaire"]
        assert not {"temperature", "top_p", "top_k", "tool_choice"} & payload.keys()  # refusés par les modèles 5.6
        self.requetes.append(payload)
        usage = {"input_tokens": 1000, "output_tokens": 100}
        if len(self.requetes) == 1:
            return {"stop_reason": "tool_use", "usage": usage, "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": "Je récupère les liens."},
                {"type": "tool_use", "id": "t1", "name": "lister_liens", "input": {"url": f"{self.base}/index.html"}}]}
        if len(self.requetes) == 2:
            # le tour précédent est renvoyé tel quel, réflexion comprise : l'API l'exige
            assert payload["messages"][1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
            assert payload["messages"][1]["content"][2]["type"] == "tool_use"
            liens = json.loads(payload["messages"][2]["content"][0]["content"])
            assert f"{self.base}/page1.html" in json.dumps(liens)
            chemins = ["/index.html", "/page1.html", "/page2.html", "/absent.html", "/protege/index.html"]
            return {"stop_reason": "tool_use", "usage": usage, "content": [
                {"type": "tool_use", "id": f"v{i}", "name": "verifier_page", "input": {"url": self.base + c}}
                for i, c in enumerate(chemins)]}
        assert len(payload["messages"][-1]["content"]) == 5
        return {"stop_reason": "end_turn", "usage": usage, "content": [{"type": "text", "text": SYNTHESE}]}


def dans_un_fil(fonction, *args, **kwargs):
    """Playwright (API synchrone) refuse de démarrer dans le fil où d'autres tests l'ont déjà lancé :
    le smoke test tourne dans son propre fil, comme dans Alfred."""
    sortie = {}

    def lancer():
        try:
            sortie["resultat"] = fonction(*args, **kwargs)
        except BaseException as exc:  # renvoyée au test
            sortie["erreur"] = exc
    fil = threading.Thread(target=lancer)
    fil.start()
    fil.join(120)
    if "erreur" in sortie:
        raise sortie["erreur"]
    return sortie["resultat"]


@pytest.fixture
def fausse_api(site, monkeypatch):
    api = FausseAPI(site)
    monkeypatch.setattr(providers, "post_json", api)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    return api


def test_regles_de_gravite():
    evaluer = smoke.evaluer_page
    assert [a["gravite"] for a in evaluer({"statut": 500}, "site.fr")[0]] == ["Bloquante"]
    anomalies, remarques, testee = evaluer({"statut": 401}, "site.fr")
    assert not testee and not anomalies and "protégée" in remarques[0]
    assert evaluer({"statut": 401}, "site.fr", avec_identifiants=True)[0][0]["gravite"] == "Majeure"
    assert evaluer({"statut": 404}, "site.fr")[0][0]["gravite"] == "Majeure"
    assert [a["gravite"] for a in evaluer({"statut": 200, "temps_ms": 4200}, "site.fr")[0]] == ["Mineure"]
    assert evaluer({"statut": 200, "temps_ms": 300}, "site.fr") == ([], [], True)


def test_smoke_complet(fausse_api, site, tmp_path):
    """Boucle en HTTP, vérifications réelles, bilan, rapport pour un PO et import Squash TM."""
    resultat = dans_un_fil(smoke.executer_smoke, f"{site}/index.html", 10, squash_projet="Recette / web",
                                    dossier_rapports=tmp_path, journal=lambda ligne: None)
    bilan = resultat["bilan"]
    assert len(fausse_api.requetes) == 3 and fausse_api.requetes[0]["model"] == "claude-haiku-5-5"
    assert bilan["verdict"] == "OK avec réserves"
    assert (bilan["pages_testees"], bilan["pages_conformes"]) == (4, 2)
    assert bilan["anomalies"] == {"Bloquante": 0, "Majeure": 2, "Mineure": 0}
    assert bilan["protegees"] == [f"{site}/protege/index.html"]
    rapport = (resultat["dossier"] / "rapport.html").read_text(encoding="utf-8")
    assert smoke.META_SECURITE in rapport and "<script" not in rapport  # un rapport n'exécute rien
    assert set(smoke.TARIFS) == {m["id"] for m in modeles.SUGGESTIONS["claude"]}  # coût estimé pour chaque modèle
    assert smoke.TARIFS["claude-fable-5-2"] == (8.00, 40.00)
    assert [m["id"] for m in modeles.SUGGESTIONS["claude"]][:4] == [
        "claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2"]
    assert all("output_config" not in requete for requete in fausse_api.requetes)  # Haiku garde son niveau par défaut
    assert "OK avec réserves" in rapport and "Corriger la page absente." in rapport
    assert "Relancer avec des identifiants" in rapport and "—" not in rapport
    assert len(list((resultat["dossier"] / "captures").glob("*.jpg"))) == 2

    from openpyxl import load_workbook
    classeur = load_workbook(resultat["dossier"] / resultat["fichiers"]["squash"])
    chemins = [ligne[1] for ligne in classeur["TEST_CASES"].iter_rows(min_row=2, values_only=True)]
    assert len(chemins) == 5 and all(c.startswith("/Recette \\/ web/") for c in chemins)


def test_smoke_avec_identifiants(fausse_api, site, tmp_path):
    resultat = dans_un_fil(smoke.executer_smoke, f"{site}/index.html", 10, identifiants="admin:secret",
                                    dossier_rapports=tmp_path, journal=lambda ligne: None)
    assert resultat["bilan"]["pages_testees"] == 5 and resultat["bilan"]["protegees"] == []
    assert "secret" not in json.dumps(fausse_api.requetes)  # le mot de passe n'est jamais envoyé au modèle


def test_adresse_et_cle_verifiees(monkeypatch):
    with pytest.raises(ValueError, match="http"):
        smoke.executer_smoke("ftp://site", client=object())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        smoke.ClientHTTP()


# --- Choix du modèle ---------------------------------------------------------------------

def test_modele_enregistre_sans_toucher_aux_cles(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=g\nANTHROPIC_API_KEY=a\nCLAUDE_MODEL=claude-haiku-5-5\n", encoding="utf-8")
    assert modeles.enregistrer("claude", "claude-sonnet-5-6", env) == "claude-sonnet-5-6"
    assert env.read_text(encoding="utf-8") == "GEMINI_API_KEY=g\nANTHROPIC_API_KEY=a\nCLAUDE_MODEL=claude-sonnet-5-6\n"
    assert smoke.modele_claude() == "claude-sonnet-5-6"
    for moteur, modele in (("claude", "Claude Sonnet"), ("claude", "x\nANTHROPIC_API_KEY=pirate"), ("autre", "abc")):
        with pytest.raises(ValueError):
            modeles.enregistrer(moteur, modele, env)
    assert "pirate" not in env.read_text(encoding="utf-8")


# --- Depuis le serveur et l'interface ------------------------------------------------------

@pytest.fixture
def alfred(tmp_path, monkeypatch):
    monkeypatch.delenv("ALFRED_MAITRE", raising=False)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-latest")
    (tmp_path / "cas_de_test").mkdir()
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=cle-de-test\n", encoding="utf-8")
    server = AlfredServer(("127.0.0.1", 0), tmp_path / "cas_de_test", tmp_path / "rapports", env_path=tmp_path / ".env")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def request(server, method, path, body=None):
    import http.client
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    connection.request(method, path, body=json.dumps(body) if body is not None else None,
                       headers={"Content-Type": "application/json"} if body is not None else {})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    if response.getheader("Content-Type", "").startswith("application/json"):
        return response.status, json.loads(data)
    return response.status, (data, dict(response.getheaders()))


def attendre_fin(server, job_id, delai=90):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        status, data = request(server, "GET", f"/api/smoke/{job_id}")
        assert status == 200
        if data["statut"] != "en_cours":
            return data
        time.sleep(0.3)
    raise AssertionError("smoke test trop long")


def test_api_modele(alfred, fausse_api):
    status, data = request(alfred, "GET", "/api/status")
    assert [m["id"] for m in data["modeles"]["claude"]][:2] == ["claude-haiku-5-5", "claude-sonnet-5-6"]
    status, data = request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "claude-sonnet-5-6"})
    assert status == 200 and data["providers"]["claude"]["model"] == "claude-sonnet-5-6"
    assert alfred.env_path.read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=cle-de-test\nCLAUDE_MODEL=claude-sonnet-5-6\n"
    assert request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "pas valide !"})[0] == 400


def test_api_smoke(alfred, fausse_api, site):
    status, job = request(alfred, "POST", "/api/smoke", {"url": f"{site}/index.html", "max_pages": 10,
                                                        "squash_projet": "Recette"})
    assert status == 201, job
    data = attendre_fin(alfred, job["id"])
    assert data["statut"] == "termine" and data["verdict"] == "OK avec réserves", data
    assert data["pages_verifiees"] == 5 and data["modele"] == "claude-haiku-5-5"
    status, (page, _) = request(alfred, "GET", data["fichiers"]["rapport"])
    assert status == 200 and "Rapport de test" in page.decode()
    status, (_, entetes) = request(alfred, "GET", data["fichiers"]["squash"])
    assert status == 200 and "attachment" in entetes["Content-Disposition"]
    capture = next((alfred.smoke.jobs[job["id"]].dossier / "captures").glob("*.jpg")).name
    assert request(alfred, "GET", f"/smoke/{job['id']}/captures/{capture}")[0] == 200
    for chemin in (f"/smoke/{job['id']}/../../.env", f"/smoke/{job['id']}/%2e%2e/.env", "/smoke/20000101-000000/rapport.html"):
        assert request(alfred, "GET", chemin)[0] == 404


def test_api_smoke_refus(alfred, monkeypatch):
    assert request(alfred, "POST", "/api/smoke", {"url": "pas une adresse"})[0] == 400
    assert request(alfred, "POST", "/api/smoke", {"url": "https://site.fr", "identifiant": "admin"})[0] == 400
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    status, data = request(alfred, "POST", "/api/smoke", {"url": "https://site.fr"})
    assert status == 400 and "ANTHROPIC_API_KEY" in data["error"]


def test_un_seul_test_a_la_fois(alfred, monkeypatch):
    """Pendant un smoke test, ni mission ni second smoke test ; l'arrêt est pris en compte."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    lache = threading.Event()

    def lent(url, max_pages, arret=None, journal=print, **_):
        journal("Je patiente.")
        while not lache.is_set() and not arret.is_set():
            time.sleep(0.05)
        raise smoke.ArretDemande("Test arrêté à votre demande.")

    alfred.smoke.runner = lent
    status, job = request(alfred, "POST", "/api/smoke", {"url": "https://site.fr"})
    assert status == 201
    assert request(alfred, "POST", "/api/smoke", {"url": "https://site.fr"})[0] == 409
    status, data = request(alfred, "POST", "/api/missions", {"case": "x", "provider": "scripted"})
    assert status == 409 and "smoke test" in data["error"]
    assert alfred.mission_en_cours()  # l'arrêt automatique attend la fin du test
    assert request(alfred, "POST", f"/api/smoke/{job['id']}/stop", {})[0] == 202
    assert attendre_fin(alfred, job["id"])["statut"] == "arrete"


def test_interface_modele_et_smoke(alfred, fausse_api, site, pw_page):
    pw_page.goto(alfred.url)
    pw_page.locator("label", has_text="Claude").first.click()
    liste = pw_page.locator("#option-modele")
    expect(liste).to_be_visible()
    expect(liste).to_have_value("claude-haiku-5-5")
    liste.select_option("claude-sonnet-5-6")
    expect(pw_page.locator("#ligne-modele")).to_be_visible()
    pw_page.wait_for_function("() => window.Alfred.etat.statut.providers.claude.model === 'claude-sonnet-5-6'")
    assert "CLAUDE_MODEL=claude-sonnet-5-6" in alfred.env_path.read_text(encoding="utf-8")
    pw_page.locator("label", has_text="Gemini").first.click()
    expect(liste).to_have_value("gemini-flash-latest")

    pw_page.click("#bouton-smoke")
    expect(pw_page.locator("#smoke-message")).to_contain_text("claude-sonnet-5-6")
    pw_page.fill("#smoke-url", f"{site}/index.html")
    pw_page.fill("#smoke-max", "10")
    pw_page.click("#smoke-lancer")
    expect(pw_page.locator("#smoke-verdict")).to_contain_text("OK avec réserves", timeout=60_000)
    expect(pw_page.locator("#smoke-synthese")).to_contain_text("le site est utilisable".capitalize())
    lien = pw_page.locator("#smoke-liens a", has_text="Ouvrir le rapport")
    assert lien.get_attribute("href").endswith("/rapport.html")
    expect(pw_page.locator("#smoke-lancer")).to_be_visible()
    assert fausse_api.requetes[0]["model"] == "claude-sonnet-5-6"
    assert pw_page.evaluate("window.Alfred.Adresses.lire()") == [f"{site}/index.html"]  # proposée la prochaine fois


def test_smoke_avec_fable(fausse_api, site, tmp_path, monkeypatch):
    """Fable 5.2 : sa réflexion est ramenée au niveau « medium », et le coût est estimé à son tarif."""
    monkeypatch.delenv("ALFRED_EFFORT", raising=False)
    resultat = dans_un_fil(smoke.executer_smoke, f"{site}/index.html", 10, dossier_rapports=tmp_path,
                           journal=lambda ligne: None, modele="claude-fable-5-2")
    assert fausse_api.requetes and all(requete["model"] == "claude-fable-5-2" for requete in fausse_api.requetes)
    assert all(requete["output_config"] == {"effort": "medium"} for requete in fausse_api.requetes)
    rapport = (resultat["dossier"] / "rapport.html").read_text(encoding="utf-8")
    assert "claude-fable-5-2" in rapport and "non estimé" not in rapport


def test_smoke_demande_declinee(site, tmp_path, monkeypatch):
    """Le modèle décline la mission (filtre de sécurité) : son début de réponse est écarté, et le journal dit pourquoi."""
    def decline(url, headers, payload, timeout=60, retries=3):
        return {"stop_reason": "refusal", "usage": {"input_tokens": 900, "output_tokens": 12},
                "stop_details": {"type": "refusal", "category": "cyber", "explanation": "This request was declined."},
                "content": [{"type": "text", "text": "SYNTHÈSE : Le site est"}]}
    monkeypatch.setattr(providers, "post_json", decline)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    journal = []
    resultat = dans_un_fil(smoke.executer_smoke, f"{site}/index.html", 10, dossier_rapports=tmp_path,
                           journal=journal.append, modele="claude-fable-5-2")
    assert resultat["bilan"]["verdict"] == "Non concluant" and resultat["synthese"] == ""
    assert any("Demande déclinée par un filtre de sécurité du modèle (catégorie « cyber »)" in ligne and "autre modèle" in ligne for ligne in journal)
    assert not any("incomplète" in ligne for ligne in journal)
    assert "Synthèse non disponible." in (resultat["dossier"] / "rapport.html").read_text(encoding="utf-8")
