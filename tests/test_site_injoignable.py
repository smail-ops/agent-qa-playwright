"""Le site ne s'ouvre pas : l'agent s'arrête tout de suite, dit pourquoi, et propose ce qui règle vraiment le problème.

Trouvé le 25/12/2026 en vérifiant Alfred sur le poste du testeur, avec une adresse où rien n'écoutait : l'agent a
continué trois actions sur une page vide (« Aucun élément [-1] »), conclu « 3 erreurs de suite », puis proposé une
pause, la fenêtre du navigateur ou un autre moteur. Aucune de ces solutions ne démarre une application arrêtée.
Avec un vrai modèle, ces actions auraient en plus coûté des appels.
"""

import json
import socket
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import alfred, read_events, request  # noqa: F401  (alfred : le serveur des tests)
from test_industrialisation import in_thread
from test_oracle import Pilote, fin

from agent import batrang, bilan, browser, site, solutions
from agent.__main__ import main as agent_main
from agent.actions import Action
from agent.anomalie import needs_analysis
from agent.browser import ActionResult
from agent.execution import run_case
from agent.memoire import Memory
from agent.runner import Agent, RunResult, Step
from agent.solutions import Solution, proposer
from agent.testcase import parse_test_case
from alfred import narration

CORPS = "\n\n## Étapes\n1. Vérifier la page\n\n## Résultats attendus\n- La page est ouverte : l'URL contient « index »\n"
VERIFIER = {"action": "check_url", "args": {"contains": "index"}}


def port_ferme() -> int:
    """Un port de cet ordinateur où rien n'écoute : la connexion y est refusée tout de suite."""
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def cas(url, titre="CT-70 Site arrêté"):
    return parse_test_case(f"# {titre}\nURL : {url}{CORPS}")


def bloque(url, panne, resume="Le site ne s'est pas ouvert.", **reglages):
    """Le bilan d'un test arrêté à l'ouverture, tel que l'agent le rend."""
    ouverture = Step(1, Action("goto", {"url": url}, "Ouverture de l'URL indiquée dans le cas de test"),
                     ActionResult(False, f"Erreur Playwright : Page.goto: net::ERR_FAILED at {url}"))
    run = RunResult(cas(url), "gemini", "modèle-de-test", "BLOQUE", resume, [ouverture], datetime(2026, 12, 25, 15, 0), 1.0,
                    Path("rapports/essai"))
    run.interruption, run.panne = "site", panne
    run.reglages = {"max_steps": 20, "pause_s": 0.0, "headed": False, "use_memory": True, "oracle": True, **reglages}
    return run


def codes(trouvees):
    return [solution.code for solution in trouvees]


# --- Reconnaître la panne, sans IA ------------------------------------------------------------------


@pytest.mark.parametrize("detail, genre", [
    # Chromium (relevés avec le vrai navigateur)
    ("Erreur Playwright : Page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:8001/index.html", "refus"),
    ("Erreur Playwright : Page.goto: net::ERR_NAME_NOT_RESOLVED at http://recette.exemple.test/", "nom"),
    ("Erreur Playwright : Page.goto: net::ERR_INTERNET_DISCONNECTED at https://www.saucedemo.com/", "hors_ligne"),
    ("Erreur Playwright : Page.goto: net::ERR_TIMED_OUT at https://recette.exemple.test/", "delai"),
    ("Erreur Playwright : Page.goto: net::ERR_CONNECTION_TIMED_OUT at https://recette.exemple.test/", "delai"),
    ("Erreur Playwright : Page.goto: Timeout 15000ms exceeded.", "delai"),
    ("Erreur Playwright : Page.goto: net::ERR_CERT_AUTHORITY_INVALID at https://recette.exemple.test/", "certificat"),
    ("Erreur Playwright : Page.goto: net::ERR_CERT_DATE_INVALID at https://recette.exemple.test/", "certificat"),
    ("Erreur Playwright : Page.goto: net::ERR_SSL_PROTOCOL_ERROR at https://localhost:8000/", "https"),
    ("Erreur Playwright : Page.goto: net::ERR_CONNECTION_RESET at http://site.test/page", "autre"),
    ("Erreur Playwright : Page.goto: net::ERR_ADDRESS_UNREACHABLE at http://site.test/page", "autre"),
    ("Erreur Playwright : Page.goto: net::ERR_UNSAFE_PORT at http://127.0.0.1:9/", "autre"),
    # Firefox et WebKit ne disent pas la même chose
    ("Erreur Playwright : Page.goto: NS_ERROR_CONNECTION_REFUSED", "refus"),
    ("Erreur Playwright : Page.goto: NS_ERROR_UNKNOWN_HOST", "nom"),
    ("Erreur Playwright : Page.goto: NS_ERROR_NET_TIMEOUT", "delai"),
    ("Erreur Playwright : Page.goto: NS_ERROR_OFFLINE", "hors_ligne"),
    ("Erreur Playwright : Page.goto: SEC_ERROR_UNKNOWN_ISSUER", "certificat"),
    ("Erreur Playwright : Page.goto: SSL_ERROR_RX_RECORD_TOO_LONG", "https"),
    ("Erreur Playwright : Page.goto: Could not connect to the server.", "refus"),
    ("Erreur Playwright : Page.goto: Could not connect to 127.0.0.1: Connection refused", "refus"),
    ("Erreur Playwright : Page.goto: A server with the specified hostname could not be found.", "nom"),
    ("Erreur Playwright : Page.goto: The Internet connection appears to be offline.", "hors_ligne"),
    ("Erreur Playwright : Page.goto: The request timed out.", "delai"),
    # un message qui parle de connexion ET de délai : c'est un délai (l'ordre des règles compte)
    ("Erreur Playwright : Page.goto: Could not connect to 10.255.255.1: Connection timed out", "delai"),
    ("Erreur Playwright : Page.goto: The certificate for this server is invalid.", "certificat"),
    ("Erreur Playwright : Page.goto: une erreur jamais vue", "autre"),
])
def test_genre_de_la_panne(detail, genre):
    assert site.genre(detail) == genre


def test_injoignable_seulement_si_rien_ne_s_affiche():
    refuse = "Erreur Playwright : Page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:8001/"
    assert site.injoignable(False, refuse, "about:blank") == "refus"
    assert site.injoignable(False, refuse, "chrome-error://chromewebdata/") == "refus"
    assert site.injoignable(False, refuse, "") == "refus"
    assert site.injoignable(True, "Page ouverte : http://localhost:8000/", "http://localhost:8000/") is None
    assert site.injoignable(True, "Page ouverte : about:blank", "about:blank") is None  # ouverture réussie : rien à signaler
    # Une page lente dont le chargement n'en finit pas : elle est affichée, l'agent peut continuer comme avant
    lent = "Erreur Playwright : Page.goto: Timeout 15000ms exceeded."
    assert site.injoignable(False, lent, "https://site-lent.test/accueil") is None
    assert site.injoignable(False, lent, "about:blank") == "delai"
    # Une erreur que le programme ne reconnaît pas, et rien à l'écran : le site ne s'est pas ouvert quand même
    assert site.injoignable(False, "Erreur Playwright : Page.goto: une erreur jamais vue", "about:blank") == "autre"


@pytest.mark.parametrize("genre, url, attendu", [
    ("refus", "http://localhost:8001/index.html",
     "Le site ne s'est pas ouvert : rien ne répond à l'adresse http://localhost:8001/index.html (connexion refusée)."),
    ("nom", "https://recette.exemple.test/accueil", "Le site ne s'est pas ouvert : le nom « recette.exemple.test » est introuvable."),
    ("nom", "https://recette.exemple.test:8443/accueil", "Le site ne s'est pas ouvert : le nom « recette.exemple.test » est introuvable."),
    ("hors_ligne", "https://www.saucedemo.com/", "Le site ne s'est pas ouvert : cet ordinateur n'a pas de connexion à Internet."),
    ("delai", "https://recette.exemple.test:8443/", "Le site ne s'est pas ouvert : recette.exemple.test:8443 n'a pas répondu dans le délai."),
    ("certificat", "https://recette.exemple.test/",
     "Le site ne s'est pas ouvert : le navigateur refuse le certificat de sécurité de recette.exemple.test."),
    ("https", "https://localhost:8000/", "Le site ne s'est pas ouvert : localhost:8000 ne répond pas en https à cette adresse."),
])
def test_resume_en_mots_de_testeur(genre, url, attendu):
    assert site.resume(genre, url) == attendu


def test_resume_d_une_panne_non_reconnue_garde_l_erreur():
    resume = site.resume("autre", "http://site.test/page", "Erreur Playwright : Page.goto: net::ERR_CONNECTION_RESET at http://site.test/page")
    assert resume == "Le site ne s'est pas ouvert : net::ERR_CONNECTION_RESET at http://site.test/page."
    assert site.resume("autre", "http://site.test/page") == "Le site ne s'est pas ouvert : http://site.test/page."


def test_site_local_ou_distant():
    assert site.local("http://localhost:8000/index.html") and site.local("http://127.0.0.1:53000/") and site.local("http://[::1]:8000/")
    assert not site.local("https://www.saucedemo.com/") and not site.local("https://localhost.exemple.test/")


# --- Pendant un vrai test : l'agent s'arrête à l'ouverture -------------------------------------------


def test_connexion_refusee_l_agent_s_arrete_sans_appeler_le_modele(pw_page, tmp_path):
    url = f"http://127.0.0.1:{port_ferme()}/index.html"
    pilote = Pilote([VERIFIER, VERIFIER, VERIFIER, fin("PASS", "ok")])
    run = Agent(pilote).run(pw_page, cas(url), tmp_path / "rapport")

    assert run.status == "BLOQUE" and run.interruption == "site" and run.panne == "refus"
    assert run.summary == f"Le site ne s'est pas ouvert : rien ne répond à l'adresse {url} (connexion refusée)."
    assert len(run.steps) == 1 and not run.steps[0].result.ok  # l'ouverture, et rien après : pas trois actions dans le vide
    assert pilote.tours == [] and pilote.regards == [] and run.model_calls == 0  # aucun appel au modèle
    assert "ERR_CONNECTION_REFUSED" in run.steps[0].result.detail  # le rapport garde l'erreur technique


def test_page_lente_mais_affichee_l_agent_continue(pw_page, tmp_path, monkeypatch):
    """Le chargement n'en finit pas (une image qui ne vient jamais), mais la page est là : le site n'est pas injoignable."""
    monkeypatch.setattr(browser, "GOTO_TIMEOUT_MS", 800)
    with socket.socket() as muet:  # ce port prend la connexion et ne répond jamais : l'image ne viendra pas
        muet.bind(("127.0.0.1", 0))
        muet.listen(5)
        url = f"http://127.0.0.1:{muet.getsockname()[1]}/page"
        pw_page.context.route("**/page", lambda route: route.fulfill(
            content_type="text/html", body='<title>Accueil</title><h1>Accueil</h1><img src="jamais.png" alt="">'))
        pilote = Pilote([fin("BLOQUE", "ok")])  # il conclut au premier tour : ce test ne regarde que ce qu'il a reçu
        run = Agent(pilote).run(pw_page, cas(url), tmp_path / "rapport")

    ouverture = run.steps[0].result
    assert not ouverture.ok and "Timeout 800ms exceeded" in ouverture.detail  # l'ouverture a bien échoué
    assert run.interruption != "site" and run.panne is None  # mais la page est affichée : l'agent y travaille, comme avant
    assert len(pilote.tours) == 1 and "Accueil" in pilote.tours[0][1]  # le modèle a reçu la page


@pytest.mark.parametrize("coupure, panne, morceau", [
    ("namenotresolved", "nom", "le nom « site.test » est introuvable"),
    ("internetdisconnected", "hors_ligne", "n'a pas de connexion à Internet"),
    ("timedout", "delai", "site.test n'a pas répondu dans le délai"),
    ("connectionreset", "autre", "net::ERR_CONNECTION_RESET"),
])
def test_autres_pannes_a_l_ouverture(pw_page, tmp_path, coupure, panne, morceau):
    pw_page.context.route("**/*", lambda route: route.abort(coupure))
    pilote = Pilote([VERIFIER, fin("PASS", "ok")])
    run = Agent(pilote).run(pw_page, cas("http://site.test/page"), tmp_path / "rapport")
    assert (run.status, run.interruption, run.panne) == ("BLOQUE", "site", panne)
    assert morceau in run.summary and run.summary.startswith("Le site ne s'est pas ouvert : ")
    assert len(run.steps) == 1 and pilote.tours == []


def test_pas_d_attente_d_un_bandeau_de_cookies_sur_un_site_arrete(pw_page, tmp_path, monkeypatch):
    """Le cas parle de cookies : sur un site ouvert, l'agent attend le bandeau. Sur une page vide, il n'y a rien à attendre."""
    attentes = []
    monkeypatch.setattr(Agent, "_cookies", lambda self, page, steps, out_dir, wait_s=0.0: attentes.append(wait_s))
    texte = f"# CT-71 Cookies\nURL : http://127.0.0.1:{port_ferme()}/index.html\n\n## Étapes\n1. Accepter les cookies\n"
    run = Agent(Pilote([fin("PASS", "ok")])).run(pw_page, parse_test_case(texte), tmp_path / "rapport")
    assert run.interruption == "site" and attentes == []


def test_site_ouvert_rien_ne_change(pw_page, demo_url, tmp_path):
    pilote = Pilote([VERIFIER, fin("PASS", "La page est ouverte.")])
    run = Agent(pilote).run(pw_page, cas(f"{demo_url}/index.html"), tmp_path / "rapport")
    assert run.status == "PASS" and run.interruption is None and run.panne is None and len(pilote.tours) == 2


def test_le_parcours_en_memoire_n_est_pas_rejoue_sur_un_site_arrete(pw_page, demo_url, tmp_path):
    """Un parcours enregistré quand le site marchait : rejoué sur une page vide, il échouerait étape après étape."""
    memoire = Memory(tmp_path / "memoire")
    ouvert = cas(f"{demo_url}/index.html")
    assert Agent(Pilote([VERIFIER, fin("PASS", "ok")]), memory=memoire).run(pw_page, ouvert, tmp_path / "un").memory_saved
    pw_page.context.route("**/*", lambda route: route.abort("connectionrefused"))
    pilote = Pilote([VERIFIER, fin("PASS", "ok")])
    run = Agent(pilote, memory=memoire).run(pw_page, ouvert, tmp_path / "deux")
    assert (run.status, run.interruption, run.panne) == ("BLOQUE", "site", "refus")
    assert run.memory_replayed == 0 and len(run.steps) == 1 and pilote.tours == []


# --- Ce que le programme propose ----------------------------------------------------------------------


def test_application_locale_arretee():
    (solution,) = proposer(bloque("http://localhost:8001/index.html", "refus"), moteurs=["gemini", "claude"])
    assert solution == Solution(
        "site_local", "Rien ne répond à l'adresse http://localhost:8001/index.html : l'application n'est pas démarrée sur cet "
        "ordinateur, ou elle écoute un autre port.",
        "Démarrer l'application, ou corriger le port dans l'adresse, puis relancer.")
    assert not solution.applicable and solution.source == "programme"  # rien qu'un réglage puisse régler : au testeur d'agir


def test_site_distant_qui_refuse_la_connexion():
    (solution,) = proposer(bloque("https://recette.exemple.test:8443/accueil", "refus"), moteurs=["gemini", "claude"])
    assert solution == Solution(
        "site_arrete", "recette.exemple.test:8443 refuse la connexion : le site est arrêté, ou l'adresse n'est pas la bonne.",
        "Vérifier que l'adresse s'ouvre dans votre navigateur. Si oui, relancer ; sinon, corriger l'adresse du cas ou attendre "
        "que le site revienne.")


def test_nom_de_site_introuvable():
    (solution,) = proposer(bloque("https://recette.exemple.test/accueil", "nom"))
    assert solution == Solution(
        "site_introuvable", "Le nom « recette.exemple.test » est introuvable.",
        "Vérifier l'orthographe de l'adresse. Si le site est interne (recette), connecter le VPN ou le réseau de l'entreprise, "
        "puis relancer.")


def test_pas_de_connexion():
    (solution,) = proposer(bloque("https://www.saucedemo.com/", "hors_ligne"))
    assert solution == Solution("connexion", "Cet ordinateur n'a pas de connexion à Internet.",
                                "Vérifier la connexion (Wi-Fi, partage de connexion, VPN) avant de relancer.")


def test_delai_depasse_relancer_une_fois_puis_verifier():
    run = bloque("https://recette.exemple.test/", "delai")
    (solution,) = proposer(run)
    assert solution == Solution("relancer", "recette.exemple.test n'a pas répondu dans le délai.",
                                "Relancer : le site était peut-être lent à ce moment-là.", {})
    assert solution.applicable
    (ensuite,) = proposer(run, deja=["relancer"])
    assert ensuite == Solution(
        "site_lent", "recette.exemple.test n'a pas répondu dans le délai.",
        "Vérifier que l'adresse s'ouvre dans votre navigateur. Si le site est interne (recette), connecter le VPN, puis relancer.")
    assert not ensuite.applicable


def test_certificat_refuse():
    (solution,) = proposer(bloque("https://recette.exemple.test/", "certificat"))
    assert solution == Solution(
        "certificat", "Le navigateur refuse le certificat de sécurité de recette.exemple.test.",
        "Sur un environnement de recette, le certificat est souvent auto-signé ou expiré : demander un certificat valide à "
        "l'équipe, ou l'adresse en http si elle existe.")


def test_https_sur_un_site_en_http_l_adresse_a_essayer():
    (solution,) = proposer(bloque("https://localhost:8000/index.html?page=2", "https"))
    assert solution == Solution(
        "essayer_http", "localhost:8000 ne répond pas en https à cette adresse.",
        "Essayer la même adresse en http, dans le champ « Site à tester », puis relancer.", None,
        "http://localhost:8000/index.html?page=2")
    assert not solution.applicable


def test_https_refuse_sur_une_adresse_deja_en_http_pas_d_adresse_a_essayer():
    """Un navigateur qui parle de https pour une adresse en http : il n'y a pas d'adresse « en http » à proposer."""
    (solution,) = proposer(bloque("http://localhost:8000/index.html", "https", resume="Le site ne s'est pas ouvert."))
    assert solution.code == "site_injoignable" and solution.a_copier == ""


def test_nom_introuvable_le_port_n_est_pas_dans_le_nom():
    (solution,) = proposer(bloque("https://recette.exemple.test:8443/accueil", "nom"))
    assert solution.constat == "Le nom « recette.exemple.test » est introuvable."


def test_panne_non_reconnue_le_detail_et_une_verification():
    run = bloque("http://site.test/page", "autre",
                 resume="Le site ne s'est pas ouvert : net::ERR_CONNECTION_RESET at http://site.test/page.")
    (solution,) = proposer(run)
    assert solution == Solution("site_injoignable", "Le site ne s'est pas ouvert : net::ERR_CONNECTION_RESET at http://site.test/page.",
                                "Vérifier que l'adresse s'ouvre dans votre navigateur, puis relancer.")


@pytest.mark.parametrize("panne", ["refus", "nom", "hors_ligne", "delai", "certificat", "https", "autre"])
def test_jamais_de_pause_de_fenetre_ni_d_autre_moteur_pour_un_site_arrete(panne):
    """Le modèle n'y est pour rien : changer de moteur, ralentir ou regarder la fenêtre ne rouvre pas un site."""
    trouvees = proposer(bloque("https://recette.exemple.test/", panne), moteurs=["gemini", "claude"])
    assert trouvees and not {"avec_pause", "a_l_ecran", "autre_moteur", "autre_modele", "sans_memoire"} & set(codes(trouvees))
    assert all(solution.source == "programme" for solution in trouvees)


def test_un_site_arrete_n_est_pas_une_anomalie_de_l_application():
    """Ni fiche d'anomalie, ni diagnostic demandé à l'IA : le programme sait déjà ce qui s'est passé."""
    run = bloque("http://localhost:8001/index.html", "refus")
    assert not needs_analysis(run)
    assert batrang.classer(run)[0] == "a_relancer" and "site" in batrang._ARRETS  # la chasse s'arrête : les variantes buteraient au même endroit


def test_phrase_dite_par_alfred():
    """Alfred ne dit à voix haute que ce qu'il peut appliquer lui-même : le reste se lit à l'écran."""
    (solution,) = proposer(bloque("http://localhost:8001/index.html", "refus"))
    assert narration.proposal_speech([solution]) == "Ma proposition est à l'écran."
    (lent,) = proposer(bloque("https://recette.exemple.test/", "delai"))
    assert narration.proposal_speech([lent]) == "Je propose : relancer."


# --- Les rapports, le bilan, la ligne de commande -----------------------------------------------------


class Muet(Pilote):
    """Un modèle qui ne doit jamais être appelé : ni pour piloter, ni pour un diagnostic."""

    def next_action(self, system, user, observation):
        raise AssertionError("le pilote a été appelé alors que le site ne s'est pas ouvert")

    def complete(self, system, user, images=(), max_tokens=None):
        raise AssertionError("un diagnostic a été demandé à l'IA pour un site qui ne s'est pas ouvert")


def test_rapports_et_bilan_d_un_site_arrete(tmp_path):
    url = f"http://127.0.0.1:{port_ferme()}/index.html"
    dossier = tmp_path / "rapports" / "20261225-150000_ct_70_site_arrete"
    run = in_thread(lambda: run_case(cas(url), Muet([]), dossier, env_path=tmp_path / ".env", moteurs=["gemini", "claude"]))

    assert (run.status, run.interruption, run.panne) == ("BLOQUE", "site", "refus")
    assert codes(run.proposees) == ["site_local"]
    assert not (dossier / "anomalie.md").exists() and not (dossier / "anomalie.html").exists()
    resultat = json.loads((dossier / "resultat.json").read_text(encoding="utf-8"))
    assert resultat["interruption"] == "site" and resultat["statut"] == "BLOQUE"
    assert [s["code"] for s in resultat["solutions_proposees"]] == ["site_local"]
    markdown = (dossier / "rapport.md").read_text(encoding="utf-8")
    assert "## Solutions proposées" in markdown and "Démarrer l'application, ou corriger le port dans l'adresse, puis relancer." in markdown
    page = (dossier / "rapport.html").read_text(encoding="utf-8")
    assert "<h3>Solutions proposées</h3>" in page and "Le site ne s&#x27;est pas ouvert" in page
    # Pour le point de recette : une exécution à relancer, pas un verdict sur l'application
    (execution,) = bilan.lire_executions(tmp_path / "rapports")
    assert execution.interruption == "site" and execution.interrompue


def test_ligne_de_commande_site_arrete(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fichier = tmp_path / "CT-70_site_arrete.md"
    fichier.write_text(f"# CT-70 Site arrêté\nURL : http://127.0.0.1:{port_ferme()}/index.html{CORPS}", encoding="utf-8")
    (tmp_path / "scenario.json").write_text(json.dumps([VERIFIER, fin("PASS", "ok")]), encoding="utf-8")
    code = in_thread(lambda: agent_main([str(fichier), "--provider", "scripted", "--scenario", str(tmp_path / "scenario.json"),
                                         "--out", str(tmp_path / "rapports")]))
    sortie = capsys.readouterr().out
    assert code != 0 and "Le site ne s'est pas ouvert : rien ne répond à l'adresse" in sortie
    assert ("l'application n'est pas démarrée sur cet ordinateur, ou elle écoute un autre port. Démarrer l'application, ou "
            "corriger le port dans l'adresse, puis relancer.") in sortie
    assert sortie.count("Solution    : ") == 1
    assert "--pause" not in sortie and "--headed" not in sortie  # aucune relance avec un réglage changé n'est proposée


# --- Dans Alfred -------------------------------------------------------------------------------------


@pytest.fixture
def arrete(alfred, monkeypatch):
    """Alfred avec un cas de démo sans IA dont le site ne répond pas."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    alfred.url_arretee = f"http://127.0.0.1:{port_ferme()}/index.html"
    (alfred.cases_dir / "CT-70_site_arrete.md").write_text(f"# CT-70 Site arrêté\nURL : {alfred.url_arretee}{CORPS}", encoding="utf-8")
    (alfred.cases_dir / "scenario_CT-70.json").write_text(json.dumps([VERIFIER] * 3 + [fin("PASS", "ok")]), encoding="utf-8")
    return alfred


def lancer(serveur, cas_, **plus):
    status, data = request(serveur, "POST", "/api/missions", {"case": cas_, "provider": "scripted", "pause": 0, **plus})
    assert status == 201, data
    return data, read_events(serveur, data["id"])


def test_alfred_site_arrete_une_etape_et_la_bonne_solution(arrete):
    _, events = lancer(arrete, "CT-70_site_arrete.md")
    verdict = events[-1]
    assert verdict["type"] == "done" and verdict["status"] == "BLOQUE"
    assert verdict["summary"] == f"Le site ne s'est pas ouvert : rien ne répond à l'adresse {arrete.url_arretee} (connexion refusée)."
    assert [event["number"] for event in events if event["type"] == "step"] == [1]
    assert verdict["solutions"] == [{
        "code": "site_local", "applicable": False, "a_copier": "", "source": "programme",
        "constat": f"Rien ne répond à l'adresse {arrete.url_arretee} : l'application n'est pas démarrée sur cet ordinateur, ou elle "
                   "écoute un autre port.",
        "proposition": "Démarrer l'application, ou corriger le port dans l'adresse, puis relancer."}]
    assert verdict["say"] == f"Je n'ai pas pu aller au bout. {verdict['summary']} Ma proposition est à l'écran."
    assert "anomalie" not in verdict["files"]  # pas de fiche d'anomalie pour un site arrêté


def test_alfred_test_de_stabilite_inutile_d_insister_sur_un_site_arrete(arrete):
    status, data = request(arrete, "POST", "/api/stabilite", {"case": "CT-70_site_arrete.md", "provider": "scripted", "pause": 0,
                                                              "fois": 3})
    assert status == 201, data
    suivante, passages = data["id"], []
    while suivante:
        passages.append(read_events(arrete, suivante)[-1])
        suivante = passages[-1]["serie"]["suivante"]
    assert len(passages) == 1 and passages[0]["status"] == "BLOQUE"  # un passage, pas trois


def test_interface_site_arrete(arrete, pw_page):
    pw_page.goto(arrete.url)
    pw_page.click("text=Site arrêté")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    bloc = pw_page.locator("#verdict .solutions")
    expect(bloc.locator(".solutions-titre")).to_have_text("Ce que je propose", timeout=40_000)
    expect(pw_page.locator(".verdict-mot")).to_have_text("Bloqué")
    expect(pw_page.locator(".verdict-resume")).to_contain_text("Le site ne s'est pas ouvert : rien ne répond à l'adresse")
    expect(bloc.locator(".solution")).to_have_count(1)
    expect(bloc.locator(".solution-proposition")).to_have_text("Démarrer l'application, ou corriger le port dans l'adresse, puis relancer.")
    expect(bloc.get_by_role("button", name="Appliquer")).to_have_count(0)  # rien à appliquer d'un clic : c'est au testeur d'agir
    expect(pw_page.locator("#etapes .etape")).to_have_count(1)
