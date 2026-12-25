"""Batrang dans Alfred : le bouton demande des variantes à une seconde IA, le testeur coche, Alfred les joue une par une.

Demandé le 24/12/2026 (« feu vert pour le chasseur de bugs », « il s'appellera Batrang »). Les garde-fous promis :
la seconde IA ne pilote pas le navigateur, ses variantes restent sur le terrain du cas, elle ne voit aucun mot de passe,
leur nombre est plafonné, et rien ne se joue sans l'accord du testeur.
"""

import json
import re
import shutil
from pathlib import Path

import pytest
from test_alfred import FauxGemini, alfred, politique, read_events, request  # noqa: F401  (alfred : le serveur des tests)
from test_solutions import suite

from agent import batrang
from agent.resultat import read_results
from alfred import missions as alfred_missions
from alfred import server as alfred_server

DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"
CT90 = "demo/CT-90_demo_tri_et_commande.md"
TITRE = "CT-90 Démo locale : tri, panier et commande"
CONSTAT = "Texte « Merci, votre commande est enregistrée » présent alors qu'il devrait être absent"


@pytest.fixture
def chasseur(alfred, demo_url):
    """Alfred avec CT-90, son scénario de démo, et la démo sans IA de Batrang (trois variantes écrites d'avance)."""
    source = DEMO / "CT-90_demo_tri_et_commande.md"
    (alfred.cases_dir / CT90).write_text(source.read_text(encoding="utf-8").replace("http://localhost:8000", demo_url), encoding="utf-8")
    shutil.copy(DEMO / "scenario_CT-90.json", alfred.cases_dir / "demo")
    shutil.copy(DEMO / "scenario_batrang_CT-90.json", alfred.cases_dir / "demo")
    return alfred


def proposer(serveur, **corps):
    return request(serveur, "POST", "/api/batrang/variantes", {"case": CT90, "provider": "scripted", **corps})


def chasser(serveur, proposition, choix, **corps):
    return request(serveur, "POST", "/api/batrang", {"proposition": proposition, "choix": choix, "pause": 0, **corps})


# --- Ce qu'Alfred dit ----------------------------------------------------------------------------


def test_phrases_de_batrang():
    from alfred import narration

    dit = narration.variant_done_speech
    assert dit("Rien trouvé", "L'application a réagi comme attendu.") == "Rien trouvé : l'application a réagi comme attendu."
    assert dit("Bug à confirmer", "Le total est faux.", "majeure") == "Bug à confirmer : le total est faux. Gravité majeure, selon l'IA."
    assert dit("Bug à confirmer", "URL sans « inventory » attendue") == "Bug à confirmer : URL sans « inventory » attendue."  # un sigle reste
    long = dit("Variante à revoir", "Le message attendu n'existe pas " * 20, "mineure")
    assert long.startswith("Variante à revoir : le message attendu n'existe pas") and len(long) <= narration.MAX_VERDICT and "…" in long
    assert narration.variant_start_speech(2, 3, "Mot de passe vide.") == "Variante 2 sur 3 : Mot de passe vide."
    assert narration.variant_note(2, 3, "V4 Mot de passe vide") == "Batrang, variante 2 sur 3 : V4 Mot de passe vide."
    assert narration.batrang_proposal_speech(4, "CT-11 Commande complète", 2) == (
        "J'ai 4 variantes pour CT-11. Rien ne part sans votre accord : cochez celles que je dois jouer. "
        "Le programme en a écarté 2 : les raisons sont dans la fenêtre.")
    assert narration.batrang_start_speech(1, "CT-11 Commande complète") == "Je joue la variante de CT-11."
    fin = narration.batrang_done_speech
    assert fin("Aucun bug trouvé, mais 1 variante sur 2 n'a pas donné de réponse nette.", "reserves", True) == (
        "Chasse arrêtée. Aucun bug trouvé, mais 1 variante sur 2 n'a pas donné de réponse nette. La page de la chasse est prête.")
    assert "à confirmer par un testeur" not in fin("Rien.", "OK", False) and "à confirmer par un testeur" in fin("1 bug.", "KO", False)


# --- Proposer : rien ne se joue --------------------------------------------------------------------


def test_batrang_propose_des_variantes_sans_rien_jouer(chasseur):
    status, data = proposer(chasseur)
    assert status == 200, data
    assert re.fullmatch(r"[0-9a-f]{16}", data["proposition"])
    assert (data["cas"], data["demo"]) == (TITRE, True)
    assert data["cout"] == {"actions": 20, "oracle": 5, "diagnostic": 1}  # par variante, au plus : la page annonce le total
    assert [(v["numero"], v["titre"], v["technique"]) for v in data["variantes"]] == [
        (1, "Commande sans code postal", "champ obligatoire vide"), (2, "Continuer sans accepter les conditions", "étape sautée"),
        (3, "Connexion sans mot de passe", "champ vide")]
    premiere = data["variantes"][0]
    assert premiere["idee"] == "La commande ne doit pas être enregistrée sans code postal."
    assert premiere["etapes"][1] == "Saisir « [mot de passe] » dans le champ Mot de passe"  # le repère, jamais le mot de passe
    assert premiere["resultats"] == ["Un message demande de saisir le code postal", "La commande n'est pas enregistrée"]
    assert data["ecartees"] == []
    assert data["say"] == "J'ai 3 variantes pour CT-90. Rien ne part sans votre accord : cochez celles que je dois jouer."
    assert "secret_sauce" not in json.dumps(data, ensure_ascii=False)
    # Rien n'est joué, rien n'est écrit
    assert not (chasseur.missions.reports_dir / "batrang").exists() and chasseur.missions.current is None


def test_batrang_nombre_de_variantes_demande(chasseur):
    status, data = proposer(chasseur, nombre=1)
    assert status == 200 and [v["titre"] for v in data["variantes"]] == ["Commande sans code postal"]
    assert data["say"] == "J'ai une variante pour CT-90. Rien ne part sans votre accord : cochez-la pour que je la joue."


@pytest.mark.parametrize("corps, code, message", [
    ({"nombre": 9}, 400, "Le nombre de variantes va de 1 à 8."),
    ({"nombre": "beaucoup"}, 400, "Le nombre de variantes va de 1 à 8."),
    ({"case": None}, 400, "Choisissez un cas de test ou écrivez-en un."),
    ({"case": "CT-01_autre.md"}, 400, "La démo sans IA de Batrang n'existe que pour les cas qui ont une chasse enregistrée, comme CT-90. "
                                      "Pour ce cas, choisissez Gemini ou Claude."),
    ({"provider": "inconnu"}, 400, "Moteur inconnu : inconnu"),
])
def test_batrang_demandes_de_variantes_refusees(chasseur, corps, code, message):
    status, data = proposer(chasseur, **corps)
    assert (status, data["error"]) == (code, message)
    assert not (chasseur.missions.reports_dir / "batrang").exists()


# --- Chasser : chaque variante cochée est une mission -------------------------------------------------


def test_batrang_joue_les_variantes_cochees_comme_des_missions(chasseur):
    proposition = proposer(chasseur)[1]["proposition"]
    status, data = chasser(chasseur, proposition, [1, 3])
    assert status == 201, data
    assert data["variantes"] == 2 and data["say"] == "Je joue 2 variantes de CT-90, l'une après l'autre."
    premiere, seconde = suite(chasseur, data["id"])

    debut = premiere[0]
    assert debut["type"] == "start" and debut["title"] == "CT-90 V1 Commande sans code postal"
    assert debut["serie"] == {"position": 1, "total": 2, "mode": "batrang",
                              "note": "Batrang, variante 1 sur 2 : V1 Commande sans code postal (champ obligatoire vide)."}
    assert debut["say"] == "Variante 1 sur 2 : Commande sans code postal."
    fin = premiere[-1]
    assert fin["status"] == "FAIL"
    assert fin["batrang"] == {"numero": 1, "etat": "bug", "mot": "Bug à confirmer", "constat": CONSTAT, "gravite": ""}
    assert fin["say"] == "Bug à confirmer : texte « Merci, votre commande est enregistrée » présent alors qu'il devrait être absent."
    assert fin["serie"]["suivante"] and "batrang" not in fin["serie"] and "bilan" not in fin["serie"]
    assert fin["model_calls"] is None  # la démo n'appelle aucun modèle

    # La variante gardée porte le numéro de la liste que le testeur a vue : V3, jouée en second
    assert seconde[0]["title"] == "CT-90 V3 Connexion sans mot de passe"
    assert seconde[0]["serie"]["note"] == "Batrang, variante 2 sur 2 : V3 Connexion sans mot de passe (champ vide)."
    assert seconde[0]["say"] == "Variante 2 sur 2 : Connexion sans mot de passe."
    fin = seconde[-1]
    assert fin["status"] == "PASS" and fin["batrang"]["etat"] == "rien" and fin["serie"]["suivante"] is None
    bilan = fin["serie"]["batrang"]
    assert (bilan["classe"], bilan["mot"], bilan["phrase"]) == ("KO", "1 bug à confirmer", "1 bug à confirmer sur 2 variantes jouées.")
    assert re.fullmatch(r"/batrang/\d{8}-\d{6}_ct_90/batrang\.html", bilan["page"])
    assert fin["say"] == ("Rien trouvé : l'application a réagi comme attendu. Chasse terminée. 1 bug à confirmer sur 2 variantes "
                          "jouées. Ce sont des pistes, à confirmer par un testeur. La page de la chasse est prête.")

    # La page de la chasse s'affiche dans la fenêtre d'Alfred, avec les rapports et les captures de chaque variante
    status, page = request(chasseur, "GET", bilan["page"])
    page = page.decode()
    assert status == 200 and "Batrang, chasse aux bugs : CT-90" in page and "démo sans IA" in page
    assert "frame-ancestors 'self'" in politique(chasseur, bilan["page"])
    liens = re.findall(r'href="([^"]+)"', page)
    assert {"V1_commande_sans_code_postal/rapport.html", "V1_commande_sans_code_postal/anomalie.html",
            "V3_connexion_sans_mot_de_passe/rapport.html"} <= set(liens)
    base = bilan["page"].rsplit("/", 1)[0]
    status, rapport = request(chasseur, "GET", f"{base}/V1_commande_sans_code_postal/rapport.html")
    assert status == 200 and "CT-90 V1 Commande sans code postal" in rapport.decode()
    capture = re.search(r'(?:src|href)="(captures/[^"]+\.png)"', rapport.decode()).group(1)
    status, image = request(chasseur, "GET", f"{base}/V1_commande_sans_code_postal/{capture}")
    assert status == 200 and image[:4] == b"\x89PNG"
    assert request(chasseur, "GET", f"{base}/V1_commande_sans_code_postal/anomalie.md")[0] == 200
    status, fiche = request(chasseur, "GET", f"{base}/V1_commande_sans_code_postal/anomalie.html")
    assert status == 200 and "<h1>Fiche d&#x27;anomalie : " in fiche.decode() and 'href="rapport.html"' in fiche.decode()
    assert request(chasseur, "GET", f"{base}/batrang.md")[0] == 200

    # À l'écart : ni dans les résultats du testeur, ni dans la mémoire, ni dans le fichier .env. Aucun mot de passe écrit.
    rapports = chasseur.missions.reports_dir
    assert read_results(rapports) == [] and not chasseur.env_path.exists()
    assert not any(chasseur.missions.memory_dir.glob("*")) if chasseur.missions.memory_dir.exists() else True
    textes = [f for f in (rapports / "batrang").rglob("*") if f.suffix in (".md", ".html", ".json", ".py", ".robot", ".feature")]
    assert len(textes) >= 8 and not [f.name for f in textes if "secret_sauce" in f.read_text(encoding="utf-8")]
    # Deux variantes jouées, pas trois : celle que le testeur a décochée n'a pas de dossier
    (dossier,) = (rapports / "batrang").iterdir()
    assert sorted(f.name for f in dossier.iterdir() if f.is_dir()) == ["V1_commande_sans_code_postal", "V3_connexion_sans_mot_de_passe"]


def test_batrang_fichiers_de_la_chasse_rien_d_autre_n_est_servi(chasseur):
    proposition = proposer(chasseur)[1]["proposition"]
    missions = suite(chasseur, chasser(chasseur, proposition, [3])[1]["id"])
    base = missions[-1][-1]["serie"]["batrang"]["page"].rsplit("/", 1)[0]
    assert request(chasseur, "GET", f"{base}/batrang.html")[0] == 200
    (chasseur.missions.reports_dir / "batrang" / base.rsplit("/", 1)[1] / "autre.html").write_text("<p>pas une page d'Alfred</p>", encoding="utf-8")
    for chemin in (f"{base}/batrang.json", f"{base}/V3_connexion_sans_mot_de_passe/resultat.json", f"{base}/autre.html",
                   f"{base}/../../../.env", f"{base}/%2e%2e/%2e%2e/%2e%2e/cas_de_test/CT-01_autre.md", f"{base}/V3_connexion_sans_mot_de_passe/",
                   "/batrang/20261225-000000_absent/batrang.html", "/batrang/batrang.html", f"{base}/V3_connexion_sans_mot_de_passe/../../x/batrang.html"):
        assert request(chasseur, "GET", chemin)[0] == 404, chemin


@pytest.mark.parametrize("choix, message", [
    ([], "Cochez au moins une variante."),
    ("1", "Cochez au moins une variante."),
    ([9], "Variante inconnue : 9."),
    ([0], "Variante inconnue : 0."),
    ([1, "deux"], "Variante inconnue : deux."),
    ([True], "Variante inconnue : True."),
])
def test_batrang_choix_refuses(chasseur, choix, message):
    proposition = proposer(chasseur)[1]["proposition"]
    status, data = chasser(chasseur, proposition, choix)
    assert (status, data["error"]) == (400, message)
    assert chasseur.missions.current is None and not (chasseur.missions.reports_dir / "batrang").exists()
    # Un choix refusé ne consomme pas la proposition : le testeur corrige et relance
    status, data = chasser(chasseur, proposition, [3])
    assert status == 201 and len(suite(chasseur, data["id"])) == 1


def test_batrang_une_proposition_sert_une_fois_et_la_derniere_seulement(chasseur):
    """Le programme ne joue que les variantes qu'il a relues et que le testeur vient de voir : pas une liste d'avant."""
    ancienne = proposer(chasseur)[1]["proposition"]
    nouvelle = proposer(chasseur)[1]["proposition"]
    assert ancienne != nouvelle
    perimee = "Ces variantes ne sont plus d'actualité : demandez-en de nouvelles."
    assert chasser(chasseur, ancienne, [1]) == (400, {"error": perimee})
    assert chasser(chasseur, "0123456789abcdef", [1]) == (400, {"error": perimee})
    assert chasser(chasseur, None, [1]) == (400, {"error": perimee})
    status, data = chasser(chasseur, nouvelle, [2, 2, 2])  # la même cochée trois fois : jouée une fois
    assert status == 201 and data["variantes"] == 1
    (seule,) = suite(chasseur, data["id"])
    assert seule[0]["title"] == "CT-90 V2 Continuer sans accepter les conditions" and seule[-1]["batrang"]["etat"] == "rien"
    assert seule[-1]["say"].endswith("Chasse terminée. L'application a réagi comme attendu à la variante jouée. "
                                     "Cela ne prouve pas l'absence de défaut ailleurs. La page de la chasse est prête.")
    assert chasser(chasseur, nouvelle, [1]) == (400, {"error": perimee})  # déjà jouée


def test_batrang_deux_chasses_les_missions_ne_se_melangent_pas(chasseur):
    """Deux chasses jouent chacune une « V3 » : chaque mission garde son identifiant, ses événements et ses fichiers."""
    ids, fins = [], []
    for _ in range(2):
        ids.append(chasser(chasseur, proposer(chasseur)[1]["proposition"], [3])[1]["id"])
        fins.append(suite(chasseur, ids[-1])[0][-1])
    assert ids[0] != ids[1] and all(re.fullmatch(r"\d{8}-\d{6}_ct_90(-2)?\.V3", i) for i in ids)
    assert fins[0]["folder"] != fins[1]["folder"] and fins[0]["serie"]["batrang"]["page"] != fins[1]["serie"]["batrang"]["page"]
    # La première mission est toujours là, avec son rapport à elle
    assert read_events(chasseur, ids[0])[-1]["folder"] == fins[0]["folder"]
    for fin in fins:
        assert request(chasseur, "GET", fin["files"]["rapport_html"])[0] == 200
        assert request(chasseur, "GET", fin["serie"]["batrang"]["page"])[0] == 200


def test_batrang_demo_incomplete_refusee(chasseur):
    """Une démo qui n'a pas un scénario par variante est refusée : sinon, une variante jouerait le scénario d'une autre."""
    reponse, scenarios = batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")
    fichier = chasseur.cases_dir / "demo" / "scenario_batrang_CT-90.json"
    fichier.write_text(json.dumps([json.loads(reponse), *scenarios[0], *scenarios[1]], ensure_ascii=False), encoding="utf-8")
    status, data = proposer(chasseur)
    assert (status, data["error"]) == (400, "démo sans IA illisible (un scénario par variante est attendu)")
    assert chasseur.variantes_proposees is None


def test_batrang_une_seule_chose_a_la_fois(chasseur):
    proposition = proposer(chasseur)[1]["proposition"]
    status, data = chasser(chasseur, proposition, [1, 2, 3], pause=1)
    assert status == 201
    occupe = "Une mission est déjà en cours : attendez sa fin ou arrêtez-la."
    assert proposer(chasseur) == (409, {"error": "Une mission est en cours : attendez sa fin pour demander des variantes."})
    assert chasser(chasseur, proposition, [1]) == (409, {"error": occupe})
    assert request(chasseur, "POST", "/api/missions", {"case": CT90, "provider": "scripted"}) == (409, {"error": occupe})
    request(chasseur, "POST", f"/api/missions/{data['id']}/stop", {})
    suite(chasseur, data["id"])


def test_batrang_arret_les_variantes_suivantes_ne_partent_pas(chasseur):
    """Le testeur arrête pendant la première variante : les suivantes ne sont pas lancées, la page garde ce qui a été fait."""
    proposition = proposer(chasseur)[1]["proposition"]
    status, data = chasser(chasseur, proposition, [1, 2, 3], pause=1)
    assert status == 201
    arrete = []

    def arreter(event):
        if event["type"] == "step" and not arrete:
            arrete.append(request(chasseur, "POST", f"/api/missions/{data['id']}/stop", {}))

    events = read_events(chasseur, data["id"], on_event=arreter)
    fin = events[-1]
    assert fin["type"] == "done" and fin["stopped"] is True and fin["serie"]["suivante"] is None
    assert fin["batrang"]["etat"] == "a_relancer"
    bilan = fin["serie"]["batrang"]
    assert (bilan["classe"], bilan["mot"]) == ("reserves", "Rien de sûr")
    assert "Chasse arrêtée." in fin["say"] and "Chasse terminée." not in fin["say"]
    page = request(chasseur, "GET", bilan["page"].replace(".html", ".md"))[1].decode()
    assert "| V2 Continuer sans accepter les conditions | Non lancée | Non lancée : la chasse s'est arrêtée avant. |" in page
    assert "| V1 Commande sans code postal | À relancer |" in page


def test_batrang_execution_impossible_la_chasse_s_arrete_et_la_page_le_dit(chasseur, monkeypatch):
    """Navigateur absent : inutile de lancer les variantes suivantes, elles échoueraient de la même façon."""
    def panne(*args, **kwargs):
        raise RuntimeError("Chromium n'est pas installé.")

    monkeypatch.setattr(alfred_missions, "run_case", panne)
    proposition = proposer(chasseur)[1]["proposition"]
    (seule,) = suite(chasseur, chasser(chasseur, proposition, [1, 2])[1]["id"])
    fin = seule[-1]
    assert fin["type"] == "fault" and fin["message"] == "RuntimeError : Chromium n'est pas installé."
    assert fin["serie"]["suivante"] is None and fin["serie"]["batrang"]["mot"] == "Rien de sûr"
    assert fin["say"].startswith("La mission n'a pas pu se dérouler. Le détail est affiché à l'écran. Chasse arrêtée.")
    page = request(chasseur, "GET", fin["serie"]["batrang"]["page"].replace(".html", ".md"))[1].decode()
    assert "| V1 Commande sans code postal | À relancer | Exécution impossible : RuntimeError : Chromium n'est pas installé. |" in page
    assert "| V2 Continuer sans accepter les conditions | Non lancée |" in page


def test_batrang_page_de_la_chasse_impossible_a_ecrire_la_panne_est_quand_meme_dite(chasseur, monkeypatch):
    """Disque plein, dossier verrouillé : si la page de la chasse ne peut pas être mise à jour, Alfred annonce quand même la panne."""
    def panne(*args, **kwargs):
        raise RuntimeError("Chromium n'est pas installé.")

    def disque_plein(chasse):
        raise OSError("No space left on device")

    monkeypatch.setattr(alfred_missions, "run_case", panne)
    monkeypatch.setattr(batrang, "ecrire", disque_plein)
    (seule,) = suite(chasseur, chasser(chasseur, proposer(chasseur)[1]["proposition"], [1, 2])[1]["id"])
    fin = seule[-1]
    assert fin["type"] == "fault" and fin["message"] == "RuntimeError : Chromium n'est pas installé."
    assert fin["serie"]["suivante"] is None and "Chasse arrêtée." in fin["say"]
    assert chasseur.missions.current.finished  # la mission est rendue : Alfred peut en lancer une autre
    # La variante s'est jouée, mais sa chasse ne peut pas être écrite : le verdict est dit, la chasse s'arrête là
    monkeypatch.undo()
    monkeypatch.setattr(batrang, "ecrire", disque_plein)
    (seule,) = suite(chasseur, chasser(chasseur, proposer(chasseur)[1]["proposition"], [2, 3])[1]["id"])
    fin = seule[-1]
    assert fin["type"] == "done" and fin["status"] == "PASS" and fin["batrang"]["etat"] == "rien"
    assert fin["serie"]["suivante"] is None and "Chasse arrêtée." in fin["say"]
    assert "page" not in fin["serie"]["batrang"] and "La page de la chasse est prête." not in fin["say"]  # pas de lien vers une page absente
    assert "La page de la chasse n'a pas pu être écrite." in fin["say"]


def test_batrang_une_variante_ne_range_rien_dans_le_fichier_env(chasseur, monkeypatch):
    """Le réglage passe bien jusqu'à l'exécution : une variante jouée par Alfred n'écrit pas dans le .env de l'ordinateur."""
    vus, reglages = [], []
    vrai = alfred_missions.run_case

    def espion(case, provider, out_dir, **options):
        vus.append((case.title, options["env_path"], options["memory"], options["solutions"]))
        reglages.append((options["oracle"], "vision" in options))
        return vrai(case, provider, out_dir, **options)

    monkeypatch.setattr(alfred_missions, "run_case", espion)
    suite(chasseur, chasser(chasseur, proposer(chasseur)[1]["proposition"], [3], oracle=False, vision=True)[1]["id"])  # « vision » : une ancienne page
    suite(chasseur, request(chasseur, "POST", "/api/missions", {"case": CT90, "provider": "scripted", "pause": 0})[1]["id"])
    assert vus[0] == ("CT-90 V3 Connexion sans mot de passe", None, None, [])
    assert reglages[0] == (False, False)  # Oracle interdit : le réglage du testeur vaut pour chaque variante, et rien d'autre ne regarde l'écran
    assert vus[1][0] == TITRE and vus[1][1] == chasseur.env_path  # un cas du testeur, lui, range son mot de passe comme avant


# --- Avec une vraie IA : ce qu'elle reçoit, ce que le programme garde ---------------------------------------

HORS_TERRAIN = {"titre": "Commande par un autre site", "technique": "adresse", "idee": "Passer par un autre site.",
                "etapes": ["Ouvrir https://ailleurs.example/commande"], "resultats": ["La page s'affiche"]}


class Espion(FauxGemini):
    """Un faux Gemini qui garde ce qu'on lui envoie : ce que la seconde IA a vu, on peut le relire."""

    recu: list = []

    def complete(self, system, user, images=(), max_tokens=None):
        Espion.recu.append((system, user, list(images)))
        return super().complete(system, user, images, max_tokens)


def test_batrang_avec_une_ia_ce_que_la_seconde_ia_recoit(chasseur, monkeypatch):
    # Le cas a déjà été joué : sa dernière exécution donne à la seconde IA les libellés réels de l'application
    suite(chasseur, request(chasseur, "POST", "/api/missions", {"case": CT90, "provider": "scripted", "pause": 0})[1]["id"])
    _, demo = batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")
    variantes = json.loads(batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")[0])["variantes"]
    Espion.recu = []
    reponses = iter([[{"raw": json.dumps({"variantes": [HORS_TERRAIN, *variantes]}, ensure_ascii=False)}],
                     demo[0] + [{"raw": json.dumps({"nature": "bug", "gravite": "majeure", "titre": "La commande passe sans code postal",
                                                   "explication": "Le champ n'est pas contrôlé.", "suggestion": "Rendre le champ obligatoire."})}],
                     demo[1]])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: Espion(next(reponses)))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    status, data = proposer(chasseur, provider="gemini", nombre=2)
    assert status == 200, data
    assert data["demo"] is False and [v["titre"] for v in data["variantes"]] == [
        "Commande sans code postal", "Continuer sans accepter les conditions"]  # deux demandées : pas une de plus
    assert data["ecartees"] == ["« Commande par un autre site » : elle sort du terrain du cas (https://ailleurs.example/commande)."]
    assert data["say"] == ("J'ai 2 variantes pour CT-90. Rien ne part sans votre accord : cochez celles que je dois jouer. "
                           "Le programme en a écarté une : la raison est dans la fenêtre.")
    (consigne, demande, images), = Espion.recu
    assert "Écris exactement 2 variantes" in consigne and images == []  # un texte, rien d'autre : ni capture, ni navigateur
    assert "secret_sauce" not in demande and "« [mot de passe] » dans le champ Mot de passe" in demande
    assert "Sa dernière exécution, étape par étape" in demande
    assert "Vérification : le bouton « Continuer » est grisé" in demande.replace("\xa0", " ")  # les libellés réels de l'application

    # Jouées avec le même moteur ; le diagnostic de l'IA donne la gravité, présentée comme un avis
    premiere, seconde = suite(chasseur, chasser(chasseur, data["proposition"], [1, 2])[1]["id"])
    assert premiere[-1]["batrang"] == {"numero": 1, "etat": "bug", "mot": "Bug à confirmer",
                                       "constat": "La commande passe sans code postal", "gravite": "majeure"}
    assert premiere[-1]["say"] == "Bug à confirmer : la commande passe sans code postal. Gravité majeure, selon l'IA."
    assert premiere[0]["say"] == "Variante 1 sur 2 : Commande sans code postal."
    page = request(chasseur, "GET", seconde[-1]["serie"]["batrang"]["page"])[1].decode()
    assert "gemini (faux modèle)" in page and "variantes écrites par une IA" in page and "démo sans IA" not in page
    # La seconde variante a réussi avec un vrai moteur : elle n'est pas mémorisée pour autant (une variante se joue une fois)
    assert seconde[-1]["status"] == "PASS" and seconde[-1]["memory"] is None
    assert not [f for f in chasseur.missions.memory_dir.rglob("*") if f.is_file()]
    assert "Variantes écartées par le programme" in page and "ailleurs.example" in page


def test_batrang_quota_du_jour_les_variantes_suivantes_ne_partent_pas(chasseur, monkeypatch):
    """Quota du jour épuisé pendant la première variante : la suivante s'arrêterait au même point, elle n'est pas lancée."""
    reponse, demo = batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")
    reponses = iter([[{"raw": reponse}], [{"error": "rate_limit", "daily": True}], demo[1]])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(next(reponses)))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    (seule,) = suite(chasseur, chasser(chasseur, proposer(chasseur, provider="gemini")[1]["proposition"], [1, 2])[1]["id"])
    fin = seule[-1]
    assert fin["status"] == "BLOQUE" and fin["batrang"]["etat"] == "a_relancer" and fin["serie"]["suivante"] is None
    assert "Chasse arrêtée." in fin["say"] and fin["serie"]["batrang"]["mot"] == "Rien de sûr"


def test_batrang_reponse_inutilisable_de_la_seconde_ia(chasseur, monkeypatch):
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini([{"raw": "pas du JSON"}]))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    status, data = proposer(chasseur, provider="gemini")
    assert status == 502 and data["error"].startswith("La réponse du modèle est inutilisable (réponse illisible")
    assert data["error"].endswith("Réessayez.")
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini([{"error": "rate_limit", "daily": True}]))
    status, data = proposer(chasseur, provider="gemini")
    assert status == 502 and data["error"].startswith("Le modèle n'a pas pu répondre : ")
    # Le verrou est rendu après une erreur : la demande suivante passe
    assert proposer(chasseur)[0] == 200


def test_batrang_un_cas_ecrit_dans_la_page_et_une_autre_adresse(chasseur, monkeypatch, demo_url):
    """Le testeur choisit le terrain : un cas qu'il vient d'écrire, ou le même cas sur une autre adresse (champ « Site à tester »)."""
    variantes = {"variantes": [{"titre": "Connexion sans identifiant", "technique": "champ vide", "idee": "Sans identifiant, pas de connexion.",
                                "etapes": ["Cliquer sur Connexion"], "resultats": ["L'URL ne contient pas « inventory »"]}]}
    jouer = [{"action": "click", "target": '[data-test="login-button"]'},
             {"action": "check_url", "args": {"contains": "inventory", "absent": True}},
             {"action": "finish", "args": {"status": "PASS", "summary": "Refusé"}}]
    reponses = iter([[{"raw": json.dumps(variantes)}], jouer, [{"raw": json.dumps(variantes)}], jouer])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(next(reponses)))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    ecrit = f"# Connexion libre\nURL : {demo_url}/index.html\n\n## Étapes\n1. Cliquer sur Connexion\n"
    status, data = request(chasseur, "POST", "/api/batrang/variantes", {"markdown": ecrit, "provider": "gemini"})
    assert status == 200 and data["cas"] == "Connexion libre"
    (seule,) = suite(chasseur, chasser(chasseur, data["proposition"], [1])[1]["id"])
    assert seule[0]["title"] == "Connexion libre V1 Connexion sans identifiant" and seule[0]["url"] == f"{demo_url}/index.html"
    assert seule[-1]["status"] == "PASS"
    autre = demo_url.replace("127.0.0.1", "localhost") + "/index.html"
    status, data = proposer(chasseur, provider="gemini", url=autre)
    assert status == 200
    (seule,) = suite(chasseur, chasser(chasseur, data["proposition"], [1])[1]["id"])
    assert seule[0]["url"] == autre and seule[-1]["status"] == "PASS"


# --- L'interface -----------------------------------------------------------------------------------


def test_interface_batrang(chasseur, pw_page):
    """Le bouton Batrang : les variantes s'affichent avec leur coût, le testeur coche, Alfred les joue une par une, puis la
    page de la chasse s'ouvre dans la fenêtre d'Alfred."""
    from playwright.sync_api import expect

    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(chasseur.url)
    pw_page.locator(".carte-cas", has_text="CT-90").click()
    pw_page.fill("#option-pause", "0")
    expect(pw_page.locator("#ligne-batrang")).to_be_visible()
    expect(pw_page.locator("#batrang-nombre")).to_have_value("5")
    assert pw_page.locator("#batrang-nombre option").all_text_contents() == ["3", "5", "8"]
    pw_page.click("#bouton-batrang")
    fenetre = pw_page.locator("#fenetre-batrang")
    expect(fenetre).to_be_visible()
    expect(pw_page.locator("#batrang-titre")).to_have_text("Batrang : variantes de CT-90")
    expect(pw_page.locator("#voix")).to_have_text("J'ai 3 variantes pour CT-90. Rien ne part sans votre accord : cochez celles que je dois jouer.")
    expect(pw_page.locator("#batrang-origine")).to_have_text(
        "Démo sans IA : ces variantes ont été écrites d'avance, pour montrer ce que fait Batrang. Avec Gemini ou Claude, "
        "une seconde IA les écrit à partir de votre cas : elle ne pilote pas le navigateur et ne voit aucun mot de passe.")
    cartes = fenetre.locator(".proposition")
    expect(cartes).to_have_count(3)
    premiere = cartes.nth(0)
    expect(premiere.locator(".proposition-titre")).to_have_text("V1 Commande sans code postal")
    expect(premiere.locator(".priorite")).to_have_text("champ obligatoire vide")
    expect(premiere.locator(".proposition-phrase")).to_have_text("La commande ne doit pas être enregistrée sans code postal.")
    expect(premiere.locator("summary")).to_have_text("8 étapes, 2 résultats attendus")
    premiere.locator("summary").click()
    expect(premiere.locator("pre")).to_contain_text("2. Saisir « [mot de passe] » dans le champ Mot de passe")  # le repère, jamais le mot de passe
    expect(premiere.locator("pre")).to_contain_text("Résultats attendus\n- Un message demande de saisir le code postal")
    assert "secret_sauce" not in fenetre.inner_text()
    expect(pw_page.locator("#batrang-ecartees")).to_be_hidden()
    cout = pw_page.locator("#batrang-cout")
    expect(cout).to_have_text("3 variantes cochées. Démo sans IA : aucun appel au modèle.")
    # Le testeur choisit : il décoche la deuxième, et le coût suit
    cartes.nth(1).locator("input").uncheck()
    expect(cout).to_have_text("2 variantes cochées. Démo sans IA : aucun appel au modèle.")
    for rang in (0, 2):
        cartes.nth(rang).locator("input").uncheck()
    expect(cout).to_have_text("Cochez au moins une variante.")
    expect(pw_page.locator("#batrang-lancer")).to_be_disabled()
    for rang in (0, 2):
        cartes.nth(rang).locator("input").check()
    expect(pw_page.locator("#batrang-lancer")).to_be_enabled()
    assert not (chasseur.missions.reports_dir / "batrang").exists()  # rien n'est parti tant qu'il n'a pas dit oui

    with pw_page.expect_request(lambda r: r.url.endswith("/api/batrang") and r.method == "POST") as envoi:
        pw_page.click("#batrang-lancer")
    corps = envoi.value.post_data_json
    # La page n'envoie que des numéros et les réglages de la mission : jamais le texte d'une variante
    assert corps["choix"] == [1, 3] and re.fullmatch(r"[0-9a-f]{16}", corps["proposition"])
    assert sorted(corps) == ["appareil", "choix", "headed", "memoire", "navigateur", "oracle", "pause", "proposition", "provider"]
    assert (corps["pause"], corps["oracle"], corps["headed"]) == (0, True, False)
    expect(fenetre).to_be_hidden()
    resultat = pw_page.locator(".verdict-batrang")
    expect(resultat).to_be_visible(timeout=60_000)
    expect(resultat).to_have_attribute("data-classe", "KO")
    expect(resultat.locator(".verdict-batrang-mot")).to_have_text("Batrang : résultat de la chasse")
    expect(resultat.locator(".verdict-batrang-phrase")).to_have_text("1 bug à confirmer sur 2 variantes jouées.")
    expect(resultat.locator(".verdict-batrang-pistes")).to_have_text("Ce sont des pistes, à confirmer par un testeur.")
    expect(resultat.locator(".verdict-dossier")).to_have_text(re.compile(r"rapports/batrang/\d{8}-\d{6}_ct_90$"))
    # Le cadran dit le résultat de la chasse, pas « Réussi » parce que la dernière variante n'a rien trouvé
    expect(pw_page.locator("#cadran-mot")).to_have_text("CHASSE")
    expect(pw_page.locator("#cadran-compteur")).to_have_text("1 bug à confirmer")
    assert pw_page.locator("body").get_attribute("data-etat") == "fail"
    assert pw_page.locator("#cadran").get_attribute("aria-label") == "Alfred : chasse terminée, 1 bug à confirmer"
    # Chaque mot garde sa couleur : « Réussi » (la dernière variante) reste vert sous une chasse rouge
    couleurs = pw_page.evaluate("""() => [getComputedStyle(document.querySelector(".verdict-mot")).color,
      getComputedStyle(document.getElementById("cadran-mot")).fill, getComputedStyle(document.querySelector(".verdict-batrang")).borderLeftColor]""")
    assert pw_page.locator(".verdict-mot").inner_text() == "Réussi"
    assert couleurs == ["rgb(63, 224, 160)", "rgb(255, 102, 128)", "rgb(255, 102, 128)"]
    # Le journal affiche la dernière variante jouée, avec ce qu'elle vaut pour la chasse
    expect(pw_page.locator(".note-journal").first).to_have_text("Batrang, variante 2 sur 2 : V3 Connexion sans mot de passe (champ vide).")
    expect(pw_page.locator(".verdict-variante")).to_have_text("Pour la chasse : rien trouvé.")
    expect(pw_page.locator("#voix")).to_contain_text("Chasse terminée. 1 bug à confirmer sur 2 variantes jouées.")

    # La page de la chasse, dans la fenêtre d'Alfred
    resultat.locator('.bouton-fichier:has-text("Lire la chasse")').click()
    expect(pw_page.locator("#fenetre-fichier")).to_be_visible()
    expect(pw_page.locator("#fichier-titre")).to_have_text("Batrang : la chasse aux bugs")
    for cache in ("#fichier-contenu", "#fichier-copier", "#fichier-telecharger", "#fichier-usage"):  # une page, sans texte à copier
        expect(pw_page.locator(cache)).to_be_hidden()
    chasse = pw_page.frame_locator("#fichier-page")
    expect(chasse.locator("h1")).to_have_text("Batrang, chasse aux bugs : CT-90 Démo locale : tri, panier et commande")
    expect(chasse.locator(".verdict")).to_have_text("1 bug à confirmer")
    expect(chasse.locator("table").first).to_contain_text("V1 Commande sans code postal")
    # Un lien de la page (le rapport de la variante) s'ouvre dans un onglet : la fenêtre garde la chasse
    with pw_page.expect_popup() as ouverture:
        chasse.locator('a:has-text("rapport")').first.click()
    assert ouverture.value.url.endswith("/V1_commande_sans_code_postal/rapport.html")
    expect(ouverture.value.locator("h1")).to_contain_text("CT-90 V1 Commande sans code postal")
    ouverture.value.close()
    expect(chasse.locator("h1")).to_contain_text("Batrang, chasse aux bugs")
    pw_page.click("#fichier-fermer")
    assert errors == []


def test_interface_batrang_avec_une_ia_le_cout_est_annonce(chasseur, pw_page, monkeypatch):
    """Avec Gemini ou Claude : la fenêtre dit qui a écrit les variantes, ce que le programme a écarté, et le plafond d'appels."""
    from playwright.sync_api import expect

    variantes = json.loads(batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")[0])["variantes"]
    monkeypatch.setattr(alfred_server, "make_provider",
                        lambda name: FauxGemini([{"raw": json.dumps({"variantes": [HORS_TERRAIN, *variantes]}, ensure_ascii=False)}]))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    pw_page.goto(chasseur.url)
    pw_page.locator(".carte-cas", has_text="CT-90").click()
    pw_page.locator('input[name="moteur"][value="gemini"]').check(force=True)
    pw_page.select_option("#batrang-nombre", "3")
    with pw_page.expect_request(lambda r: r.url.endswith("/api/batrang/variantes")) as demande:
        pw_page.click("#bouton-batrang")
    assert demande.value.post_data_json == {"provider": "gemini", "nombre": 3, "case": CT90}  # le nombre choisi, le cas affiché, rien d'autre
    expect(pw_page.locator("#fenetre-batrang")).to_be_visible()
    expect(pw_page.locator("#batrang-origine")).to_have_text(
        "Écrites par une seconde IA, en un appel au modèle. Elle ne pilote pas le navigateur et ne voit aucun mot de passe. "
        "Chaque variante se joue sur le site du cas, nulle part ailleurs.")
    expect(pw_page.locator("#batrang-ecartees")).to_be_visible()
    expect(pw_page.locator("#batrang-ecartees li")).to_have_text(
        ["« Commande par un autre site » : elle sort du terrain du cas (https://ailleurs.example/commande)."])
    cout = pw_page.locator("#batrang-cout")
    expect(cout).to_have_text("3 variantes cochées : 78 appels au modèle au plus (par variante : 20 actions, 5 regards d'Oracle, 1 diagnostic).")
    pw_page.locator("#fenetre-batrang .proposition").nth(2).locator("input").uncheck()
    pw_page.locator("#fenetre-batrang .proposition").nth(1).locator("input").uncheck()
    expect(cout).to_have_text("1 variante cochée : 26 appels au modèle au plus (20 actions, 5 regards d'Oracle, 1 diagnostic).")
    # Oracle interdit pour cette application : le plafond baisse, et le réglage partira avec la chasse
    pw_page.click("#batrang-fermer")
    pw_page.locator("#option-oracle").uncheck()
    pw_page.click("#bouton-batrang")
    expect(cout).to_have_text("3 variantes cochées : 63 appels au modèle au plus (par variante : 20 actions, 1 diagnostic).")


def test_interface_batrang_a_la_voix_et_refus_affiche(chasseur, pw_page):
    """« Lance Batrang », « chasse aux bugs » : la commande est comprise sans IA. Un refus du serveur s'affiche dans la fenêtre."""
    from playwright.sync_api import expect

    pw_page.goto(chasseur.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(4)
    for phrase in ("lance Batrang", "Alfred, chasse aux bugs", "batarang", "cherche des bugs", "chasse les défauts de ce cas"):
        assert pw_page.evaluate("(t) => Alfred.comprendre(t)", phrase) == {"type": "batrang"}, phrase
    assert pw_page.evaluate("(t) => Alfred.comprendre(t)", "ouvre la fiche du bug") == {"type": "ouvrir", "fichier": "anomalie"}
    assert pw_page.evaluate("(t) => Alfred.comprendre(t)", "c'est quoi Batrang ?") == {"type": "inconnu"}  # une question : elle part au modèle
    # Demandé dans la conversation (« tu peux chercher des bugs sur CT-90 ? ») : le cas est affiché, puis les variantes demandées
    pw_page.evaluate("() => Alfred.executerAction({ type: 'batrang', cas: 'demo/CT-90_demo_tri_et_commande.md', code: 'CT-90' })")
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("CT-90")
    expect(pw_page.locator("#fenetre-batrang .proposition")).to_have_count(3)
    pw_page.click("#batrang-fermer")
    pw_page.locator(".carte-cas", has_text="CT-00").click()
    # CT-00 n'a pas de chasse enregistrée pour la démo sans IA : Alfred le dit, sans ouvrir de fenêtre vide
    pw_page.evaluate("() => Alfred.executer({ type: 'batrang' })")
    expect(pw_page.locator("#voix")).to_contain_text("La démo sans IA de Batrang n'existe que pour les cas qui ont une chasse enregistrée")
    expect(pw_page.locator("#fenetre-batrang")).to_be_hidden()
    # Des variantes périmées : le refus s'affiche dans la fenêtre, qui reste ouverte
    pw_page.locator(".carte-cas", has_text="CT-90").click()
    pw_page.fill("#option-pause", "0")
    pw_page.evaluate("() => Alfred.executer({ type: 'batrang' })")
    expect(pw_page.locator("#fenetre-batrang .proposition")).to_have_count(3)
    chasseur.variantes_proposees = None
    pw_page.click("#batrang-lancer")
    expect(pw_page.locator("#batrang-message")).to_have_text("Ces variantes ne sont plus d'actualité : demandez-en de nouvelles.")
    expect(pw_page.locator("#fenetre-batrang")).to_be_visible()
