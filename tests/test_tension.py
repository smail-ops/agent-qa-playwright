"""Test de tension : mesures vérifiées contre des serveurs locaux au comportement connu, sans Internet ni IA."""

import http.client
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import expect

from agent import tension
from alfred.server import AlfredServer


class SiteConnu(BaseHTTPRequestHandler):
    """Répond en 200 ms, note combien de visiteurs sont servis en même temps et ce qui a été demandé."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        site = self.server
        with site.verrou:
            site.demandes.append((self.path, dict(self.headers)))
            site.visiteurs.add(self.client_address)
            site.presents += 1
            site.maximum = max(site.maximum, site.presents)
            numero = len(site.demandes)
        time.sleep(site.attente_s)
        with site.verrou:
            site.presents -= 1
        statut = site.statut(self.path, numero)
        corps = ('<a href="/a">A</a><a href="/b">B</a><a href="/logout">Quitter</a><a href="/panier/ajout">+</a>'
                 '<a href="/liste?supprimer=1">X</a><a href="/doc.pdf">PDF</a><a href="https://example.com/">Ailleurs</a>'
                 '<a href="/casse">Cassée</a>').encode()
        self.send_response(statut)
        if statut == 302:
            self.send_header("Location", "https://example.com/")
        self.send_header("Set-Cookie", "session=abc; Path=/")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


@pytest.fixture
def site():
    class Serveur(ThreadingHTTPServer):
        request_queue_size = 128
        daemon_threads = True

        def handle_error(self, *args):
            pass
    serveur = Serveur(("127.0.0.1", 0), SiteConnu)
    serveur.verrou, serveur.demandes, serveur.presents, serveur.maximum = threading.Lock(), [], 0, 0
    serveur.visiteurs = set()
    serveur.attente_s = 0.2
    serveur.statut = lambda chemin, numero: 404 if chemin == "/casse" else 200
    serveur.url = f"http://127.0.0.1:{serveur.server_port}/"
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield serveur
    serveur.shutdown()
    serveur.server_close()


def muet(_):
    pass


@pytest.fixture
def rapide(monkeypatch):
    """Des paliers courts pour les tests ; la vraie limite (5 s) est vérifiée à part."""
    controle = tension.verifier_demande
    monkeypatch.setattr(tension, "verifier_demande", lambda url, u, d, a: (*controle(url, u, 5, a)[:2], d, controle(url, u, 5, a)[3]))


# --- Garde-fous ----------------------------------------------------------------------------

def test_autorisation_obligatoire_hors_de_cet_ordinateur():
    for url in ("https://site.fr", "http://192.168.1.10", "http://localhost.pirate.fr", "http://127.0.0.1.nip.io"):
        assert not tension.est_local(url)
        with pytest.raises(ValueError, match="autorisé"):
            tension.verifier_demande(url, 10, 10, " ")
    for url in ("http://localhost:8000", "http://127.0.0.1:9", "http://[::1]:80/"):
        assert tension.est_local(url)
        tension.verifier_demande(url, 100, 10, None)
    assert tension.verifier_demande("https://site.fr", 100, 10, "Zoé  Martin, 5 janvier")[3] == "Zoé Martin, 5 janvier"


def test_limites_de_la_demande():
    for utilisateurs, duree in ((101, 10), (0, 10), ("x", 10), (10, 4), (10, 61)):
        with pytest.raises(ValueError):
            tension.verifier_demande("http://localhost", utilisateurs, duree, None)
    with pytest.raises(ValueError, match="http"):
        tension.verifier_demande("file:///etc/passwd", 1, 10, None)
    assert tension.paliers_pour(100) == [1, 5, 10, 25, 50, 100]
    assert tension.paliers_pour(30) == [1, 5, 10, 25, 30] and tension.paliers_pour(1) == [1]


def test_reperage_prudent(site):
    """Jamais de lien qui déconnecte, supprime ou commande ; les pages déjà cassées sont écartées et signalées."""
    pages, remarques = tension.reperer_pages(site.url, None, tension.Visiteur(site.url, compresse=False))
    assert [tension._chemin(p) for p in pages] == ["/", "/a", "/b"]
    assert len(remarques) == 1 and "/casse" in remarques[0] and "404" in remarques[0]
    demandes = {chemin for chemin, _ in site.demandes}
    assert demandes == {"/", "/a", "/b", "/casse"}
    with pytest.raises(ValueError, match="même site"):
        tension.reperer_pages(site.url, ["https://example.com/"], tension.Visiteur(site.url))
    site.statut = lambda chemin, numero: 302
    with pytest.raises(ValueError, match="redirige"):
        tension.reperer_pages(site.url, None, tension.Visiteur(site.url))


# --- Mesures -------------------------------------------------------------------------------

def test_cent_utilisateurs_vraiment_simultanes(site, rapide, tmp_path):
    """Sans pause de lecture, le serveur doit voir 100 visiteurs à la fois, et Alfred mesurer ses 200 ms."""
    site.statut = lambda chemin, numero: 200
    resultat = tension.executer_tension(site.url, 100, 3, ["/a"], dossier_rapports=tmp_path, journal=muet, pause_s=0)
    assert len(site.visiteurs) == 101  # 100 visiteurs, une connexion chacun, et celle du repérage
    assert 80 <= site.maximum <= 100  # quelques-uns sont toujours entre deux pages
    paliers = resultat["paliers"]
    assert [p["utilisateurs"] for p in paliers] == [1, 5, 10, 25, 50, 100]
    for p in paliers:
        assert 195 <= p["mediane_ms"] <= (330 if p["utilisateurs"] <= 25 else 600), p
    assert 4 <= paliers[0]["par_seconde"] <= 5.1  # un visiteur, 200 ms par page
    assert sum(p["demandes"] for p in paliers) == len(site.demandes) - 2  # moins les deux visites de repérage
    assert resultat["bilan"]["verdict"] == "OK" and resultat["bilan"]["fluide_jusqua"] == 100
    entetes = site.demandes[-1][1]
    assert entetes["User-Agent"].startswith("Alfred-QA") and entetes["Cookie"] == "session=abc"


def test_arret_automatique_sur_erreurs(site, rapide, tmp_path, monkeypatch):
    monkeypatch.setattr(tension, "OBSERVATION_S", 0.5)
    site.attente_s = 0.02
    site.statut = lambda chemin, numero: 500 if site.maximum >= 8 and numero % 3 == 0 else 200
    resultat = tension.executer_tension(site.url, 100, 3, ["/a"], dossier_rapports=tmp_path, journal=muet, pause_s=0.02)
    bilan = resultat["bilan"]
    assert bilan["verdict"] == "KO" and bilan["raison_arret"] == "erreurs" and bilan["rupture_a"] < 100
    assert "HTTP 500" in bilan["synthese"] and "arrêté" in bilan["synthese"]
    rapport = (resultat["dossier"] / "rapport.html").read_text(encoding="utf-8")
    assert "Paliers non joués" in rapport and "—" not in rapport


def test_site_qui_limite_les_demandes(site, rapide, tmp_path):
    """HTTP 429 : le site se protège. On s'arrête tout de suite, et ce n'est pas un KO."""
    site.attente_s = 0
    site.statut = lambda chemin, numero: 429 if numero > 15 else 200
    resultat = tension.executer_tension(site.url, 100, 2, ["/a"], dossier_rapports=tmp_path, journal=muet, pause_s=0.1)
    assert resultat["bilan"]["verdict"] == "Non concluant" and resultat["bilan"]["raison_arret"] == "limite"
    assert len(site.demandes) < 60


def test_arret_demande_garde_les_mesures(site, rapide, tmp_path):
    arret = threading.Event()
    threading.Timer(3, arret.set).start()
    site.statut = lambda chemin, numero: 200
    debut = time.monotonic()
    resultat = tension.executer_tension(site.url, 100, 2, ["/a"], dossier_rapports=tmp_path, journal=muet, arret=arret)
    assert time.monotonic() - debut < 8
    assert resultat["bilan"]["verdict"] == "Non concluant" and "votre demande" in resultat["phrase"]
    assert (resultat["dossier"] / "rapport.html").is_file()


def test_page_de_depart_en_erreur(site):
    site.statut = lambda chemin, numero: 503
    with pytest.raises(ValueError, match="un seul visiteur"):
        tension.executer_tension(site.url, journal=muet)
    site.statut = lambda chemin, numero: 401
    with pytest.raises(ValueError, match="identifiant"):
        tension.executer_tension(site.url, journal=muet)
    with pytest.raises(ValueError, match="connexion refusée|connexion impossible|pas de réponse"):
        tension.executer_tension("http://127.0.0.1:9/", journal=muet)


# --- Verdict -------------------------------------------------------------------------------

class SiteQuiRaccroche(BaseHTTPRequestHandler):
    """Comme « python -m http.server » : HTTP/1.0, la connexion est fermée après chaque page."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.hotes.append(self.headers.get("Host"))
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<p>Bonjour</p>")


def test_un_nom_a_deux_adresses_n_est_cherche_qu_une_fois(monkeypatch):
    """Sous Windows, « localhost » donne d'abord une adresse où personne n'écoute : chaque connexion y perdait
    environ 2 secondes, et le test mesurait ce délai au lieu du site (2,1 s lus pour un site qui répond en 22 ms)."""
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), SiteQuiRaccroche)
    serveur.hotes = []
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    port = serveur.server_port
    vraie = socket.getaddrinfo

    def deux_adresses(hote, *args, **kwargs):
        if hote == "monsite.test":  # la première adresse ne répond pas, la seconde est la bonne
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", port)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        return vraie(hote, *args, **kwargs)

    tentatives = []

    class Espion(socket.socket):
        def connect(self, adresse):
            tentatives.append(adresse[0])
            return super().connect(adresse)

    monkeypatch.setattr(socket, "getaddrinfo", deux_adresses)
    monkeypatch.setattr(socket, "socket", Espion)
    tension.oublier_les_adresses()
    try:
        visiteur = tension.Visiteur(f"http://monsite.test:{port}/")
        for _ in range(4):
            statut, erreur, corps, _ = visiteur.ouvrir(f"http://monsite.test:{port}/")
            assert (statut, erreur, corps) == (200, "", b"<p>Bonjour</p>")
        autre = tension.Visiteur(f"http://monsite.test:{port}/")  # un autre utilisateur simulé du même test
        assert autre.ouvrir(f"http://monsite.test:{port}/")[0] == 200
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert tentatives.count("127.0.0.2") == 1  # essayée une fois, puis plus jamais
    assert tentatives.count("127.0.0.1") >= 5
    assert set(serveur.hotes) == {f"monsite.test:{port}"}  # le site reçoit toujours son nom


def test_un_nom_dont_la_premiere_adresse_repond_reste_un_nom(monkeypatch):
    """Un site servi par plusieurs machines : on ne les ramène pas toutes à une seule, la charge s'y répartit."""
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), SiteQuiRaccroche)
    port = serveur.server_port
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", port))])
    tension.oublier_les_adresses()
    try:
        assert tension._adresse_qui_repond("monsite.test", port) == "monsite.test"
    finally:
        serveur.server_close()
        tension.oublier_les_adresses()


def test_un_nom_a_une_seule_adresse_n_est_pas_essaye(monkeypatch):
    """Le cas ordinaire : aucune connexion de plus vers le site."""
    essais = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.2", 9))])
    monkeypatch.setattr(socket, "socket", lambda *args, **kwargs: essais.append(args))
    tension.oublier_les_adresses()
    assert tension._adresse_qui_repond("monsite.test", 9) == "monsite.test" and essais == []
    tension.oublier_les_adresses()


def test_chaque_test_de_tension_recherche_l_adresse(site):
    """Entre deux tests, le site a pu être relancé autrement : l'adresse retenue ne survit pas au test."""
    tension._ADRESSES["monsite.test", 80] = "127.0.0.2"
    site.statut = lambda chemin, numero: 503
    with pytest.raises(ValueError, match="un seul visiteur"):
        tension.executer_tension(site.url, journal=muet)
    assert ("monsite.test", 80) not in tension._ADRESSES


def palier(utilisateurs, p95, taux=0.0, demandes=200):
    p = {"utilisateurs": utilisateurs, "demandes": demandes, "p95_ms": p95, "mediane_ms": p95, "max_ms": p95,
         "erreurs": round(demandes * taux), "taux_erreur": taux, "par_seconde": 1,
         "types_erreur": {"HTTP 503": round(demandes * taux)} if taux else {}}
    p["etat"] = tension.classer(p, {"p95_ms": 200})
    return p


def test_regles_du_verdict():
    assert tension.centile([10, 20, 30, 40], 50) == 20 and tension.centile(list(range(1, 101)), 95) == 95
    assert tension.centile([], 95) is None
    etats = [palier(10, p95, taux)["etat"] for p95, taux in
             ((200, 0), (450, 0), (501, 0), (2001, 0), (200, .02), (200, .10), (10_001, 0))]
    assert etats == ["fluide", "fluide", "ralenti", "degrade", "degrade", "rupture", "rupture"]
    assert palier(1, 200, 0.05, demandes=20)["etat"] == "fluide"  # une seule erreur isolée ne prouve rien
    prevus = [1, 50, 100]
    bilan = tension.faire_bilan([palier(1, 200), palier(50, 300), palier(100, 900)], None, prevus)
    assert (bilan["verdict"], bilan["fluide_jusqua"], bilan["probleme_a"]) == ("OK avec réserves", 50, 100)
    assert "900 ms, contre 200 ms" in bilan["synthese"]
    assert tension.faire_bilan([palier(1, 200, .5)], "erreurs", prevus)["verdict"] == "Non concluant"
    assert tension.secondes(2000) == "2 s" and tension.secondes(1234) == "1,2 s" and tension.pourcent(.035) == "3,5 %"


# --- Depuis le serveur et l'interface ------------------------------------------------------

@pytest.fixture
def alfred(tmp_path, monkeypatch):
    monkeypatch.setenv("ALFRED_MAITRE", "Smail")
    (tmp_path / "cas_de_test").mkdir()
    server = AlfredServer(("127.0.0.1", 0), tmp_path / "cas_de_test", tmp_path / "rapports", env_path=tmp_path / ".env")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.tension.arreter()
    server.shutdown()
    server.server_close()


def request(server, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=30)
    connection.request(method, path, body=json.dumps(body) if body is not None else None,
                       headers={"Content-Type": "application/json"} if body is not None else {})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, json.loads(data) if "json" in response.getheader("Content-Type", "") else data


def test_api_tension(alfred, site):
    site.statut = lambda chemin, numero: 200
    assert request(alfred, "POST", "/api/tension", {"url": "https://site.fr"})[0] == 400
    assert request(alfred, "POST", "/api/tension", {"url": site.url, "utilisateurs": 500})[0] == 400
    assert not site.demandes  # rien n'est envoyé avant les contrôles
    status, job = request(alfred, "POST", "/api/tension", {"url": site.url, "utilisateurs": 5, "duree": 5, "pages": "/a\n/b"})
    assert status == 201 and job["paliers_prevus"] == [1, 5]
    assert request(alfred, "POST", "/api/tension", {"url": site.url})[0] == 409
    assert request(alfred, "POST", "/api/smoke", {"url": site.url})[0] == 409
    status, data = request(alfred, "POST", "/api/missions", {"case": "x", "provider": "scripted"})
    assert status == 409 and "tension" in data["error"]
    assert alfred.mission_en_cours()
    fin = time.monotonic() + 40
    while (data := request(alfred, "GET", f"/api/tension/{job['id']}")[1])["statut"] == "en_cours":
        assert time.monotonic() < fin
        time.sleep(0.3)
    assert data["statut"] == "termine" and data["verdict"] == "OK", data
    assert request(alfred, "GET", data["fichiers"]["rapport"])[0] == 200
    assert request(alfred, "GET", f"/tension/{job['id']}/%2e%2e/.env")[0] == 404
    assert request(alfred, "GET", f"/api/smoke/{job['id']}")[0] == 404


def test_interface_tension(alfred, pw_page):
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-tension")
    expect(pw_page.locator("#tension-bloc-autorisation")).to_be_hidden()
    pw_page.fill("#tension-url", "https://site.fr")
    expect(pw_page.locator("#tension-bloc-autorisation")).to_be_visible()
    pw_page.click("#tension-lancer")
    expect(pw_page.locator("#tension-message")).to_contain_text("autorisé")
    assert not alfred.tension.jobs
    pw_page.select_option("#tension-utilisateurs", "10")
    pw_page.select_option("#tension-duree", "10")
    pw_page.click("#tension-demo")
    expect(pw_page.locator("#tension-paliers tr[data-etat='direct']")).to_have_count(1, timeout=10_000)
    expect(pw_page.locator("#tension-verdict")).to_contain_text("OK : le site reste fluide jusqu'à 10", timeout=60_000)
    expect(pw_page.locator("#tension-paliers tr[data-etat='fluide']")).to_have_count(3)
    assert pw_page.locator("#tension-liens a").get_attribute("href").endswith("/rapport.html")
