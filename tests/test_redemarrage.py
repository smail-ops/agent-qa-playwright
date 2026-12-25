"""Redémarrer Alfred depuis sa page, pour charger une mise à jour sans toucher au terminal.

Demandé le 25/12/2026 : après chaque mise à jour, il fallait arrêter Alfred puis retaper sa commande dans le
terminal. Alfred dit maintenant qu'une mise à jour est installée, et un bouton « Redémarrer » la charge :
`python -m alfred` garde un petit veilleur, qui relance Alfred quand la page le demande. La page revient seule.

Les règles : pas de redémarrage pendant une mission ; le veilleur ne relance que ce même programme, avec les mêmes
options ; si le veilleur disparaît, Alfred s'arrête aussi (personne ne reste à tourner derrière).
"""

import http.client
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import alfred, request  # noqa: F401  (alfred : le serveur des tests)

import agent
from alfred import __main__ as alfred_main
from alfred import relance
from alfred.server import AlfredServer

RACINE = Path(__file__).resolve().parent.parent
OCCUPE = "Une mission est déjà en cours : attendez la fin ou arrêtez-la."


def port_libre() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


# --- Le veilleur : il relance Alfred quand celui-ci le demande, et seulement alors ------------------


def test_le_veilleur_relance_quand_alfred_le_demande():
    lancements, codes = [], [relance.CODE_RELANCE, relance.CODE_RELANCE, 0]

    def lancer(arguments):
        lancements.append(list(arguments))
        return codes.pop(0)

    assert relance.superviser(["--port", "9000"], lancer) == 0
    assert lancements == [["--port", "9000"],
                          ["--port", "9000", "--no-browser", "--silencieux", "--apres-relance"],
                          ["--port", "9000", "--no-browser", "--silencieux", "--apres-relance"]]


@pytest.mark.parametrize("code", [0, 1, 2, 130])
def test_le_veilleur_ne_relance_pas_un_arret_ordinaire(code):
    """Bouton Quitter, Ctrl + C, erreur de lancement : Alfred s'arrête, le veilleur rend son code et s'arrête aussi."""
    lancements = []

    def lancer(arguments):
        lancements.append(arguments)
        assert len(lancements) == 1, "le veilleur a relancé Alfred après un arrêt ordinaire"  # sinon : une boucle sans fin
        return code

    assert relance.superviser(["--no-browser"], lancer) == code
    assert len(lancements) == 1
    assert relance.CODE_RELANCE == 75 and relance.CODE_RELANCE not in (0, 1, 2, 130)


def test_options_d_une_relance():
    """La page est déjà ouverte : pas de nouvel onglet, pas de nouvelle salutation, et le port a le temps de se libérer."""
    assert relance.arguments_de_relance([]) == ["--no-browser", "--silencieux", "--apres-relance"]
    deja = ["--arret-auto", "3", "--no-browser"]
    assert relance.arguments_de_relance(deja) == ["--arret-auto", "3", "--no-browser", "--silencieux", "--apres-relance"]
    assert relance.arguments_de_relance(relance.arguments_de_relance(deja)) == relance.arguments_de_relance(deja)


def test_le_veilleur_ne_lance_que_ce_programme():
    assert relance.commande(["--port", "9000"]) == [sys.executable, "-m", "alfred", "--enfant", "--port", "9000"]


def test_ctrl_c_le_veilleur_attend_la_fin_d_alfred():
    """Ctrl + C arrive aux deux : Alfred termine son rapport et dit au revoir, le veilleur ne l'abandonne pas."""

    class Processus:
        attentes = 0

        def wait(self):
            self.attentes += 1
            if self.attentes < 3:
                raise KeyboardInterrupt
            return 0

    processus = Processus()
    assert relance.attendre(processus) == 0 and processus.attentes == 3


def test_alfred_s_arrete_si_son_veilleur_disparait():
    """Le veilleur tient l'entrée d'Alfred. Fermée (veilleur tué, fenêtre fermée), Alfred s'arrête proprement."""
    arrets = []
    relance.veiller_le_parent(lambda: arrets.append("arrêt"), io.BytesIO(b"")).join(5)
    assert arrets == ["arrêt"]

    lecture, ecriture = os.pipe()
    fil = relance.veiller_le_parent(lambda: arrets.append("arrêt"), os.fdopen(lecture, "rb"))
    time.sleep(0.3)
    assert arrets == ["arrêt"] and fil.is_alive()  # le veilleur est là : rien ne se passe
    os.close(ecriture)
    fil.join(5)
    assert arrets == ["arrêt", "arrêt"]


def test_python_m_alfred_passe_par_le_veilleur(monkeypatch):
    monkeypatch.delenv(relance.MARQUE, raising=False)
    appels = []
    monkeypatch.setattr(relance, "superviser", lambda arguments: appels.append(("veilleur", arguments)) or 0)
    monkeypatch.setattr(alfred_main, "main", lambda arguments: appels.append(("alfred", arguments)) or 0)
    assert alfred_main.lancer(["--port", "9000"]) == 0
    assert alfred_main.lancer(["--enfant", "--port", "9000"]) == 0  # lancé par le veilleur : c'est Alfred lui-même
    assert alfred_main.lancer(["--help"]) == 0  # l'aide s'affiche sans veilleur
    assert appels == [("veilleur", ["--port", "9000"]), ("alfred", ["--enfant", "--port", "9000"]), ("alfred", ["--help"])]


def test_le_veilleur_marque_l_environnement_d_alfred(monkeypatch):
    """Alfred sait par son environnement qu'un veilleur le tient déjà. Celui du veilleur, lui, ne change pas."""
    lancements = []

    class Processus:
        def wait(self):
            return 0

    monkeypatch.delenv(relance.MARQUE, raising=False)
    monkeypatch.setattr(relance.subprocess, "Popen", lambda commande, **options: lancements.append((commande, options)) or Processus())
    assert relance.lancer_alfred(["--port", "9000"]) == 0
    (commande, options), = lancements
    assert commande == relance.commande(["--port", "9000"]) and options["stdin"] == subprocess.PIPE
    assert options["env"] == {**os.environ, relance.MARQUE: "1"}
    assert relance.MARQUE not in os.environ


def test_sous_un_veilleur_alfred_ne_veille_jamais_a_son_tour(monkeypatch):
    """Garde-fou : un veilleur par lancement, jamais deux en cascade, même si l'option --enfant venait à se perdre.

    Sans lui, chaque Alfred lancerait un veilleur, qui lancerait un Alfred, sans fin : l'ordinateur serait saturé.
    """
    appels = []
    monkeypatch.setenv(relance.MARQUE, "1")
    monkeypatch.setattr(relance, "superviser", lambda arguments: appels.append(("veilleur", arguments)) or 0)
    monkeypatch.setattr(alfred_main, "main", lambda arguments: appels.append(("alfred", arguments)) or 0)
    assert alfred_main.lancer(["--port", "9000"]) == 0
    assert appels == [("alfred", ["--port", "9000"])]


# --- Le serveur : la version, la mise à jour installée, et la demande de redémarrage ---------------


def test_statut_version_et_redemarrage(alfred):
    statut = request(alfred, "GET", "/api/status")[1]
    assert statut["version"] == agent.__version__ and statut["mise_a_jour"] is None
    assert statut["redemarrage"] is False  # un serveur lancé sans veilleur ne sait pas se relancer
    alfred.redemarrable = True
    assert request(alfred, "GET", "/api/status")[1]["redemarrage"] is True


def source(dossier, version="0.14.0"):
    (dossier / "agent").mkdir(parents=True)
    (dossier / "alfred").mkdir()
    (dossier / "agent" / "__init__.py").write_text(f'"""Agent."""\n\n__version__ = "{version}"\n', encoding="utf-8")
    (dossier / "alfred" / "server.py").write_text("# code\n", encoding="utf-8")
    return dossier


def test_mise_a_jour_installee_nouvelle_version(alfred, tmp_path):
    alfred.code = source(tmp_path / "code", alfred.version)
    alfred.demarre = time.time() + 60  # Alfred a démarré après l'écriture de ces fichiers
    assert alfred.mise_a_jour() is None
    (alfred.code / "agent" / "__init__.py").write_text('__version__ = "9.9.9"\n', encoding="utf-8")
    assert alfred.mise_a_jour() == {"version": "9.9.9"}
    assert request(alfred, "GET", "/api/status")[1]["mise_a_jour"] == {"version": "9.9.9"}
    statut, signal = request(alfred, "POST", "/api/presence", {})
    assert statut == 200 and signal["mise_a_jour"] == {"version": "9.9.9"} and signal["depart"] == alfred.depart


def test_mise_a_jour_installee_fichiers_modifies_sans_nouvelle_version(alfred, tmp_path):
    """Un correctif sans changement de numéro : un fichier de code écrit après le démarrage suffit."""
    alfred.code = source(tmp_path / "code", alfred.version)
    alfred.demarre = time.time() - 60
    assert alfred.mise_a_jour() == {"version": None}
    alfred.demarre = time.time() + 60
    assert alfred.mise_a_jour() is None
    # Ce qui n'est pas du code ne compte pas : un rapport écrit, un cas de test enregistré
    (alfred.code / "agent" / "notes.md").write_text("notes\n", encoding="utf-8")
    recent = time.time() + 600
    os.utime(alfred.code / "agent" / "notes.md", (recent, recent))
    assert alfred.mise_a_jour() is None
    os.utime(alfred.code / "alfred" / "server.py", (recent, recent))
    assert alfred.mise_a_jour() == {"version": None}


def test_mise_a_jour_dossier_illisible_pas_de_fausse_alerte(alfred, tmp_path):
    alfred.code = tmp_path / "absent"
    assert alfred.mise_a_jour() is None


def test_redemarrer_refuse_sans_veilleur(alfred):
    statut, corps = request(alfred, "POST", "/api/redemarrer", {})
    assert statut == 409 and corps["error"] == ("Alfred ne peut pas se relancer seul ici : fermez-le, puis relancez-le "
                                                "(Alfred.bat, Alfred.app ou python -m alfred).")
    assert not alfred.arrete.is_set() and not alfred.relance_demandee


def test_redemarrer_refuse_pendant_une_mission(alfred):
    from test_application import mission_factice

    alfred.redemarrable = True
    alfred.missions.current = mission_factice()
    statut, corps = request(alfred, "POST", "/api/redemarrer", {})
    assert statut == 409 and corps["error"] == OCCUPE
    assert not alfred.arrete.is_set() and not alfred.relance_demandee
    alfred.missions.current.finished = True


def test_redemarrer_refuse_pendant_une_analyse(alfred):
    alfred.redemarrable = True
    assert alfred.proposing.acquire(blocking=False)
    try:
        statut, corps = request(alfred, "POST", "/api/redemarrer", {})
    finally:
        alfred.proposing.release()
    assert statut == 409 and corps["error"] == "Je prépare des propositions : attendez qu'elles arrivent avant de redémarrer."
    assert not alfred.arrete.is_set()


def test_redemarrer_demande_acceptee(alfred):
    alfred.redemarrable = True
    statut, corps = request(alfred, "POST", "/api/redemarrer", {})
    assert statut == 202 and corps == {"redemarrage": True, "depart": alfred.depart}
    assert alfred.arrete.wait(5) and alfred.relance_demandee


def test_redemarrer_refuse_depuis_un_autre_site(alfred):
    alfred.redemarrable = True
    statut, corps = request(alfred, "POST", "/api/redemarrer", {}, headers={"Origin": "https://ailleurs.test"})
    assert statut == 403 and not alfred.arrete.is_set()


# --- Le vrai programme : python -m alfred, relancé depuis sa page -----------------------------------


def statut_de(port, delai=30.0):
    """Le statut d'Alfred sur ce port, dès qu'il répond."""
    limite = time.monotonic() + delai
    while True:
        try:
            connexion = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connexion.request("GET", "/api/status")
            reponse = connexion.getresponse()
            donnees = json.loads(reponse.read())
            connexion.close()
            return donnees
        except (OSError, ValueError):
            if time.monotonic() > limite:
                raise
            time.sleep(0.2)


def poster(port, chemin):
    connexion = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connexion.request("POST", chemin, body="{}", headers={"Content-Type": "application/json"})
    reponse = connexion.getresponse()
    donnees = json.loads(reponse.read())
    connexion.close()
    return reponse.status, donnees


def ferme(port, delai=20.0):
    """Plus rien ne répond sur ce port."""
    limite = time.monotonic() + delai
    while time.monotonic() < limite:
        with socket.socket() as prise:
            prise.settimeout(0.5)
            if prise.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.2)
    return False


@pytest.fixture
def programme():
    """Alfred lancé comme le fait Alfred.bat : python -m alfred, sur un port libre."""
    port = port_libre()
    processus = subprocess.Popen([sys.executable, "-m", "alfred", "--port", str(port), "--no-browser", "--silencieux"], cwd=RACINE,
                                 env={nom: valeur for nom, valeur in os.environ.items() if nom != relance.MARQUE},
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        yield processus, port
    finally:
        if processus.poll() is None:
            processus.kill()
        processus.wait(20)
        assert ferme(port), "Alfred tourne encore après l'arrêt de son veilleur"


def test_alfred_redemarre_depuis_sa_page_puis_quitte(programme):
    processus, port = programme
    avant = statut_de(port)
    assert avant["redemarrage"] is True and avant["version"] == agent.__version__ and avant["mise_a_jour"] is None

    assert poster(port, "/api/redemarrer") == (202, {"redemarrage": True, "depart": avant["depart"]})
    limite = time.monotonic() + 30
    apres = statut_de(port)
    while apres["depart"] == avant["depart"]:
        assert time.monotonic() < limite, "Alfred n'est pas revenu après la demande de redémarrage"
        time.sleep(0.2)
        apres = statut_de(port)
    assert apres["redemarrage"] is True and apres["saluer"] is False  # revenu, sans resaluer ; il saura encore se relancer
    assert processus.poll() is None  # le veilleur est toujours là : c'est lui qui a relancé

    assert poster(port, "/api/quitter")[0] == 202
    assert processus.wait(30) == 0
    sortie = processus.stdout.read()
    assert sortie.count("Alfred est prêt") == 2
    assert sortie.count("Alfred redémarre pour charger sa dernière version.") == 1  # au redémarrage, pas d'au revoir
    assert sortie.count("Alfred s'arrête. À bientôt.") == 1


def test_veilleur_tue_alfred_ne_reste_pas_derriere(programme):
    processus, port = programme
    assert statut_de(port)["redemarrage"] is True
    processus.kill()
    processus.wait(10)
    assert ferme(port), "le serveur est resté seul après la mort de son veilleur"


def test_programme_marque_sans_l_option_enfant_un_seul_alfred():
    """En vrai : lancé dans un environnement marqué mais sans --enfant, Alfred sert lui-même, sans veilleur ni cascade."""
    port = port_libre()
    processus = subprocess.Popen([sys.executable, "-m", "alfred", "--port", str(port), "--no-browser", "--silencieux"], cwd=RACINE,
                                 env={**os.environ, relance.MARQUE: "1"},
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert statut_de(port)["redemarrage"] is False  # c'est ce programme qui répond : il n'en a pas lancé d'autre
        assert poster(port, "/api/redemarrer")[0] == 409
        assert poster(port, "/api/quitter")[0] == 202
        assert processus.wait(30) == 0
    finally:
        if processus.poll() is None:
            processus.kill()
        processus.wait(20)
    assert ferme(port)


def test_apres_une_relance_alfred_attend_que_le_port_se_libere(tmp_path, monkeypatch, capsys):
    """L'ancien Alfred ferme son port en s'arrêtant : le nouveau, lancé juste après, patiente au lieu d'abandonner."""
    occupant = socket.socket()
    occupant.bind(("127.0.0.1", 0))
    occupant.listen(1)
    port = occupant.getsockname()[1]
    monkeypatch.setattr(alfred_main, "serve_demo_site", lambda port=0: None)
    codes = []
    fil = threading.Thread(target=lambda: codes.append(alfred_main.main(["--port", str(port), "--no-browser", "--silencieux",
                                                                         "--apres-relance"])))
    fil.start()
    time.sleep(1.0)
    assert fil.is_alive() and codes == []  # il attend
    occupant.close()
    assert statut_de(port)["redemarrage"] is False  # lancé sans veilleur dans ce test
    assert poster(port, "/api/quitter")[0] == 202
    fil.join(30)
    assert codes == [0]
    # Sans cette option, un port pris est une erreur tout de suite (Alfred tourne déjà)
    occupant = socket.socket()
    occupant.bind(("127.0.0.1", 0))
    occupant.listen(1)
    debut = time.monotonic()
    assert alfred_main.main(["--port", str(occupant.getsockname()[1]), "--no-browser", "--silencieux"]) == 1
    assert time.monotonic() - debut < 5  # tout de suite : aucune attente sans relance
    occupant.close()
    assert "est déjà utilisé" in capsys.readouterr().err


# --- Dans la page -----------------------------------------------------------------------------------


def test_interface_version_dans_les_reglages(alfred, pw_page):
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas").first).to_be_visible()
    expect(pw_page.locator("#bandeau-maj")).to_be_hidden()  # rien à signaler
    pw_page.click("#bouton-reglages")
    expect(pw_page.locator("#reglage-version")).to_have_text(f"Alfred, version {agent.__version__}.")
    expect(pw_page.locator("#reglage-redemarrer")).to_be_hidden()  # sans veilleur, pas de bouton qui ne marcherait pas


def test_interface_mise_a_jour_installee_sans_veilleur(alfred, pw_page, tmp_path):
    alfred.code = source(tmp_path / "code", "9.9.9")
    alfred.demarre = time.time() + 60
    pw_page.goto(alfred.url)
    bandeau = pw_page.locator("#bandeau-maj")
    expect(bandeau).to_be_visible()
    expect(bandeau.locator("#bandeau-maj-texte")).to_have_text(
        "Une mise à jour d'Alfred est installée (version 9.9.9). Fermez Alfred, puis relancez-le pour la charger.")
    expect(bandeau.locator("#bandeau-maj-redemarrer")).to_be_hidden()


def test_interface_mise_a_jour_installee_pendant_que_la_page_est_ouverte(alfred, pw_page, tmp_path):
    """La page se signale toutes les 30 secondes (et quand on y revient) : la réponse dit si une mise à jour est arrivée."""
    alfred.redemarrable = True
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas").first).to_be_visible()
    expect(pw_page.locator("#bandeau-maj")).to_be_hidden()
    alfred.code = source(tmp_path / "code", "9.9.9")  # la mise à jour s'installe maintenant
    alfred.demarre = time.time() + 60
    pw_page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # on revient sur la page : elle se signale
    expect(pw_page.locator("#bandeau-maj-texte")).to_have_text(
        "Une mise à jour d'Alfred est installée (version 9.9.9). Redémarrez-le pour la charger.")
    expect(pw_page.locator("#bandeau-maj-redemarrer")).to_be_visible()


def test_interface_redemarrer_la_page_revient_seule(alfred, pw_page, tmp_path):
    """Le clic, l'attente, puis la page rechargée quand le nouvel Alfred répond (ici, un second serveur sur le même port)."""
    alfred.code = source(tmp_path / "code", alfred.version)
    alfred.demarre = time.time() - 60  # des fichiers de code ont changé depuis le démarrage
    alfred.redemarrable = True
    port = alfred.server_address[1]
    pw_page.goto(alfred.url)
    bandeau = pw_page.locator("#bandeau-maj")
    expect(bandeau.locator("#bandeau-maj-texte")).to_have_text("Une mise à jour d'Alfred est installée. Redémarrez-le pour la charger.")
    pw_page.evaluate("window.avantRedemarrage = true")
    with pw_page.expect_request("**/api/redemarrer"):
        bandeau.locator("#bandeau-maj-redemarrer").click()
    expect(pw_page.locator("#arret")).to_be_visible()
    expect(pw_page.locator(".arret-titre")).to_have_text("Alfred redémarre.")
    expect(pw_page.locator(".arret-texte")).to_have_text("La page revient toute seule dans quelques secondes.")
    assert alfred.arrete.wait(5) and alfred.relance_demandee

    # Le veilleur relance : un nouvel Alfred prend le même port
    alfred.server_close()
    nouveau = None
    limite = time.monotonic() + 10
    while nouveau is None:
        try:
            nouveau = AlfredServer(("127.0.0.1", port), alfred.cases_dir, tmp_path / "rapports2", env_path=tmp_path / ".env2")
        except OSError:
            assert time.monotonic() < limite
            time.sleep(0.1)
    threading.Thread(target=nouveau.serve_forever, daemon=True).start()
    try:
        pw_page.wait_for_function("() => window.avantRedemarrage === undefined", timeout=20_000)  # la page s'est rechargée
        expect(pw_page.locator(".carte-cas").first).to_be_visible()
        expect(pw_page.locator("#arret")).to_be_hidden()
        expect(pw_page.locator("#bandeau-maj")).to_be_hidden()
    finally:
        nouveau.shutdown()
        nouveau.server_close()


def test_interface_redemarrer_depuis_les_reglages_refuse_pendant_une_mission(alfred, pw_page):
    from test_application import mission_factice

    alfred.redemarrable = True
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas").first).to_be_visible()
    pw_page.click("#bouton-reglages")
    bouton = pw_page.locator("#reglage-redemarrer")
    expect(bouton).to_have_text("Redémarrer Alfred")
    alfred.missions.current = mission_factice()
    bouton.click()
    expect(pw_page.locator("#reglage-version-message")).to_have_text(OCCUPE)
    expect(pw_page.locator("#arret")).to_be_hidden()
    assert not alfred.arrete.is_set()
    alfred.missions.current.finished = True


def test_interface_alfred_ne_revient_pas_la_page_le_dit(alfred, pw_page):
    alfred.redemarrable = True
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas").first).to_be_visible()
    pw_page.evaluate("window.Alfred.Redemarrage.delaiMax = 1500")
    pw_page.click("#bouton-reglages")
    pw_page.click("#reglage-redemarrer")
    expect(pw_page.locator(".arret-titre")).to_have_text("Alfred redémarre.")
    expect(pw_page.locator("#fenetre-reglages")).to_be_hidden()  # l'annonce passe devant : la fenêtre des réglages se ferme
    expect(pw_page.locator(".arret-titre")).to_have_text("Alfred n'est pas revenu.", timeout=15_000)
    expect(pw_page.locator(".arret-texte")).to_have_text("Relancez-le à la main : Alfred.bat, Alfred.app, ou python -m alfred.")
