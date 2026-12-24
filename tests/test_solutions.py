"""Alfred applique la solution lui-même quand il la connaît.

Demandé le 24/12/2026 : CT-96 reprend la session « demo » et finissait « Bloqué : session introuvable », en disant
de lancer d'abord le cas qui l'enregistre. Alfred sait quel cas l'enregistre : il le lance, puis joue le cas demandé.
"""

import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import FauxGemini, alfred, read_events, request  # noqa: F401  (alfred : le serveur des tests)

from alfred import server as alfred_server

DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"


@pytest.fixture
def sessions(alfred, demo_url):
    """Alfred avec CT-95 (enregistre la session « demo ») et CT-96 (la reprend), et leurs scénarios de démo sans IA."""
    for code in ("CT-95", "CT-96"):
        source = next(DEMO.glob(f"{code}_*.md"))
        (alfred.cases_dir / "demo" / source.name).write_text(
            source.read_text(encoding="utf-8").replace("http://localhost:8000", demo_url), encoding="utf-8")
        shutil.copy(DEMO / f"scenario_{code}.json", alfred.cases_dir / "demo")
    return alfred


CT95, CT96 = "demo/CT-95_demo_compte_adresse_unique.md", "demo/CT-96_demo_espace_client_sans_connexion.md"
TITRE_95 = "CT-95 Démo locale : création de compte avec une adresse unique"
TITRE_96 = "CT-96 Démo locale : espace client sans se reconnecter"


def suite(alfred, premier_id):
    """Les événements de chaque mission d'une série, dans l'ordre."""
    missions, courant = [], premier_id
    while courant:
        events = read_events(alfred, courant)
        missions.append(events)
        courant = (events[-1].get("serie") or {}).get("suivante")
    return missions


def test_session_manquante_alfred_lance_d_abord_le_cas_qui_l_enregistre(sessions):
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "scripted", "pause": 0})
    assert status == 201, data
    assert data["say"] == ("La session « demo » n'est pas encore enregistrée. Je lance d'abord CT-95, qui l'enregistre, puis CT-96.")
    assert data["solution"] == {"session": "demo", "prealable": TITRE_95, "demande": TITRE_96}
    prealable, demande = suite(sessions, data["id"])

    debut = prealable[0]
    assert debut["type"] == "start" and debut["title"] == TITRE_95
    assert debut["serie"] == {"position": 1, "total": 2, "mode": "prerequis", "session": "demo", "pour": TITRE_96,
                              "note": "Solution appliquée : la session « demo » manquait. CT-95 est lancé d'abord pour "
                                      "l'enregistrer, puis CT-96."}
    assert debut["say"] == f"Très bien. Je lance {TITRE_95}, avec la démo sans IA."  # pas de « Test 1 sur 2 »
    assert prealable[-1]["status"] == "PASS"
    assert prealable[-1]["say"].endswith("La session « demo » est enregistrée. Je lance maintenant CT-96.")
    # La trace va dans le rapport du cas demandé, pas dans celui du cas joué d'abord
    assert "Solution appliquée" not in request(sessions, "GET", prealable[-1]["files"]["rapport"])[1].decode()

    assert demande[0]["title"] == TITRE_96 and demande[0]["serie"]["position"] == 2
    fin = demande[-1]
    assert fin["status"] == "PASS", fin["summary"]
    # Le verdict de CT-96, sans bilan de relance ni phrase de plus
    assert fin["serie"]["suivante"] is None
    assert fin["say"] == "Mission accomplie : le test est réussi. Les tests pytest, Robot Framework et Gherkin sont prêts."
    # Le rapport du cas demandé garde la trace de la solution appliquée
    status, rapport = request(sessions, "GET", fin["files"]["rapport"])
    assert "| Solution appliquée | La session « demo » manquait : CT-95 a été lancé d'abord pour l'enregistrer. |" in rapport.decode()
    status, page = request(sessions, "GET", fin["files"]["rapport_html"])
    assert "<tr><th>Solution appliquée</th><td>La session « demo » manquait : CT-95 a été lancé d&#x27;abord" in page.decode()


def test_session_deja_enregistree_un_seul_cas(sessions):
    """La solution ne s'applique que si le problème existe : la session est là, CT-96 part seul."""
    premiere = suite(sessions, request(sessions, "POST", "/api/missions", {"case": CT95, "provider": "scripted", "pause": 0})[1]["id"])
    assert len(premiere) == 1 and premiere[0][-1]["status"] == "PASS"
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "scripted", "pause": 0})
    assert status == 201 and "solution" not in data and "say" not in data
    (seule,) = suite(sessions, data["id"])
    assert seule[0]["title"] == TITRE_96 and "serie" not in seule[0] and seule[-1]["status"] == "PASS"
    assert "Solution appliquée" not in request(sessions, "GET", seule[-1]["files"]["rapport"])[1].decode()


def test_le_cas_prealable_echoue_le_cas_demande_n_est_pas_lance(sessions, monkeypatch):
    """Sans la session, CT-96 se bloquerait au même endroit : Alfred s'arrête et dit pourquoi."""
    echec = [{"action": "check_text", "args": {"text": "Texte introuvable"}},
             {"action": "finish", "args": {"status": "FAIL", "summary": "Le compte n'est pas créé."}}]
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(echec + [{"raw": "pas de diagnostic"}]))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "gemini", "pause": 0})
    assert status == 201 and data["solution"]["prealable"] == TITRE_95
    missions = suite(sessions, data["id"])
    assert len(missions) == 1  # CT-96 n'est pas lancé
    fin = missions[0][-1]
    assert fin["status"] == "FAIL" and fin["serie"]["suivante"] is None
    assert fin["say"].endswith("CT-95 n'a pas réussi : la session « demo » n'est pas enregistrée, je ne lance pas CT-96.")


def test_aucun_cas_n_enregistre_la_session_alfred_dit_quoi_faire(sessions):
    """Pas de solution à appliquer : le cas part seul, se bloque, et la phrase dit quoi faire."""
    (sessions.cases_dir / CT95).unlink()
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "scripted", "pause": 0})
    assert status == 201 and "solution" not in data
    (seule,) = suite(sessions, data["id"])
    fin = seule[-1]
    assert fin["status"] == "BLOQUE" and "Session « demo » introuvable" in fin["summary"]
    assert "lance d'abord le cas qui contient la ligne « Enregistrer la session : demo »" in fin["summary"]


def test_un_cas_qui_reprend_et_enregistre_la_meme_session_n_est_pas_son_propre_prealable(sessions):
    """Un cas « rafraîchit » sa session (il la reprend et la réenregistre) : il ne peut pas se servir de préalable à lui-même."""
    (sessions.cases_dir / CT95).unlink()
    cas = sessions.cases_dir / CT96
    cas.write_text(cas.read_text(encoding="utf-8").replace("Session : demo", "Session : demo\nEnregistrer la session : demo"),
                   encoding="utf-8")
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "scripted", "pause": 0})
    assert status == 201 and "solution" not in data
    assert suite(sessions, data["id"])[0][-1]["status"] == "BLOQUE"


def test_autre_adresse_pas_de_solution_automatique(sessions, demo_url):
    """Champ « Site à tester » rempli : la session du cas préalable vaudrait pour son site, pas pour celui-là. Alfred n'improvise pas."""
    corps = {"case": CT96, "provider": "scripted", "pause": 0, "url": f"{demo_url}/espace_client.html?autre=1"}
    status, data = request(sessions, "POST", "/api/missions", corps)
    assert status == 201 and "solution" not in data
    (seule,) = suite(sessions, data["id"])
    assert seule[-1]["status"] == "BLOQUE" and "Session « demo » introuvable" in seule[-1]["summary"]


def test_phrases_de_la_solution():
    from alfred import narration

    apres = lambda position, reussi, suite_: narration.prerequisite_next_speech("demo", TITRE_95, TITRE_96, position, reussi, suite_)  # noqa: E731
    assert apres(1, True, True) == "La session « demo » est enregistrée. Je lance maintenant CT-96."
    assert apres(1, False, False) == "CT-95 n'a pas réussi : la session « demo » n'est pas enregistrée, je ne lance pas CT-96."
    assert apres(1, True, False) == "Je ne lance pas CT-96, comme demandé."  # arrêt demandé entre les deux
    assert apres(2, True, False) == ""  # après le cas demandé : son verdict suffit


def test_demo_sans_ia_le_cas_prealable_doit_avoir_son_scenario(sessions):
    """La démo sans IA ne joue que des scénarios enregistrés : sans celui du cas préalable, pas de solution automatique."""
    (sessions.cases_dir / "demo" / "scenario_CT-95.json").unlink()
    status, data = request(sessions, "POST", "/api/missions", {"case": CT96, "provider": "scripted", "pause": 0})
    assert status == 201 and "solution" not in data
    assert suite(sessions, data["id"])[0][-1]["status"] == "BLOQUE"


def test_interface_solution_session_manquante(sessions, pw_page):
    """Dans la page : une note dit la solution appliquée, les deux missions s'enchaînent, le verdict est celui du cas demandé."""
    pw_page.goto(sessions.url)
    pw_page.click("text=espace client sans se reconnecter")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".note-journal").first).to_have_text(
        "Solution appliquée : la session « demo » manquait. CT-95 est lancé d'abord pour l'enregistrer, puis CT-96.", timeout=15_000)
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=40_000)
    expect(pw_page.locator("#verdict .verdict-resume")).to_contain_text("espace client", ignore_case=True, timeout=40_000)
    expect(pw_page.locator(".note-journal").first).to_have_text("Cas demandé : CT-96, avec la session « demo » enregistrée à l'instant par CT-95.")
