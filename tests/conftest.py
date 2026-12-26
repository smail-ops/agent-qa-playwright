"""Outils partagés par les tests : site de démo local et navigateur Playwright.

Les tests n'ont besoin ni de clé d'API ni d'Internet : ils utilisent le site
du dossier demo_site/ et le faux modèle ScriptedProvider.
"""

from __future__ import annotations

import functools
import http.server
import json
import shutil
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo_site"
CAS_DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # pas de journal HTTP dans la sortie des tests
        pass


@pytest.fixture(scope="session")
def demo_url():
    """Sert le site de démo sur un port libre, le temps des tests."""
    handler = functools.partial(_QuietHandler, directory=str(DEMO_DIR))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="session")
def pw_browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


class JournalDePage:
    """Ce que la page a vu passer sur le réseau et dans sa console. Il n'est affiché que si le test échoue : il dit
    alors pourquoi la page n'a pas fait ce qu'on attendait (requête refusée, lente ou sans réponse, erreur de script)."""

    LENTE_S = 1.0

    def __init__(self, page):
        self.debut, self.en_cours, self.lignes = time.monotonic(), {}, []
        page.on("request", lambda requete: self.en_cours.__setitem__(requete, time.monotonic()))
        page.on("requestfinished", self._finie)
        page.on("requestfailed", lambda requete: self._finie(requete, f"en échec ({requete.failure})"))
        page.on("response", lambda reponse: reponse.status >= 400 and self._noter(f"réponse {reponse.status} : {reponse.url}"))
        page.on("console", lambda message: message.type == "error" and self._noter(f"console : {message.text}"))
        page.on("pageerror", lambda erreur: self._noter(f"erreur de script : {erreur}"))

    def _noter(self, texte: str) -> None:
        self.lignes.append(f"{time.monotonic() - self.debut:7.2f} s  {texte}")

    def _finie(self, requete, echec: str = "") -> None:
        duree = time.monotonic() - self.en_cours.pop(requete, time.monotonic())
        if echec or duree >= self.LENTE_S:
            self._noter(f"requête {echec or 'lente'} : {requete.method} {requete.url} ({duree:.2f} s)")

    def texte(self) -> str:
        maintenant = time.monotonic()
        attente = [f"         sans réponse depuis {maintenant - depart:.2f} s : {requete.method} {requete.url}"
                   for requete, depart in self.en_cours.items()]
        return "\n".join(["Ce que la page a vu (réseau et console) :", *(self.lignes or ["         rien à signaler"]), *attente])


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Retient si le test a échoué : pw_page affiche alors le journal de la page."""
    rapport = (yield).get_result()
    if rapport.when == "call":
        item.a_echoue = rapport.failed


@pytest.fixture
def pw_page(pw_browser, request):
    context = pw_browser.new_context()
    page = context.new_page()
    journal = JournalDePage(page)
    yield page
    if getattr(request.node, "a_echoue", False):
        print(journal.texte())  # pytest l'affiche avec l'échec, sous « Captured stdout teardown »
    context.close()


@pytest.fixture
def alfred(tmp_path, demo_url, monkeypatch):
    """Alfred avec un dossier de cas de test : la démo pointe vers le site de démo des tests."""
    monkeypatch.delenv("ALFRED_MAITRE", raising=False)  # chaque test commence sans maître enregistré
    cases = tmp_path / "cas_de_test"
    (cases / "demo").mkdir(parents=True)
    text = (CAS_DEMO / "CT-00_demo_locale.md").read_text(encoding="utf-8")
    (cases / "demo" / "CT-00_demo_locale.md").write_text(text.replace("http://localhost:8000", demo_url), encoding="utf-8")
    shutil.copy(CAS_DEMO / "scenario_CT-00.json", cases / "demo")
    (cases / "CT-01_autre.md").write_text(f"# CT-01 Autre cas\nURL : {demo_url}/index.html\n", encoding="utf-8")
    # CT-05 : la démo, avec une erreur de quota simulée au premier appel du modèle
    (cases / "demo" / "CT-05_quota.md").write_text(f"# CT-05 Quota atteint\nURL : {demo_url}/index.html\n", encoding="utf-8")
    (cases / "demo" / "scenario_CT-05.json").write_text(json.dumps([
        {"error": "rate_limit", "retry_after": 2},
        {"action": "check_url", "args": {"contains": "index"}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Reprise après la pause"}},
    ]), encoding="utf-8")
    from alfred.server import AlfredServer

    server = AlfredServer(("127.0.0.1", 0), cases, tmp_path / "rapports", env_path=tmp_path / ".env")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def documentation_hors_ligne(monkeypatch):
    """Pas de réseau pendant les tests : la documentation officielle se lit dans des pages d'exemple."""
    from agent import documentation

    def hors_ligne(url, timeout=None):
        raise OSError("pas de réseau pendant les tests")

    monkeypatch.setattr(documentation, "fetch", hors_ligne)
    monkeypatch.setattr(documentation, "_CACHE", {})
