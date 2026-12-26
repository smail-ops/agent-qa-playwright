"""Audit d'un site et test de stabilité : sans clé d'API ni Internet.

Un petit site local, aux défauts connus, existe en deux versions. L'audit doit trouver ces défauts et
pas d'autres, puis dire exactement ce qui a changé entre les deux versions.
"""

import http.client
import json
import random
import shutil
import struct
import threading
import time
import zlib
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import expect

from agent import audit, controles
from alfred import stabilite
from alfred.server import AlfredServer

PROJET = Path(__file__).resolve().parent.parent


def image_lourde(cote=500):
    hasard = random.Random(1)
    lignes = b"".join(b"\0" + bytes(hasard.randrange(256) for _ in range(3 * cote)) for _ in range(cote))
    bloc = lambda nom, contenu: struct.pack(">I", len(contenu)) + nom + contenu + struct.pack(">I", zlib.crc32(nom + contenu))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", cote, cote, 8, 2, 0, 0, 0)) + bloc(b"IDAT", zlib.compress(lignes)) + bloc(b"IEND", b"")


IMAGE = image_lourde()
TETE = ('<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{}</title>'
        '<style>body{{font-family:sans-serif;margin:20px;background:#fff;color:#222}}a:focus-visible,button:focus-visible{{outline:3px solid blue}}</style>'
        '</head><body><nav><a href="/">Accueil</a> <a href="/catalogue">Catalogue</a> <a href="/defauts">Défauts</a> <a href="/logout">Quitter</a></nav>')
LISTE = "d=>{l.innerHTML=d.map(p=>'<p>'+p+'</p>').join('')}"


def pages(version):
    ancien = version == 1
    return {
        "/": TETE.format("Accueil") + '<h1>Bienvenue</h1><button style="background:' + ("#0a5" if ancien else "#a0a")
             + ';color:#fff;padding:20px">Commander</button><p>Visite <span id=h></span></p><script>h.textContent=Math.random()</script></body></html>',
        "/catalogue": TETE.format("Catalogue") + "<h1>Catalogue</h1><div id=l>" + ("" if ancien else "Chargement…") + "</div><script>"
             + "fetch('/api/produits?jeton=SECRET').then(r=>" + ("r.json()" if ancien else "{if(!r.ok)throw 0;return r.json()}") + ").then(" + LISTE + ")"
             + ("" if ancien else ".catch(()=>{l.textContent='Le catalogue est indisponible, réessayez plus tard.'})")
             + ";fetch('/api/visite',{method:'POST'}).catch(()=>{})</script></body></html>",
        "/defauts": '<!DOCTYPE html><html><head><meta charset="utf-8"><title></title><style>*:focus{outline:none!important}</style></head><body><h3>Titre</h3>'
             '<img src="/img.png" width=200 height=200><img src="/img.png" alt="" width=20 height=20><p style="color:#aaa;background:#fff">Texte pâle</p>'
             '<p style="color:#767676;background:#fff">Texte limite</p><p style="color:#fff;background:linear-gradient(red,blue)">Sur un dégradé</p>'
             '<input name="email"><label>Ville <input name="ville"></label><button></button><div onclick="alert(1)">Cliquez</div>'
             '<a href="/">Un</a> <a href="/catalogue">Deux</a><iframe srcdoc="x" width=50 height=50></iframe>'
             + ("" if ancien else '<img src="/img.png" width=100 height=100>') + "</body></html>",
        "/piege": TETE.format("Piège") + "<h1>Piège</h1><button id=p>Coincé</button><button>Après</button><script>p.onkeydown=e=>{if(e.key==='Tab')e.preventDefault()}</script></body></html>",
        "/lourde": TETE.format("Lourde") + "<div id=pub></div><h1>Page lourde</h1><div style='height:600px;background:#eee'>Un grand bloc</div><script>"
             "setTimeout(()=>{pub.style.height='300px'},300);setTimeout(()=>{const t=performance.now();while(performance.now()-t<900);},500)</script></body></html>",
    }


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def envoyer(self, statut, type_mime, corps):
        self.send_response(statut)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.ecritures += 1
        self.envoyer(200, "application/json", b"{}")

    def do_GET(self):
        chemin = self.path.split("?")[0]
        self.server.vus.append(self.path)
        if chemin == "/api/produits":
            time.sleep(0.02 if self.server.version == 1 else 0.25)
            return self.envoyer(200, "application/json", json.dumps(["Table", "Chaise", "Lampe"]).encode())
        if chemin == "/img.png":
            return self.envoyer(200, "image/png", IMAGE)
        contenu = pages(self.server.version).get(chemin)
        self.envoyer(200 if contenu else 404, "text/html; charset=utf-8", (contenu or "absent").encode())


class Serveur(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True

    def handle_error(self, *args):
        pass


def servir(gestionnaire, **attributs):
    serveur = Serveur(("127.0.0.1", 0), gestionnaire)
    for nom, valeur in attributs.items():
        setattr(serveur, nom, valeur)
    serveur.url = f"http://127.0.0.1:{serveur.server_port}/"
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    return serveur


def dans_un_fil(fonction, *args, **kwargs):
    """L'audit lance son propre Playwright : comme dans Alfred, il tourne dans un fil à part."""
    sortie = {}

    def lancer():
        try:
            sortie["resultat"] = fonction(*args, **kwargs)
        except BaseException as exc:  # renvoyée au test
            sortie["erreur"] = exc
    fil = threading.Thread(target=lancer)
    fil.start()
    fil.join(240)
    if "erreur" in sortie:
        raise sortie["erreur"]
    return sortie["resultat"]


@pytest.fixture(scope="module")
def deux_audits(tmp_path_factory):
    """Un audit de la version 1, puis un de la version 2 : une seule fois pour tous les tests."""
    dossier = tmp_path_factory.mktemp("audits")
    site = servir(Site, version=1, vus=[], ecritures=0)
    avant = audit.CHARGEMENTS, controles.REPETITIONS_API
    audit.CHARGEMENTS, repetitions = 2, controles.mesurer_api.__defaults__
    controles.mesurer_api.__defaults__ = (6, None)
    try:
        resultats = []
        for version in (1, 2):
            site.version = version
            r = dans_un_fil(audit.executer_audit, site.url, dossier_rapports=dossier, journal=lambda _: None)
            r["donnees"] = json.loads((r["dossier"] / "resultats.json").read_text(encoding="utf-8"))
            r["html"] = (r["dossier"] / "rapport.html").read_text(encoding="utf-8")
            resultats.append(r)
            time.sleep(1.1)  # deux dossiers distincts
        yield site, *resultats
    finally:
        audit.CHARGEMENTS, controles.REPETITIONS_API = avant
        controles.mesurer_api.__defaults__ = repetitions
        site.shutdown()


# --- Audit complet ---------------------------------------------------------------------------

def test_defauts_connus_trouves_et_pas_d_autres(deux_audits):
    _, premier, _ = deux_audits
    trouves = {}
    for p in premier["donnees"]["problemes"]:
        trouves.setdefault((p["page"], p["controle"]), {})[p["regle"]] = p.get("nombre")
    assert trouves[("/defauts", "accessibilite")] == {
        "image-sans-texte": 1, "champ-sans-etiquette": 1, "bouton-sans-nom": 1, "clavier-impossible": 1, "contraste": 1,
        "focus-invisible": 5, "langue": 1, "titre-page": 1, "titre-principal": 1, "cadre-sans-titre": 1}
    assert trouves[("/", "accessibilite")] == {"contraste": 1}  # blanc sur vert clair : 3,1
    assert ("/catalogue", "accessibilite") not in trouves
    assert set(trouves[("/defauts", "front")]) == {"lcp-mobile"}  # 750 ko d'image en réseau lent
    fiche = next(p for p in premier["donnees"]["pages"] if p["page"] == "/defauts")
    assert 3500 <= fiche["front"]["mobile"]["lcp"] <= 5500 and fiche["front"]["ordinateur"]["note"] == "Bon"
    assert fiche["a11y"]["non_mesures"] == 1  # le texte sur un dégradé est signalé, pas deviné
    assert premier["bilan"]["verdict"] == "OK avec réserves" and premier["comparaison"] is None


def test_pannes_simulees(deux_audits):
    """La version 1 plante quand son API tombe ; la version 2 affiche un message et un signe de chargement."""
    _, premier, second = deux_audits
    effets = [{e["scenario"]: e["effet"] for e in next(p for p in r["donnees"]["pages"] if p["page"] == "/catalogue")["chaos"]} for r in (premier, second)]
    assert effets == [{"panne": "plantage", "coupure": "plantage", "lenteur": "sans-indicateur"},
                      {"panne": "message", "coupure": "message", "lenteur": "indicateur"}]


def test_comparaison_des_deux_versions(deux_audits):
    _, premier, second = deux_audits
    c = second["comparaison"]
    assert c["reference"]["id"] == premier["dossier"].name and c["tendance"] == "Mitigé"
    assert sorted((p["page"], p["regle"]) for p in c["corriges"]) == [
        ("/", "contraste"), ("/catalogue", "coupure"), ("/catalogue", "lenteur"), ("/catalogue", "panne")]
    assert c["nouveaux"] == []
    assert [(v["constat"], v["avant"], v["apres"]) for v in c["evolutions"]] == [("Image sans texte de remplacement", 1, 2)]
    api = next(v for v in c["vitesses"] if v["type"] == "api")
    assert api["nom"] == "/api/produits?jeton" and api["avant"] < 60 and 240 <= api["apres"] <= 330
    assert [v["page"] for v in c["visuel"]] == ["/", "/defauts"]  # /catalogue finit pareil, le nombre au hasard est ignoré
    assert c["visuel"][0]["part"] < 5
    assert "4 problèmes corrigés" in second["synthese"] and "fois plus lente" in second["synthese"]
    assert "Maintenant, différences en rouge" in second["html"] and "—" not in second["html"]
    assert audit.META_SECURITE in second["html"] and "<script" not in second["html"]  # un rapport n'exécute rien


def test_rien_de_dangereux_ni_de_secret(deux_audits):
    site, premier, second = deux_audits
    assert not any("logout" in chemin for chemin in site.vus)
    visites = sum(chemin == "/catalogue" for chemin in site.vus)
    assert site.ecritures <= visites  # la page écrit une fois par visite, Alfred ne rejoue jamais ces appels
    for r in (premier, second):
        assert "SECRET" not in r["html"] and "SECRET" not in json.dumps(r["donnees"])


def test_reference_choisie(deux_audits, tmp_path):
    _, premier, second = deux_audits
    dossier = premier["dossier"].parent
    assert [a["id"] for a in audit.lister_audits(dossier)] == [second["dossier"].name, premier["dossier"].name]
    assert audit.trouver_reference(dossier, premier["donnees"]["url"], None)["id"] == second["dossier"].name
    assert audit.trouver_reference(dossier, "https://autre.fr", None) is None
    assert audit.trouver_reference(dossier, "https://autre.fr", premier["dossier"].name)["id"] == premier["dossier"].name
    assert audit.trouver_reference(dossier, premier["donnees"]["url"], "aucune") is None
    for mauvaise in ("../../etc", "20200101-000000"):
        with pytest.raises(ValueError, match="introuvable"):
            audit.trouver_reference(dossier, "https://autre.fr", mauvaise)


def test_une_tache_longue_pas_encore_remise_a_l_observateur_est_comptee(pw_page, demo_url):
    """Le navigateur remet une tâche longue à l'observateur un peu après sa fin. Quand l'audit lit ses mesures juste
    à ce moment (la page était figée à son arrivée), la tâche doit compter quand même : sinon « page figée » manque
    au rapport, comme vu sous Windows avec un processeur ralenti."""
    pw_page.add_init_script("""(() => {  // un observateur à qui le navigateur n'a encore rien remis : tout attend dans son tampon
      window.__observateurs = [];
      window.PerformanceObserver = class {
        constructor(rappel) { this.rappel = rappel; this.tampon = []; window.__observateurs.push(this); }
        observe(options) { this.type = options.type; }
        takeRecords() { const entrees = this.tampon; this.tampon = []; return entrees; }
      };
    })()""")
    pw_page.add_init_script(controles._OBSERVER)
    pw_page.goto(f"{demo_url}/index.html")
    pw_page.evaluate("window.__observateurs.find(o => o.type === 'longtask').tampon.push({ duration: 250, startTime: 10 })")
    assert pw_page.evaluate(controles._LIRE_MESURES)["blocage"] == 200  # 250 ms de tâche, dont 200 au-delà des 50 tolérés
    assert pw_page.evaluate(controles._LIRE_MESURES)["blocage"] == 200  # lue deux fois, comptée une fois


def test_page_lourde_et_piege_clavier(tmp_path):
    site = servir(Site, version=1, vus=[], ecritures=0)
    try:
        r = dans_un_fil(audit.executer_audit, site.url, ["front", "accessibilite"], pages=["/lourde", "/piege", "/absente"],
                        dossier_rapports=tmp_path, journal=lambda _: None)
    finally:
        site.shutdown()
    d = json.loads((r["dossier"] / "resultats.json").read_text(encoding="utf-8"))
    regles = {(p["page"], p["regle"].split("-ordinateur")[0]): p["gravite"] for p in d["problemes"]}
    assert {("/lourde", r) for r in ("blocage", "blocage-mobile", "cls", "cls-mobile")} <= set(regles)
    assert regles[("/piege", "piege-clavier")] == "Bloquante" and r["bilan"]["verdict"] == "KO"
    assert any(p["page"] == "/absente" and p["controle"] == "base" for p in d["problemes"])


# --- Règles ----------------------------------------------------------------------------------

def test_regles_de_l_audit():
    assert controles.note_page({"lcp": 2500, "cls": 0.1, "blocage": 200}) == "Bon"
    assert controles.note_page({"lcp": 2501, "cls": 0, "blocage": 0}) == "À améliorer"
    assert controles.note_page({"lcp": None, "fcp": 900, "cls": 0.3, "blocage": 0}) == "Mauvais"
    assert controles.meme_famille("api.site.fr", "www.site.fr") and not controles.meme_famille("site.fr", "stats.com")
    assert not controles.meme_famille("a.co.uk", "b.co.uk") and not controles.meme_famille("10.0.0.1", "10.1.0.1")
    assert controles.nom_api("https://x.fr/api/clients?nom=Durand&page=2") == "/api/clients?nom&page"
    api = lambda **m: controles.etat_api({"erreurs": 0, "mediane": 50, "p95": 80, **m})  # noqa: E731
    assert [api(), api(p95=600, mediane=500), api(p95=1200), api(p95=400), api(erreurs=1), api(p95=None)] == [
        "Rapide", "Correct", "Lent", "Irrégulier", "En erreur", "Non mesuré"]
    juger = lambda obtenu, erreurs=(): controles.juger_effet("Menu\nTable\nChaise", obtenu, list(erreurs))  # noqa: E731
    assert juger("") == "page-blanche"
    assert juger("Menu\nService indisponible, réessayez") == "message"
    assert juger("Menu\nTypeError: undefined is not a function") == "technique"
    assert juger("Menu principal\nTable") == "silence"
    assert juger("Menu et reste de page", ["x is null"]) == "plantage"
    assert juger("Menu\nTable\nChaise", ["x"]) == "sans-effet"
    assert audit._ecart(1000, 1150, 200) is None and audit._ecart(1000, 1400, 200) == 40 and audit._ecart(2000, 1000, 200) == -50


def test_demandes_refusees():
    for url, choix, nombre in (("pas une adresse", None, 5), ("https://x.fr", [], 5), ("https://x.fr", ["inconnu"], 5), ("https://x.fr", None, 99)):
        with pytest.raises(ValueError):
            audit.verifier_demande(url, choix, nombre, None)


# --- Stabilité -------------------------------------------------------------------------------

def passage(statut="PASS", lieu="", duree=10, utile=True, repare=False):
    return {"statut": statut, "utile": utile, "duree_s": duree, "lieu": lieu, "repare": repare}


def test_conclusions_de_stabilite():
    conclure = lambda *p: stabilite.conclure(list(p), 5)  # noqa: E731
    assert conclure(*[passage()] * 5)["phrase"] == "Test stable : réussi 5 fois sur 5."
    instable = conclure(passage(), passage("FAIL", "Panier (1) absent"), passage(), passage("FAIL", "Panier (1) absent"), passage())
    assert instable["verdict"] == "Instable" and "même endroit : Panier (1) absent" in instable["phrase"]
    assert "endroits différents" in conclure(passage(), passage("FAIL", "a"), passage("BLOQUE", "b"))["phrase"]
    assert conclure(*[passage("FAIL", "x")] * 3)["verdict"] == "Échec constant"
    assert conclure(passage(), passage("BLOQUE", utile=False))["verdict"] == "Non concluant"
    assert "durée varie" in conclure(passage(duree=5), passage(duree=6), passage(duree=20))["phrase"]
    assert "réparer" in conclure(passage(), passage(repare=True), passage())["phrase"]
    for mauvais in (2, 11, "x"):
        with pytest.raises(ValueError):
            stabilite.verifier_fois(mauvais)


class DemoInstable(SimpleHTTPRequestHandler):
    """Le site de démo, dont la page des produits perd son titre une visite sur deux."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/inventory.html"):
            self.server.visites += 1
            if self.server.visites % 2 == 0:
                corps = (PROJET / "demo_site" / "inventory.html").read_text(encoding="utf-8").replace("Produits", "Oups").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corps)))
                self.end_headers()
                return self.wfile.write(corps)
        super().do_GET()


@pytest.fixture
def alfred(tmp_path, monkeypatch):
    monkeypatch.setenv("ALFRED_MAITRE", "Smail")
    cas = tmp_path / "cas_de_test"
    cas.mkdir()
    for nom in ("CT-00_demo_locale.md", "scenario_CT-00.json"):
        shutil.copy(PROJET / "cas_de_test" / "demo" / nom, cas / nom)
    server = AlfredServer(("127.0.0.1", 0), cas, tmp_path / "rapports", env_path=tmp_path / ".env")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.arreter_mission()
    server.shutdown()
    server.server_close()


def request(server, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    connection.request(method, path, body=json.dumps(body) if body is not None else None,
                       headers={"Content-Type": "application/json"} if body is not None else {})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, json.loads(data) if "json" in response.getheader("Content-Type", "") else data


def test_test_instable_demasque(alfred):
    """Un cas qui échoue une fois sur deux : cinq passages, une série, et la bonne conclusion."""
    demo = servir(partial(DemoInstable, directory=str(PROJET / "demo_site")), visites=0)
    try:
        assert request(alfred, "POST", "/api/stabilite", {"case": "CT-00_demo_locale.md", "provider": "scripted", "fois": 50})[0] == 400
        status, data = request(alfred, "POST", "/api/stabilite", {"case": "CT-00_demo_locale.md", "provider": "scripted", "fois": 5,
                                                                  "url": f"{demo.url}index.html"})
        assert status == 201 and data["fois"] == 5, data
        assert request(alfred, "POST", "/api/audit", {"url": demo.url})[0] == 409
        fin = time.monotonic() + 120
        while True:
            courante = alfred.missions.current
            if courante.finished and courante.position == 5:
                break
            assert time.monotonic() < fin
            time.sleep(0.3)
    finally:
        demo.shutdown()
    serie = courante.events[-1]["serie"]
    assert serie["mode"] == "stabilite" and serie["suivante"] is None
    assert serie["stabilite"]["verdict"] == "Instable" and serie["stabilite"]["reussis"] == 3
    assert "même endroit" in serie["stabilite"]["phrase"]
    assert courante.events[-1]["say"].endswith(serie["stabilite"]["phrase"])


def test_stabilite_arretee_quand_le_modele_decline(alfred, demo_url):
    """Le modèle décline le cas : le rejouer donnerait le même refus. La série s'arrête au premier passage."""
    (alfred.cases_dir / "scenario_CT-00.json").write_text(json.dumps([{"error": "refusal", "category": "cyber"}]),
                                                         encoding="utf-8")
    status, data = request(alfred, "POST", "/api/stabilite", {"case": "CT-00_demo_locale.md", "provider": "scripted",
                                                              "fois": 4, "url": f"{demo_url}/index.html"})
    assert status == 201, data
    fin = time.monotonic() + 60
    while not (alfred.missions.current.finished and alfred.missions.current.events[-1].get("serie", {}).get("suivante") is None):
        assert time.monotonic() < fin
        time.sleep(0.2)
    courante = alfred.missions.current
    assert courante.position == 1  # pas de deuxième passage
    assert "Demande déclinée par un filtre de sécurité" in courante.events[-1]["summary"]
    assert courante.events[-1]["serie"]["stabilite"]["verdict"] == "Non concluant"


def test_interface_audit(alfred, pw_page):
    site = servir(Site, version=1, vus=[], ecritures=0)
    try:
        pw_page.goto(alfred.url)
        pw_page.click("#bouton-audit")
        pw_page.fill("#audit-url", site.url)
        for choix in ("front", "back", "chaos", "visuel", "accessibilite"):
            pw_page.uncheck(f"input[name='audit-controle'][value='{choix}']")
        pw_page.click("#audit-lancer")
        expect(pw_page.locator("#audit-message")).to_contain_text("au moins un contrôle")
        pw_page.check("input[name='audit-controle'][value='accessibilite']")
        pw_page.select_option("#audit-max", "3")
        pw_page.click("#audit-lancer")
        expect(pw_page.locator("#audit-verdict")).to_contain_text("OK avec réserves", timeout=60_000)
        expect(pw_page.locator("#audit-bulletin tr")).to_have_count(1)
        assert pw_page.evaluate("window.Alfred.Adresses.lire()") == [site.url.rstrip("/") + "/"]  # proposée la prochaine fois
        lien = pw_page.locator("#audit-liens a").get_attribute("href")
        status, page = request(alfred, "GET", lien)
        assert status == 200 and "Accessibilité" in page.decode()
        expect(pw_page.locator("#audit-reference option")).to_have_count(3)  # dernier, aucun, et celui-ci
        assert request(alfred, "GET", lien.replace("rapport.html", "%2e%2e/.env"))[0] == 404
        assert pw_page.evaluate("() => window.Alfred.comprendre('teste la stabilité').type") == "stabilite"
    finally:
        site.shutdown()
