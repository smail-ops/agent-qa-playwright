"""Analyse des échecs : fiche d'anomalie toujours rédigée, diagnostic du modèle quand il y en a un."""

import json
import re

import pytest
from test_agent import make_case

from agent import browser
from agent.anomalie import build_anomaly, diagnose, expected_results, needs_analysis, parse_diagnosis, write_anomaly
from agent.providers import ProviderError, ScriptedProvider
from agent.report import build_report
from agent.runner import STOPPED_SUMMARY, Agent
from agent.testcase import parse_test_case

CASE = """# CT-04 Connexion avec un mot de passe incorrect
URL : {url}/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Saisir « mauvais » dans le champ Mot de passe
3. Cliquer sur Connexion

## Résultats attendus
- La page des produits s'affiche : le texte « Produits » est visible
- L'URL contient « inventory »
"""

ECHEC = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
    {"action": "fill", "target": "#password", "args": {"text": "mauvais"}},
    {"action": "click", "target": "#bouton-absent"},  # tentative ratée, corrigée ensuite
    {"action": "click", "target": '[data-test="login-button"]'},
    {"action": "check_text", "args": {"text": "Produits"}},
    {"action": "finish", "args": {"status": "FAIL", "summary": "La page des produits ne s'affiche pas."}},
]

DIAGNOSTIC = {"nature": "bug", "gravite": "Majeure", "titre": "La connexion échoue avec un utilisateur valide",
              "explication": "Le message d'erreur s'affiche après le clic sur Connexion.",
              "suggestion": "Vérifier le mot de passe de test, puis rejouer le test."}


class FauxModele:
    """Un vrai modèle pour l'analyse (la démo sans IA n'en demande pas), qui répond ce qu'on lui donne."""

    name, model = "gemini", "faux modèle"

    def __init__(self, reponse):
        self.reponse, self.recu = reponse, None

    def complete(self, system, user, images=(), max_tokens=None):
        self.recu, self.images = (system, user), list(images)
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return self.reponse


@pytest.fixture
def echec(pw_page, demo_url, tmp_path, monkeypatch):
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)  # la vérification qui échoue n'attend pas 3 s
    case = parse_test_case(CASE.format(url=demo_url))
    return Agent(ScriptedProvider(ECHEC)).run(pw_page, case, tmp_path / "rapport")


def test_fiche_d_anomalie_sans_ia(echec, demo_url):
    """Démo sans IA : la fiche est complète, seul le diagnostic manque, et elle le dit."""
    assert echec.status == "FAIL" and needs_analysis(echec)
    diagnosis, missing = diagnose(echec, ScriptedProvider([]))
    assert diagnosis is None and "démo sans IA" in missing
    fiche = build_anomaly(echec, diagnosis, missing)

    assert fiche.startswith("# Fiche d'anomalie : Texte « Produits » absent de la page\n")
    assert "| Gravité proposée | À qualifier |" in fiche
    reproduire = fiche.split("## Étapes pour reproduire\n\n")[1].split("\n\n")[0]
    assert reproduire.splitlines() == [
        f"1. Ouvrir {demo_url}/index.html",
        "2. Saisir « standard_user » dans le champ « Identifiant »",
        "3. Saisir « [mot de passe] » dans le champ « Mot de passe »",  # le mot de passe du cas n'est jamais écrit
        "4. Cliquer sur le bouton « Connexion »",  # la tentative ratée sur #bouton-absent n'y figure pas
    ]
    assert "- Texte « Produits » absent de la page" in fiche
    assert f"- Page affichée à la fin : {demo_url}/index.html" in fiche
    assert "- La page des produits s'affiche : le texte « Produits » est visible" in fiche  # résultat attendu du cas
    assert "![Étape 6](captures/etape-06.png)" in fiche
    assert "Pas de diagnostic : démo sans IA" in fiche
    assert "mauvais" not in fiche  # ni dans les étapes, ni dans le cas de test recopié en bas de la fiche


def test_diagnostic_du_modele(echec, tmp_path):
    modele = FauxModele(json.dumps(DIAGNOSTIC, ensure_ascii=False))
    calls = echec.model_calls
    diagnosis, missing = diagnose(echec, modele)
    assert missing == "" and diagnosis["nature"] == "bug" and diagnosis["gravite"] == "majeure"
    assert echec.model_calls == calls + 1
    system, user = modele.recu
    assert "N'invente aucun fait" in system
    assert "Texte « Produits » absent de la page" in user and "## Page à la fin du test" in user
    assert modele.images == []  # sans la vision, le modèle ne reçoit que du texte

    write_anomaly(echec, diagnosis)
    fiche = echec.anomaly_path.read_text(encoding="utf-8")
    assert fiche.startswith("# Fiche d'anomalie : La connexion échoue avec un utilisateur valide\n")
    assert "| Nature probable | Bug de l'application (avis de l'IA) |" in fiche
    assert "**Bug de l'application**, gravité majeure." in fiche and "à confirmer par un testeur" in fiche
    report = build_report(echec)
    assert "## Analyse de l'échec" in report and "[Fiche d'anomalie](anomalie.md)" in report


def test_consigne_du_diagnostic_le_resultat_attendu_fait_foi(echec):
    """Un résultat attendu non obtenu, étapes jouées comme écrites : c'est l'application. L'IA ne juge pas si l'écart est voulu.

    Vu le 24/12/2026 sur CT-30 : deux images cassées sur trois, verdict Échec juste, mais avis « problème du test » parce que
    la page s'appelle « Broken Images ». Déjà vu le 22/12 sur un vrai défaut de BlazeDemo.
    """
    modele = FauxModele(json.dumps(DIAGNOSTIC, ensure_ascii=False))
    diagnose(echec, modele)
    consigne = " ".join(modele.recu[0].split())
    assert "Le résultat attendu écrit dans le cas de test fait foi" in consigne
    assert "Le nom de la page, son contenu ou son but apparent ne prouvent rien" in consigne
    assert '"test" seulement si les faits montrent' in consigne
    assert "garde \"bug\" et dis ton doute dans la suggestion" in consigne
    assert "ambigu ou dépassé" not in consigne  # l'ancienne porte de sortie


@pytest.mark.parametrize("reponse, raison", [
    ("ce n'est pas du JSON", "illisible"),
    (json.dumps({**DIAGNOSTIC, "nature": "météo"}), "nature"),
    (json.dumps({**DIAGNOSTIC, "titre": " "}), "titre"),
    (ProviderError("quota du jour épuisé"), "n'a pas pu répondre"),
])
def test_diagnostic_inutilisable(echec, reponse, raison):
    diagnosis, missing = diagnose(echec, FauxModele(reponse))
    assert diagnosis is None and raison in missing
    assert "Pas de diagnostic" in build_anomaly(echec, diagnosis, missing)


def test_analyse_d_un_blocage(pw_page, demo_url, tmp_path):
    """Trois erreurs de suite : l'action qui bloque figure dans les étapes, avec son erreur."""
    scenario = [{"action": "click", "target": "#bouton-absent"}] * 3
    run = Agent(ScriptedProvider(scenario)).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert run.status == "BLOQUE" and needs_analysis(run)
    fiche = build_anomaly(run, None, "non demandé")
    assert fiche.startswith("# Analyse du blocage : 3 erreurs de suite")
    assert "Cliquer sur l'élément [-1] (l'action échoue : Aucun élément [-1] sur la page actuelle)" in fiche


def test_pas_de_fiche_quand_ce_n_est_pas_un_echec(echec):
    for status, summary in (("PASS", "ok"), ("BLOQUE", STOPPED_SUMMARY), ("BLOQUE", "Le modèle n'a pas pu répondre : quota")):
        echec.status, echec.summary = status, summary
        assert not needs_analysis(echec), summary


def test_resultats_attendus_du_cas():
    assert expected_results("# CT\nURL : x\n## Étapes\n1. a\n## Résultat attendu\n- b\n2. c\n## Notes\n- d") == ["b", "c"]


def test_diagnostic_normalise():
    data = parse_diagnosis('Voici : ```json\n{"nature": "Application", "gravité": "majeur", "titre": "T", '
                           '"explication": "E", "suggestion": "S"}\n```')
    assert data == {"nature": "bug", "gravite": "majeure", "titre": "T", "explication": "E", "suggestion": "S", "sources": []}


def test_diagnostic_jamais_la_capture_brute_du_rapport(echec):
    """La capture d'une étape, dans le rapport, n'est pas masquée : elle ne part pas à l'IA, même avec la vision.

    Le diagnostic revoit seulement la capture que l'IA a déjà reçue, données personnelles cachées (test_oracle.py).
    """
    echec.vision = True  # mais aucune capture masquée n'a été gardée pour l'étape qui échoue
    assert echec.steps[-1].screenshot and (echec.out_dir / echec.steps[-1].screenshot).read_bytes().startswith(b"\x89PNG")
    modele = FauxModele(json.dumps(DIAGNOSTIC, ensure_ascii=False))
    diagnose(echec, modele)
    assert modele.images == []


def test_etapes_pour_reproduire_avec_cadre_fenetre_et_attente():
    """La réponse à une fenêtre accompagne l'action qui l'ouvre ; un élément d'un cadre cite son cadre."""
    from agent.actions import Action
    from agent.anomalie import reproduction_step
    from agent.browser import ActionResult, Element
    from agent.runner import Step

    note = Element(1, "body", None, "", {"aria": "Note", "editable": True}, "#note",
                   frame=[{"css": "#editeur", "nth": None, "label": "Éditeur"}])
    saisie = Step(2, Action("fill", {"ref": 1, "text": "Bonjour"}), ActionResult(True, "ok", note))
    assert reproduction_step(saisie) == "Saisir « Bonjour » dans la zone de texte « Note » du cadre « Éditeur »"
    fenetre = {"type": "confirm", "message": "Sûr ?", "accepted": False, "text": None}
    clic = Step(3, Action("click", {"ref": 2}), ActionResult(True, "ok", Element(2, "button", None, "Envoyer", {}, "#e"), dialog=fenetre))
    assert reproduction_step(clic) == "Cliquer sur le bouton « Envoyer », puis répondre Annuler à la fenêtre « Sûr ? »"
    assert reproduction_step(Step(4, Action("dialog", {"accept": True}), ActionResult(True, "ok"))) is None
    attente = Step(5, Action("wait", {"seconds": 10, "text": "Chargé"}), ActionResult(True, "ok"))
    assert reproduction_step(attente) == "Attendre l'affichage de « Chargé » (10 s au plus)"


def test_erreur_technique_eclairee_par_la_documentation(pw_page, demo_url, tmp_path, monkeypatch):
    """Une erreur de Playwright : le programme lit la page officielle qui en parle, le modèle n'en cite que des extraits."""
    from agent import documentation
    from test_documentation import DOCUSAURUS, INPUT

    monkeypatch.setattr(documentation, "fetch", lambda url, timeout=None: DOCUSAURUS if url == INPUT else "")
    scenario = [
        {"action": "fill", "target": '[data-test="login-button"]', "args": {"text": "standard_user"}},  # un bouton, pas un champ
        {"action": "finish", "args": {"status": "BLOQUE", "summary": "Impossible de remplir le champ"}},
    ]
    run = Agent(ScriptedProvider(scenario)).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert run.status == "BLOQUE" and "Erreur Playwright" in run.steps[1].result.detail

    modele = FauxModele(json.dumps({**DIAGNOSTIC, "nature": "test", "sources": [1, 5]}, ensure_ascii=False))
    diagnosis, missing = diagnose(run, modele)
    assert missing == "" and diagnosis["sources"] == [
        {"titre": "Playwright : Input : saisie, clavier, fichiers, survol, glisser-déposer, Text input", "url": INPUT + "#text-input"}]
    user = modele.recu[1]
    assert "## Documentation officielle de Playwright (extraits numérotés)" in user
    assert "[1] Playwright : Input : saisie, clavier, fichiers, survol, glisser-déposer, Text input" in user

    fiche = build_anomaly(run, diagnosis)
    assert "**Dans la documentation officielle :**" in fiche and f"({INPUT}#text-input)" in fiche
    run.anomaly_path, run.diagnosis = tmp_path / "anomalie.md", diagnosis
    assert f"Documentation officielle : [Playwright : Input" in build_report(run)


def test_echec_fonctionnel_sans_documentation(echec):
    """Une vérification en échec n'est pas une erreur technique : pas de documentation, pas de lien."""
    from agent.anomalie import read_documentation

    assert read_documentation(echec) is None
    modele = FauxModele(json.dumps({**DIAGNOSTIC, "sources": [1]}, ensure_ascii=False))
    diagnosis, _ = diagnose(echec, modele)
    assert diagnosis["sources"] == [] and "Documentation officielle" not in modele.recu[1]
    assert "Dans la documentation officielle" not in build_anomaly(echec, diagnosis)


# --- La fiche d'anomalie a sa page, comme le rapport ------------------------------------------------------


def test_fiche_d_anomalie_en_page(echec, demo_url):
    """La même fiche, mise en forme : elle s'ouvre dans Alfred ou dans un navigateur, s'imprime, et ne contient aucun script.
    Le texte du modèle et celui de la page testée y restent du texte."""
    import html

    from agent.smoke import META_SECURITE

    diagnostic = parse_diagnosis(json.dumps({**DIAGNOSTIC, "titre": "La connexion <b>échoue</b> avec un utilisateur valide",
                                             "explication": "Le message <script>alert(1)</script> s'affiche après le clic."}))
    write_anomaly(echec, diagnostic)
    assert echec.anomaly_path == echec.out_dir / "anomalie.md" and echec.anomaly_html_path == echec.out_dir / "anomalie.html"
    assert echec.anomaly_path.read_text(encoding="utf-8") == build_anomaly(echec, diagnostic)  # la fiche en texte ne change pas
    page = echec.anomaly_html_path.read_text(encoding="utf-8")
    texte = html.unescape(page)
    assert page.startswith("<!DOCTYPE html>") and "<script" not in page and "<b>échoue" not in page
    assert META_SECURITE in page and '<base target="_blank">' in page and '<html lang="fr">' in page
    assert "<h1>Fiche d&#x27;anomalie : La connexion &lt;b&gt;échoue&lt;/b&gt; avec un utilisateur valide</h1>" in page
    assert f'<p class="meta">CT-04 Connexion avec un mot de passe incorrect · {echec.started_at:%d/%m/%Y à %H:%M} · {demo_url}/index.html</p>' in page
    assert '<span class="verdict KO">Échec</span> La page des produits ne s&#x27;affiche pas.' in page
    # Gravité et nature : des avis de l'IA, dits comme tels
    assert '<div class="carte"><b class="g-Majeure">Majeure</b>Gravité proposée</div>' in page
    assert '<div class="carte"><b>Bug de l&#x27;application</b>Nature probable, selon l&#x27;IA</div>' in page
    # Reproduire, obtenu, attendu
    reproduire = page.split("<h2>Étapes pour reproduire</h2>")[1].split("</ol>")[0]
    assert re.findall(r"<li>(.*?)</li>", html.unescape(reproduire)) == [
        f"Ouvrir {demo_url}/index.html", "Saisir « standard_user » dans le champ « Identifiant »",
        "Saisir « [mot de passe] » dans le champ « Mot de passe »", "Cliquer sur le bouton « Connexion »"]
    obtenu = page.split("<h2>Résultat obtenu</h2>")[1].split("</ul>")[0]
    assert "<li>Texte « Produits » absent de la page</li>" in html.unescape(obtenu) and "Page affichée à la fin" in obtenu
    attendu = page.split("<h2>Résultat attendu</h2>")[1].split("</ul>")[0]
    assert html.unescape(attendu).count("<li>") == 2 and "L'URL contient « inventory »" in html.unescape(attendu)
    # La capture, en lien vers l'image en grand
    assert ('<a href="captures/etape-06.png"><img class="capture" src="captures/etape-06.png" '
            'alt="La page à l&#x27;étape 6, au moment de l&#x27;échec"></a>') in page
    assert (echec.out_dir / "captures" / "etape-06.png").is_file()
    # Le diagnostic, présenté comme un avis à confirmer
    diagnostic_html = page.split("<h2>Diagnostic proposé par l&#x27;IA</h2>")[1].split("<h2>")[0]
    assert "<b>Bug de l&#x27;application</b>, gravité majeure." in diagnostic_html
    assert "Le message &lt;script&gt;alert(1)&lt;/script&gt; s&#x27;affiche après le clic." in diagnostic_html
    assert "<b>Suggestion :</b> Vérifier le mot de passe de test, puis rejouer le test." in diagnostic_html
    assert "à confirmer par un testeur" in diagnostic_html
    # Les pièces jointes mènent au rapport en page ; le cas exécuté est replié, sans mot de passe
    assert '<li><a href="rapport.html">Rapport complet de l&#x27;exécution</a></li>' in page
    assert "<details><summary>Cas de test exécuté</summary><pre>" in page
    assert "mauvais" not in page and "Saisir « [mot de passe] » dans le champ Mot de passe" in texte


def test_fiche_en_page_sans_diagnostic(echec):
    """Démo sans IA : la page dit qu'il n'y a pas de diagnostic, et ne propose ni gravité ni nature."""
    write_anomaly(echec, None, "la démo sans IA ne demande pas de diagnostic")
    page = echec.anomaly_html_path.read_text(encoding="utf-8")
    assert "<h1>Fiche d&#x27;anomalie : Texte « Produits » absent de la page</h1>" in page
    assert '<div class="carte"><b>À qualifier</b>Gravité proposée</div>' in page
    assert '<div class="carte"><b>À qualifier</b>Nature probable</div>' in page and "selon l" not in page.split("Nature probable")[1][:20]
    assert "<p>Pas de diagnostic : la démo sans IA ne demande pas de diagnostic.</p>" in page
    assert "Suggestion" not in page and "à confirmer par un testeur" not in page


def test_analyse_d_un_blocage_en_page(pw_page, demo_url, tmp_path):
    """Un blocage n'est pas un échec : le titre et la couleur le disent."""
    run = Agent(ScriptedProvider([{"action": "click", "target": "#bouton-absent"}] * 3)).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    write_anomaly(run, None, "non demandé")
    page = run.anomaly_html_path.read_text(encoding="utf-8")
    assert "<h1>Analyse du blocage : 3 erreurs de suite" in page and '<span class="verdict reserves">Bloqué</span>' in page
    assert "<title>Analyse du blocage : 3 erreurs de suite" in page


def test_les_documents_d_une_execution_menent_a_la_page_de_la_fiche(echec):
    """Le rapport en page mène à la fiche en page ; le rapport en texte, à la fiche en texte. resultat.json donne les deux."""
    from agent.report import write_report
    from agent.report_html import write_report_html
    from agent.resultat import summary

    write_anomaly(echec, None, "non demandé")
    write_report(echec)
    write_report_html(echec)
    assert '<a href="anomalie.html">Fiche d' in echec.html_path.read_text(encoding="utf-8")
    assert "[Fiche d'anomalie](anomalie.md)" in echec.report_path.read_text(encoding="utf-8")
    fichiers = summary(echec)["fichiers"]
    assert (fichiers["anomalie"], fichiers["anomalie_html"]) == ("anomalie.md", "anomalie.html")


def test_la_ligne_de_commande_donne_la_page_de_la_fiche(demo_url, tmp_path, capsys, monkeypatch):
    """Un test en échec lancé en ligne de commande : la fiche à ouvrir est sa page, comme pour le rapport."""
    from test_industrialisation import in_thread

    from agent.__main__ import main

    monkeypatch.chdir(tmp_path)  # un fichier .env de l'ordinateur ne compte pas
    cas, scenario = tmp_path / "cas.md", tmp_path / "scenario.json"
    cas.write_text(f"# CT-07 Titre absent\nURL : {demo_url}/index.html\n\n## Résultats attendus\n- La page affiche « Introuvable »\n",
                   encoding="utf-8")
    scenario.write_text(json.dumps([{"action": "check_text", "args": {"text": "Introuvable"}},
                                    {"action": "finish", "args": {"status": "FAIL", "summary": "Texte absent."}}]), encoding="utf-8")
    code = in_thread(lambda: main([str(cas), "--provider", "scripted", "--scenario", str(scenario), "--out", str(tmp_path / "rapports")]))
    sortie = capsys.readouterr().out
    (dossier,) = (tmp_path / "rapports").iterdir()
    assert code == 1 and (dossier / "anomalie.html").is_file() and (dossier / "anomalie.md").is_file()
    assert f"Anomalie    : {dossier / 'anomalie.html'} (à ouvrir dans un navigateur ; en Markdown : anomalie.md)\n" in sortie


def test_fiche_en_page_tout_ce_qui_vient_d_ailleurs_reste_du_texte(pw_page, demo_url, tmp_path, monkeypatch):
    """Le titre de la page testée, le cas de test et le texte du modèle peuvent contenir des balises : la fiche les montre,
    elle ne les exécute pas. Ses liens vers la documentation sont en https, ou ne sont pas."""
    from agent.codegen import write_script
    from agent.codegen_gherkin import write_gherkin
    from agent.codegen_robot import write_robot

    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    piege = "<html><head><title>Boutique <img src=x onerror=alert(1)></title></head><body><h1>Bienvenue</h1></body></html>"
    pw_page.route("**/piege.html", lambda route: route.fulfill(body=piege, content_type="text/html; charset=utf-8"))
    cas = parse_test_case(f"# CT-31 Total <b>affiché</b>\nURL : {demo_url}/piege.html\n\n## Étapes\n1. Lire le total <i>TTC</i>\n\n"
                          "## Résultats attendus\n- La page affiche « <s>Total</s> »\n")
    run = Agent(ScriptedProvider([{"action": "check_text", "args": {"text": "<s>Total</s>"}},
                                  {"action": "finish", "args": {"status": "FAIL", "summary": "Le total <u>manque</u>."}}])
                ).run(pw_page, cas, tmp_path / "rapport")
    write_script(run)
    write_robot(run)
    write_gherkin(run)
    diagnostic = parse_diagnosis(json.dumps({**DIAGNOSTIC, "suggestion": "Ouvrir <a href=x>ce lien</a>."}))
    diagnostic["sources"] = [{"titre": "Playwright <b>Input</b>", "url": "https://playwright.dev/python/docs/input"},
                             {"titre": "Piège", "url": "javascript:alert(1)"}, {"titre": "En clair", "url": "http://exemple.test/doc"}]
    write_anomaly(run, diagnostic)
    page = run.anomaly_html_path.read_text(encoding="utf-8")
    for balise in ("<img src=x", "<b>affiché", "<i>TTC", "<s>Total", "<u>manque", "<a href=x>", "<b>Input", "<script"):
        assert balise not in page, balise
    assert "<title>Fiche d&#x27;anomalie : La connexion échoue avec un utilisateur valide</title>" in page
    assert '<p class="meta">CT-31 Total &lt;b&gt;affiché&lt;/b&gt; · ' in page
    assert "</span> Le total &lt;u&gt;manque&lt;/u&gt;.</p>" in page
    assert "<li>Texte « &lt;s&gt;Total&lt;/s&gt; » absent de la page</li>" in page  # résultat obtenu
    assert f"<li>Page affichée à la fin : {demo_url}/piege.html (titre : « Boutique &lt;img src=x onerror=alert(1)&gt; »)</li>" in page
    assert "<li>La page affiche « &lt;s&gt;Total&lt;/s&gt; »</li>" in page  # résultat attendu
    assert "<p><b>Suggestion :</b> Ouvrir &lt;a href=x&gt;ce lien&lt;/a&gt;.</p>" in page
    assert "1. Lire le total &lt;i&gt;TTC&lt;/i&gt;" in page.split("<summary>Cas de test exécuté</summary>")[1]
    # Les liens : la documentation officielle en https seulement, puis les fichiers de l'exécution
    assert ('<p><b>Dans la documentation officielle :</b></p><ul><li><a href="https://playwright.dev/python/docs/input" rel="noopener">'
            "Playwright &lt;b&gt;Input&lt;/b&gt;</a></li></ul>") in page
    assert "javascript:" not in page and "exemple.test/doc" not in page
    assert ('<h2>Pièces jointes</h2><ul><li><a href="rapport.html">Rapport complet de l&#x27;exécution</a></li>'
            '<li><a href="test_ct_31_total_b_affiche_b.py">Test pytest</a> : il rejoue le parcours et reproduit l&#x27;échec</li>'
            '<li><a href="ct_31_total_b_affiche_b.robot">Test Robot Framework</a> : il rejoue le parcours et reproduit l&#x27;échec</li>'
            '<li><a href="ct_31_total_b_affiche_b.feature">Scénario Gherkin</a> : le parcours en langage métier, à joindre au ticket</li></ul>') in page
