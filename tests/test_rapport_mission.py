"""Le rapport d'une mission, pour un testeur ou un PO : une page au thème d'Alfred, avec le verdict, des chiffres,
la frise des étapes et les étapes dites en français. Les sélecteurs restent dans une annexe repliée."""

import html
import json
import re
import time

from test_bornes import servir
from test_industrialisation import in_thread

from agent.execution import run_case
from agent.libelles import q
from agent.memoire import Memory
from agent.providers import ScriptedProvider
from agent.report import write_report
from agent.report_html import build_report_html, frise
from agent.resultat import FILE, summary
from agent.runner import Agent
from agent.testcase import parse_test_case

LOGIN_OK = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}, "reason": "Étape 1 : saisie de l'identifiant"},
    {"action": "fill", "target": "#password", "args": {"text": "secret_sauce"}, "reason": "Étape 2 : saisie du mot de passe"},
    {"action": "click", "target": '[data-test="login-button"]', "reason": "Étape 3 : clic sur Connexion"},
    {"action": "check_url", "args": {"contains": "inventory"}, "reason": "Résultat attendu : page des produits"},
    {"action": "check_text", "args": {"text": "Produits"}, "reason": "Résultat attendu : titre Produits"},
    {"action": "finish", "args": {"status": "PASS", "summary": "Connexion réussie"}},
]
MAUVAIS_MOT_DE_PASSE = [
    {"action": "fill", "target": "#user-name", "args": {"text": "standard_user"}},
    {"action": "fill", "target": "#password", "args": {"text": "mauvais"}},
    {"action": "click", "target": '[data-test="login-button"]'},
    {"action": "check_url", "args": {"contains": "inventory"}, "reason": "Résultat attendu : page des produits"},
    {"action": "finish", "args": {"status": "PASS", "summary": "Connexion réussie"}},
]


def cas(demo_url, mot_de_passe="secret_sauce"):
    return parse_test_case(
        f"# CT-01 Connexion avec un utilisateur valide\nURL : {demo_url}/index.html\n\n## Étapes\n"
        f"1. Saisir « standard_user » dans le champ Identifiant\n2. Saisir « {mot_de_passe} » dans le champ Mot de passe\n"
        "3. Cliquer sur Connexion\n\n## Résultats attendus\n- L'URL contient « inventory »\n- Le titre « Produits » s'affiche\n")


class Lent(ScriptedProvider):
    """Faux modèle qui met un moment à répondre, comme un vrai, et qui en porte le nom dans le rapport."""

    name, model = "claude", "claude-haiku-5-5"

    def next_action(self, system, user, observation):
        time.sleep(0.15)
        return super().next_action(system, user, observation)


# --- Le temps de chaque étape ------------------------------------------------------------------


def test_chaque_etape_garde_son_temps(pw_page, demo_url, tmp_path):
    """Où le temps est parti : lecture de la page, réponse du modèle, action dans le navigateur."""
    run = Agent(Lent(LOGIN_OK)).run(pw_page, cas(demo_url), tmp_path / "rapport")
    assert run.status == "PASS", run.summary
    ouverture, *suite = run.steps
    assert ouverture.ia_s == 0 and ouverture.observation_s == 0 and ouverture.action_s > 0  # ouverte par le programme
    assert all(etape.ia_s >= 0.15 for etape in suite)  # le temps de réponse du modèle
    assert all(etape.observation_s > 0 and etape.action_s > 0 for etape in suite)
    debuts = [etape.debut_s for etape in run.steps]
    fins = [etape.debut_s + etape.observation_s + etape.ia_s + etape.action_s for etape in run.steps]
    assert debuts[0] >= 0 and debuts == sorted(debuts)
    assert all(fin <= suivante + 0.05 for fin, suivante in zip(fins, debuts[1:]))  # une étape finit avant la suivante
    # La conclusion du modèle (finish) prend aussi du temps : elle a sa ligne dans la frise
    assert run.conclusion["ia_s"] >= 0.15 and run.conclusion["debut_s"] >= fins[-1] - 0.05
    assert run.conclusion["debut_s"] + run.conclusion["observation_s"] + run.conclusion["ia_s"] <= run.duration_s + 0.05


class HorlogeGrossiere:
    """Le module time vu d'un Windows d'avant Python 3.13 : time.monotonic n'y avance que par pas (15,6 ms là-bas)."""

    def __init__(self, pas):
        self.pas = pas

    def monotonic(self):
        return time.monotonic() // self.pas * self.pas

    def __getattr__(self, nom):
        return getattr(time, nom)


def test_les_temps_d_une_etape_ne_dependent_pas_d_une_horloge_grossiere(pw_page, demo_url, tmp_path, monkeypatch):
    """Avec l'horloge par pas de Windows, une lecture de page plus courte que le pas valait 0 s dans le rapport,
    et la réponse du modèle un multiple du pas. Les temps se mesurent avec l'horloge fine."""
    monkeypatch.setattr("agent.runner.time", HorlogeGrossiere(0.25))  # un pas bien plus gros : sans horloge fine, presque tout vaut 0
    run = Agent(Lent(LOGIN_OK)).run(pw_page, cas(demo_url), tmp_path / "rapport")
    assert run.status == "PASS", run.summary
    ouverture, *suite = run.steps
    assert ouverture.action_s > 0 and run.duration_s > sum(etape.ia_s for etape in suite) >= 0.15 * len(suite)
    assert all(etape.observation_s > 0 and etape.action_s > 0 for etape in suite)
    assert [etape.debut_s for etape in run.steps] == sorted({etape.debut_s for etape in run.steps})  # chaque étape a son instant


def test_parcours_rejoue_de_memoire_sans_temps_d_ia(pw_page, demo_url, tmp_path):
    """Un parcours connu se rejoue sans le modèle : dans la frise, ses étapes n'ont que du temps de navigateur."""
    memoire = Memory(tmp_path / "memoire")
    premier = Agent(Lent(LOGIN_OK), memory=memoire).run(pw_page, cas(demo_url), tmp_path / "premier")
    assert premier.status == "PASS" and premier.memory_saved
    rejoue = Agent(Lent(LOGIN_OK), memory=memoire).run(pw_page, cas(demo_url), tmp_path / "second")
    de_memoire = [etape for etape in rejoue.steps if etape.source == "memoire"]
    assert rejoue.status == "PASS" and len(de_memoire) == 5 and rejoue.conclusion is None  # aucun appel au modèle
    assert all(etape.ia_s == 0 and etape.observation_s > 0 and etape.action_s > 0 for etape in de_memoire)
    debuts = [etape.debut_s for etape in rejoue.steps]
    assert debuts == sorted(debuts) and debuts[1] > 0


# --- Les étapes dans resultat.json ---------------------------------------------------------------


def test_etapes_dans_le_resultat(pw_page, demo_url, tmp_path):
    """Chaque étape, dite comme la dirait un testeur, avec son résultat et son temps : de quoi faire un rapport ou un tableau de bord."""
    run = Agent(Lent(LOGIN_OK)).run(pw_page, cas(demo_url), tmp_path / "rapport")
    bilan = summary(run)
    assert bilan["version"] == 2
    etapes = bilan["etapes"]
    assert [e["numero"] for e in etapes] == [1, 2, 3, 4, 5, 6]
    assert [e["libelle"] for e in etapes] == [
        f"Ouverture de {demo_url}/index.html",
        f"Saisie de {q('standard_user')} dans le champ {q('Identifiant')}",
        f"Saisie du mot de passe dans le champ {q('Mot de passe')}",
        f"Clic sur le bouton {q('Connexion')}",
        f"Vérification : l'URL contient {q('inventory')}",
        f"Vérification : le titre {q('Produits')} s'affiche",
    ]
    assert [e["resultat"] for e in etapes] == ["ok", "ok", "ok", "ok", "verifie", "verifie"]
    saisie = etapes[1]
    assert saisie["action"] == "fill" and saisie["raison"] == "Étape 1 : saisie de l'identifiant"
    assert saisie["technique"] == "#user-name ← « standard_user »" and saisie["capture"] == "captures/etape-02.png"
    assert saisie["ia_s"] >= 0.15 and saisie["action_s"] > 0 and saisie["debut_s"] > 0
    # Une page lue en moins de 5 ms s'écrit 0.0 : le temps se vérifie sur l'étape, et le résumé le reprend à deux décimales
    assert run.steps[1].observation_s > 0 and saisie["observation_s"] == round(run.steps[1].observation_s, 2)
    assert etapes[0]["ia_s"] == 0  # la page du cas est ouverte par le programme
    assert bilan["conclusion_ia"]["ia_s"] >= 0.15
    assert "secret_sauce" not in json.dumps(bilan, ensure_ascii=False)  # le mot de passe n'est écrit nulle part


def test_etape_en_echec_ou_refusee_dans_le_resultat(pw_page, demo_url, tmp_path):
    scenario = MAUVAIS_MOT_DE_PASSE[:3] + [
        {"action": "goto", "args": {"url": "https://ailleurs.example/"}, "reason": "La page le demande"},
        {"raw": "ceci n'est pas une action"},
    ] + MAUVAIS_MOT_DE_PASSE[3:]
    run = Agent(Lent(scenario)).run(pw_page, cas(demo_url, "mauvais"), tmp_path / "rapport")
    etapes = summary(run)["etapes"]
    refus, illisible, verification = etapes[4], etapes[5], etapes[6]
    assert illisible["ia_s"] >= 0.15 and illisible["action_s"] == 0  # le modèle a répondu, rien n'a été fait
    assert refus["resultat"] == "erreur" and refus["detail"].startswith("Adresse refusée : https://ailleurs.example/")
    assert illisible["resultat"] == "erreur" and illisible["action"] is None
    assert illisible["libelle"] == "Réponse illisible du modèle" and illisible["detail"].startswith("Réponse illisible")
    assert verification["resultat"] == "echec" and "inventory" in verification["detail"]


# --- La frise du temps -------------------------------------------------------------------------


def ligne(numero, libelle, debut, lecture, ia, action, resultat="ok"):
    return {"numero": numero, "libelle": libelle, "resultat": resultat, "debut_s": debut, "observation_s": lecture,
            "ia_s": ia, "action_s": action}


def test_frise_une_barre_par_temps_a_l_echelle():
    """Une ligne par étape : lecture de la page, réflexion de l'IA puis action, placées et dimensionnées selon le temps."""
    svg = frise([ligne(1, "Clic sur le bouton « Connexion »", 0.0, 0.5, 2.0, 0.5),
                 ligne(2, "Vérification : le titre « Produits » s'affiche", 5.0, 1.0, 0.0, 0.0, "verifie")], 10.0)
    barres = [(serie, float(x), float(largeur)) for serie, x, largeur in
              re.findall(r'<rect class="aire-(\d) anneau" x="([\d.]+)" y="\d+" width="([\d.]+)"', svg)]
    # 10 s sur 550 unités (960 de large, 330 pour les libellés, 80 pour le total) : 55 unités par seconde
    assert barres == [("2", 330.0, 27.5), ("1", 357.5, 110.0), ("2", 467.5, 27.5), ("2", 605.0, 55.0)]
    # Le total de l'étape au bout de sa barre, et le détail au survol
    assert '<text class="discret" x="503.0" y="22">3,0 s</text>' in svg and '<text class="discret" x="668.0" y="46">1,0 s</text>' in svg
    assert ("<title>1. Clic sur le bouton « Connexion » : lecture de la page 0,5 s, réflexion de l&#x27;IA 2,0 s, "
            "action 0,5 s</title>") in svg
    assert "<title>2. Vérification : le titre « Produits » s&#x27;affiche : lecture de la page 1,0 s. Vérifié</title>" in svg


def test_frise_etat_dit_par_un_signe_et_libelle_raccourci():
    """L'état d'une étape ne tient pas à la couleur seule, et un libellé long ne mord pas sur les barres."""
    long = "Vérification : le message « Votre commande a bien été enregistrée » s'affiche"
    svg = frise([ligne(1, "Clic", 0, 0, 0, 1), ligne(2, long, 1, 0, 0, 1, "verifie"), ligne(3, "Vérification", 2, 0, 0, 1, "echec"),
                 ligne(4, "Ouverture", 3, 0, 0, 1, "erreur"), ligne(0, "Conclusion de l'IA", 4, 0, 1, 0)], 5.0)
    signes = re.findall(r'<text class="(e-\w+)" x="318" y="\d+" text-anchor="end" font-weight="700">(.)</text>', svg)
    assert signes == [("e-ok", "✓"), ("e-ko", "✗"), ("e-reserves", "!")]  # une étape simplement faite n'a pas de signe
    noms = [html.unescape(nom) for nom in re.findall(r'text-anchor="end">([^<]+)</text>', svg) if len(nom) > 1]
    assert noms == ["1. Clic", "2. Vérification : le message « Votre commande…", "3. Vérification", "4. Ouverture",
                    "Conclusion de l'IA"]  # 44 caractères au plus, numéro à part
    assert html.escape(long) in svg  # le libellé entier reste lisible au survol


def test_frise_axe_du_temps_en_reperes_ronds():
    reperes = lambda svg: re.findall(r'text-anchor="middle">([^<]+)</text>', svg)  # noqa: E731
    assert reperes(frise([ligne(1, "Clic", 0, 0, 0, 33)], 33.0)) == ["0", "5 s", "10 s", "15 s", "20 s", "25 s", "30 s"]
    assert reperes(frise([ligne(1, "Clic", 0, 0, 0, 3)], 3.0)) == ["0", "0,5 s", "1 s", "1,5 s", "2 s", "2,5 s", "3 s"]
    assert reperes(frise([ligne(1, "Clic", 0, 0, 0, 200)], 200.0)) == ["0", "30 s", "1 min 00 s", "1 min 30 s", "2 min 00 s",
                                                                       "2 min 30 s", "3 min 00 s"]
    # Une action instantanée reste visible : sa barre ne descend pas sous 2 unités
    svg = frise([ligne(1, "Clic", 0, 0, 0, 0.001), ligne(2, "Attente", 0, 0, 0, 100)], 100.0)
    assert re.findall(r'<rect class="aire-2 anneau" x="330.0" y="\d+" width="([\d.]+)"', svg) == ["2.0", "550.0"]
    # Une étape qui finit après la durée annoncée ne sort pas du dessin : l'axe va jusqu'à elle
    svg = frise([ligne(1, "Clic", 0, 0, 0, 12)], 6.0)
    assert re.search(r'<rect class="aire-2 anneau" x="330.0" y="\d+" width="550.0"', svg)


# --- La page du rapport ------------------------------------------------------------------------


def mission(demo_url, tmp_path, scenario=LOGIN_OK, mot_de_passe="secret_sauce", fournisseur=Lent):
    """Une exécution complète, comme depuis Alfred ou la ligne de commande : navigateur, rapport, tests générés."""
    return in_thread(lambda: run_case(cas(demo_url, mot_de_passe), fournisseur(scenario),
                                      tmp_path / "rapports" / "20261224-190000_ct_01", env_path=tmp_path / ".env"))


def test_rapport_html_ecrit_avec_le_rapport(demo_url, tmp_path):
    run = mission(demo_url, tmp_path)
    assert run.status == "PASS", run.summary
    assert run.html_path == run.out_dir / "rapport.html" and run.html_path.is_file()
    bilan = json.loads((run.out_dir / FILE).read_text(encoding="utf-8"))
    assert bilan["fichiers"]["rapport_html"] == "rapport.html" and bilan["fichiers"]["rapport"] == "rapport.md"


def test_rapport_html_pour_un_lecteur_qui_ne_code_pas(demo_url, tmp_path):
    """Le verdict d'abord, puis des chiffres, puis les étapes en français. Les sélecteurs sont dans l'annexe repliée."""
    run = mission(demo_url, tmp_path)
    page = run.html_path.read_text(encoding="utf-8")
    texte = html.unescape(re.sub(r"<[^>]+>", " ", page[page.index("<body"):]))
    assert "<h1>Rapport de mission : CT-01 Connexion avec un utilisateur valide</h1>" in page
    assert '<span class="verdict OK">Réussi</span> Connexion réussie' in page
    for titre in ("1. Verdict", "2. En chiffres", "3. Où le temps est parti", "4. Étapes", "5. Vérifications",
                  "6. Fichiers produits", "Annexe technique"):
        assert f">{titre}</h2>" in page, titre
    # Les chiffres
    cartes = {html.unescape(libelle): valeur for valeur, libelle in re.findall(r'<div class="carte"><b>([^<]+)</b>([^<]+)</div>', page)}
    assert cartes["Étapes"] == "6" and cartes["Vérifications réussies"] == "2 sur 2" and cartes["Appels à l'IA"] == "6"
    assert re.fullmatch(r"\d+(,\d)? s", cartes["Durée"]) and re.fullmatch(r"\d+(,\d)? s", cartes["Réflexion de l'IA"])
    assert "Navigateur" in cartes
    # Les étapes, dites comme un testeur les dirait
    for libelle in (f"Saisie de {q('standard_user')} dans le champ {q('Identifiant')}",
                    f"Saisie du mot de passe dans le champ {q('Mot de passe')}", f"Clic sur le bouton {q('Connexion')}",
                    f"Vérification : le titre {q('Produits')} s'affiche"):
        assert libelle in texte, libelle
    assert "Étape 1 : saisie de l'identifiant" in texte  # la raison donnée par l'agent
    assert page.count('class="etat e-ok">Vérifié') == 2
    # Les sélecteurs : seulement dans l'annexe repliée
    avant_annexe, annexe = page.split(">Annexe technique</h2>")
    assert "#user-name" not in avant_annexe and "data-test" not in avant_annexe
    assert "<details><summary>Détail technique des étapes" in annexe and "#user-name" in annexe
    assert "<details><summary>Cas de test exécuté" in annexe
    # Les captures et les fichiers produits
    assert page.count('<img src="captures/etape-') == 6
    # Le lecteur sait d'où vient le jaune d'une capture, et un lien ne remplace pas le rapport dans la fenêtre d'Alfred
    assert ('<h2>4. Étapes</h2><p class="meta">Sur la capture d\'une vérification, le surlignage jaune marque ce qui a été '
            "vérifié. Il est ajouté par Alfred sur l'image : le site ne l'affiche pas.</p>") in page
    assert page.count('<base target="_blank">') == 1 and page.index("<base") < page.index("<style>")
    for fichier in ("rapport.md", run.script_path.name, run.robot_path.name, run.feature_path.name):
        assert f'href="{fichier}"' in page, fichier
    assert "secret_sauce" not in page  # le mot de passe n'est écrit nulle part


def test_rapport_html_d_un_echec(demo_url, tmp_path):
    """Un échec se lit sans descendre : le verdict, la vérification en échec, la fiche d'anomalie."""
    run = mission(demo_url, tmp_path, MAUVAIS_MOT_DE_PASSE, "mauvais", ScriptedProvider)
    assert run.status == "FAIL"
    page = run.html_path.read_text(encoding="utf-8")
    assert '<span class="verdict KO">Échec</span>' in page
    assert 'class="etat e-ko">Échec' in page and "1 sur 1" not in page
    cartes = {html.unescape(libelle): valeur for valeur, libelle in re.findall(r'<div class="carte"><b>([^<]+)</b>([^<]+)</div>', page)}
    assert cartes["Vérifications réussies"] == "0 sur 1" and cartes["Appels à l'IA"] == "aucun (démo sans IA)"
    # Le rapport en page mène à la fiche en page (anomalie.html), pas au texte brut
    assert 'href="anomalie.html"' in page and run.anomaly_html_path.is_file() and "<h3>Analyse de l'échec</h3>" in page


def test_rapport_html_ne_laisse_passer_aucune_balise(pw_page, demo_url, tmp_path):
    """Le texte d'une page testée arrive dans le rapport (libellés, messages) : il reste du texte, jamais du code."""
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_text(
        '<button id="piege">&lt;script&gt;alert(1)&lt;/script&gt;&lt;img src=x onerror=alert(2)&gt;</button>'
        "<p>&lt;script&gt;alert(5)&lt;/script&gt;</p>", encoding="utf-8")
    serveur, adresse = servir(tmp_path / "site")
    try:
        piege = parse_test_case(f"# CT-66 <script>alert(3)</script>\nURL : {adresse}/index.html\n\n## Étapes\n1. Cliquer\n")
        run = Agent(ScriptedProvider([
            {"action": "click", "target": "#piege", "reason": "<b onmouseover=alert(4)>raison</b>"},
            {"action": "check_text", "args": {"text": "<script>alert(5)</script>"}},
            {"action": "finish", "args": {"status": "PASS", "summary": "<script>alert(6)</script>"}},
        ])).run(pw_page, piege, tmp_path / "rapport")
    finally:
        serveur.shutdown()
    page = build_report_html(run)
    assert "<script" not in page and "<img src=x" not in page and "<b onmouseover" not in page
    for numero in (1, 3, 5, 6):  # le bouton de la page, le titre du cas, le texte vérifié, la conclusion du modèle
        assert f"&lt;script&gt;alert({numero})&lt;/script&gt;" in page, numero
    assert "&lt;b onmouseover=alert(4)&gt;raison&lt;/b&gt;" in page
    # Et même ouverte comme un fichier, la page interdit tout script
    assert ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\' data: file:; '
            'style-src \'unsafe-inline\'">') in page


def test_rapport_html_situe_le_cas_dans_le_temps(pw_page, demo_url, tmp_path):
    """Une statistique qui parle : ce cas passe-t-il d'habitude, et en combien de temps ?"""
    rapports = tmp_path / "rapports"
    titre = "CT-01 Connexion avec un utilisateur valide"
    passes = [("20261220-090000_ct_01", titre, "PASS", 10.0), ("20261221-101500_ct_01", titre, "FAIL", 14.0),
              ("20261222-090000_ct_01", titre, "BLOQUE", 30.0), ("20261223-090000_ct_01", titre, "PASS", 12.0),
              ("20261223-100000_ct_02", "CT-02 Un autre cas", "FAIL", 99.0)]
    for dossier, nom, statut, secondes in passes:
        (rapports / dossier).mkdir(parents=True)
        (rapports / dossier / "resultat.json").write_text(json.dumps(
            {"titre": nom, "statut": statut, "debut": f"2026-12-{dossier[6:8]}T{dossier[9:11]}:{dossier[11:13]}:00",
             "duree_s": secondes}), encoding="utf-8")
    run = Agent(ScriptedProvider(LOGIN_OK)).run(pw_page, cas(demo_url), rapports / "20261224-190000_ct_01")
    write_report(run)  # comme dans une vraie exécution : le rapport Markdown de ce passage est déjà dans le dossier
    page = build_report_html(run)
    texte = html.unescape(re.sub(r"<[^>]+>", " ", page))
    assert "Ce cas dans le temps : 5 passages, 3 réussis." in texte  # ce passage n'est compté qu'une fois
    assert "Durée habituelle : 13 s." in texte  # la médiane des passages d'avant : 10, 12, 14 et 30 s
    passages = re.findall(r'<span class="passage (\w+)" title="([^"]+)">(.)</span>', page)
    assert [(classe, signe) for classe, _, signe in passages] == [("OK", "✓"), ("KO", "✗"), ("reserves", "!"), ("OK", "✓"), ("OK", "✓")]
    assert passages[1][1] == "21/12 à 10:15 : Échec, 14 s" and passages[4][1].endswith(": Réussi, ce passage")
    assert "CT-02" not in page and "99" not in texte.split("Ce cas dans le temps")[1].split("3. Où le temps")[0]


def test_rapport_html_historique_avec_un_resultat_abime(pw_page, demo_url, tmp_path):
    """Un resultat.json retouché à la main, ou abîmé, ne casse pas le rapport d'une nouvelle mission et n'y écrit rien."""
    rapports = tmp_path / "rapports"
    titre = "CT-01 Connexion avec un utilisateur valide"
    for dossier, statut, debut in (("20261219-090000_ct_01", "PASS", 12345), ("20261220-090000_ct_01", '"><b>inconnu', "2026-12-20T09:00:00"),
                                   ("20261221-090000_ct_01", ["PASS"], "2026-12-21T09:00:00"),
                                   ("20261222-090000_ct_01", "PASS", "2026-12-22T09:00:00")):
        (rapports / dossier).mkdir(parents=True)
        (rapports / dossier / "resultat.json").write_text(json.dumps({"titre": titre, "statut": statut, "debut": debut}),
                                                          encoding="utf-8")
    run = Agent(ScriptedProvider(LOGIN_OK)).run(pw_page, cas(demo_url), rapports / "20261224-190000_ct_01")
    page = build_report_html(run)
    carres = re.findall(r'<span class="passage (\w+)" title="([^"]+)">(.)</span>', page)
    assert [(classe, signe) for classe, _, signe in carres] == [("OK", "✓"), ("neutre", "?"), ("neutre", "?"), ("OK", "✓"), ("OK", "✓")]
    assert carres[0][1] == "date inconnue : Réussi"  # une date illisible ne casse pas le tri des passages
    assert carres[1][1] == "20/12 à 09:00 : &quot;&gt;&lt;b&gt;inconnu" and "<b>inconnu" not in page
    assert "Ce cas dans le temps : 5 passages, 3 réussis." in html.unescape(re.sub(r"<[^>]+>", " ", page))


def test_rapport_html_premier_passage_sans_historique(pw_page, demo_url, tmp_path):
    run = Agent(ScriptedProvider(LOGIN_OK)).run(pw_page, cas(demo_url), tmp_path / "rapports" / "20261224-190000_ct_01")
    page = build_report_html(run)
    assert "Ce cas dans le temps" not in page and 'class="passage' not in page
