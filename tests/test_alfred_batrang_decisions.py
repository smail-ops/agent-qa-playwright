"""Dans Alfred, après une chasse de Batrang : la fenêtre « Bugs à confirmer » et ses trois boutons.

Demandé le 25/12/2026 (« comment confirmer un bug après une chasse ? », puis « OUI » aux trois boutons). Sous chaque bug :
« Rejouer » (la variante seule, fenêtre visible), « Confirmer » (le bug devient un cas de test, son exécution rejoint les
résultats du testeur) et « Fausse piste ». Les règles tenues ici : la page n'envoie que le nom d'une chasse et un numéro,
jamais le texte d'une variante ; ce texte est relu sur le disque et repasse le contrôle du terrain avant d'être rejoué ;
le cas d'origine est relu dans les cas du testeur (la chasse ne garde aucun mot de passe) ; un rejeu ne coûte rien de plus
que ce que la fenêtre annonce ; une décision ne lance rien.
"""

import json
import re
from datetime import datetime

import pytest
from test_alfred import FauxGemini, alfred, read_events, request  # noqa: F401  (alfred : le serveur des tests)
from test_alfred_batrang import CONSTAT, CT90, DEMO, TITRE, chasser, chasseur, proposer  # noqa: F401
from test_batrang_decisions import MAJUSCULES, SOURCE, chasse_ecrite, section
from test_solutions import suite

from agent import batrang, synthese
from agent.bilan import lire_executions
from agent.resultat import read_results
from alfred import server as alfred_server

ORIGINE = "20261224-223000_ct_01"  # le dossier de la chasse écrite par chasse_ecrite


@pytest.fixture
def decideur(alfred, tmp_path):  # noqa: F811
    """Alfred, avec le cas CT-01 du testeur et une chasse déjà jouée sur ce cas : V1 rien trouvé, V2 bug, V3 bug."""
    (alfred.cases_dir / "CT-01_autre.md").unlink()
    (alfred.cases_dir / "CT-01_connexion.md").write_text(SOURCE, encoding="utf-8")
    (alfred.cases_dir / "CT-07_panier.md").write_text("# CT-07 Panier\nURL : https://boutique.exemple.fr/panier.html\n", encoding="utf-8")
    alfred.chasse = chasse_ecrite(tmp_path, "rien", "bug", "bug")
    return alfred


def bugs(serveur):
    status, data = request(serveur, "GET", "/api/batrang/bugs")
    assert status == 200, data
    return data


def decider(serveur, numero, decision, chasse=ORIGINE):
    return request(serveur, "POST", "/api/batrang/decision", {"chasse": chasse, "numero": numero, "decision": decision})


def rejouer(serveur, chasse, numero, **corps):
    return request(serveur, "POST", "/api/batrang/rejouer", {"chasse": chasse, "numero": numero, "pause": 0, "headed": False, **corps})


def page_de(serveur, chasse=ORIGINE):
    return (serveur.missions.reports_dir / "batrang" / chasse / "batrang.md").read_text(encoding="utf-8")


# --- La liste : ce que le testeur a devant lui ---------------------------------------------------------------


def test_les_bugs_a_confirmer_chasse_par_chasse(decideur):
    data = bugs(decideur)
    assert data["a_decider"] == 2
    assert data["cout"] == {"actions": 20, "oracle": 5, "diagnostic": 1}  # d'un rejeu, au plus : la fenêtre l'annonce avant
    (chasse,) = data["chasses"]
    assert {cle: chasse[cle] for cle in chasse if cle != "bugs"} == {
        "chasse": ORIGINE, "cas": "CT-01 Connexion avec un utilisateur valide", "quand": "24/12/2026 à 22:30", "demo": False,
        "modele": "claude (claude-haiku-5-5)", "source": True, "page": f"/batrang/{ORIGINE}/batrang.html",
        "url": "https://boutique.exemple.fr/index.html", "autre_site": False}
    assert [bug["numero"] for bug in chasse["bugs"]] == [2, 3]  # la variante qui n'a rien trouvé n'y est pas
    assert chasse["bugs"][0] == {
        "numero": 2, "titre": "Identifiant en majuscules", "technique": "casse",
        "idee": "L'identifiant ne devrait pas dépendre de la casse.", "constat": "L'identifiant en majuscules est refusé",
        "gravite": "majeure", "etapes": MAJUSCULES.etapes, "resultats": MAJUSCULES.resultats,
        "decision": "", "cas_cree": "", "rejeu": "Pas encore rejouée", "rejeux": 0,
        "rapport": f"/batrang/{ORIGINE}/V2_identifiant_en_majuscules/rapport.html",
        "anomalie": f"/batrang/{ORIGINE}/V2_identifiant_en_majuscules/anomalie.html"}
    assert "secret_sauce" not in json.dumps(data, ensure_ascii=False)  # le repère « [mot de passe] », jamais le mot de passe


def test_sans_chasse_la_liste_est_vide(alfred):  # noqa: F811
    assert bugs(alfred) == {"chasses": [], "a_decider": 0, "cout": {"actions": 20, "oracle": 5, "diagnostic": 1}}


def test_une_chasse_dont_le_cas_a_disparu_le_dit(decideur):
    (decideur.cases_dir / "CT-01_connexion.md").unlink()
    assert bugs(decideur)["chasses"][0]["source"] is False  # la fenêtre l'explique : ni rejeu, ni cas créé sans le cas d'origine


def test_un_bug_dont_l_execution_n_a_pas_de_dossier_n_a_pas_de_lien(decideur, tmp_path):
    autre = batrang.Chasse("CT-07 Panier", "https://boutique.exemple.fr/panier.html", datetime(2026, 12, 25, 10, 0),
                           tmp_path / "rapports" / "batrang" / "20261225-100000_ct_07", "claude (claude-haiku-5-5)",
                           [batrang.Passage(1, MAJUSCULES, "bug", "FAIL", "Le total oublie la livraison", "majeure")])
    batrang.ecrire(autre)
    bug = bugs(decideur)["chasses"][0]["bugs"][0]
    assert (bug["rapport"], bug["anomalie"]) == (None, None)  # pas de lien vers un fichier qui n'existe pas


def test_une_decision_qui_ne_peut_pas_s_ecrire_le_dit(decideur, monkeypatch):
    """Dossier verrouillé, disque plein : Alfred répond qu'il n'a rien pu écrire, au lieu de laisser la page sans réponse."""
    def disque_plein(*args, **kwargs):
        raise OSError("disque plein")

    monkeypatch.setattr(batrang, "ecrire", disque_plein)
    for decision in ("fausse_piste", "confirme"):
        status, data = decider(decideur, 2, decision)
        assert (status, data["error"]) == (500, "Je n'ai pas pu écrire cette décision : le dossier des rapports ou celui des cas "
                                                "de test refuse l'écriture. Rien n'a changé.")
    assert sorted(f.name for f in decideur.cases_dir.glob("*.md")) == ["CT-01_connexion.md", "CT-07_panier.md"]
    assert read_results(decideur.missions.reports_dir) == []


def test_le_statut_d_alfred_compte_les_bugs_a_confirmer(decideur):
    assert request(decideur, "GET", "/api/status")[1]["batrang"] == {"a_decider": 2}
    decider(decideur, 2, "fausse_piste")
    assert request(decideur, "GET", "/api/status")[1]["batrang"] == {"a_decider": 1}


# --- Fausse piste, et retour en arrière ------------------------------------------------------------------


def test_fausse_piste_puis_annulation(decideur):
    status, data = decider(decideur, 2, "fausse_piste")
    assert status == 200, data
    assert data["say"] == "C'est noté : fausse piste. Cette variante sort des bugs à confirmer."
    assert data["a_decider"] == 1
    assert [(bug["numero"], bug["decision"]) for bug in data["chasse"]["bugs"]] == [(2, "fausse_piste"), (3, "")]
    assert "## Fausses pistes écartées par le testeur" in page_de(decideur)
    # Rien n'est joué, rien n'est créé : ni mission, ni cas de test, ni résultat
    assert decideur.missions.current is None and read_results(decideur.missions.reports_dir) == []
    assert sorted(f.name for f in decideur.cases_dir.glob("*.md")) == ["CT-01_connexion.md", "CT-07_panier.md"]

    status, data = decider(decideur, 2, "")
    assert status == 200 and data["say"] == "Décision annulée : ce bug est de nouveau à confirmer."
    assert data["a_decider"] == 2 and data["chasse"]["bugs"][0]["decision"] == ""
    assert "## Fausses pistes" not in page_de(decideur)


def test_la_derniere_decision_rend_quand_meme_la_chasse(decideur):
    """Après la dernière décision, la chasse sort de la liste, mais la fenêtre ouverte garde ses lignes (annuler reste possible)."""
    decider(decideur, 2, "fausse_piste")
    status, data = decider(decideur, 3, "fausse_piste")
    assert status == 200 and data["a_decider"] == 0
    assert [bug["decision"] for bug in data["chasse"]["bugs"]] == ["fausse_piste", "fausse_piste"]
    assert bugs(decideur)["chasses"] == []


# --- Confirmer : le bug devient un cas de test du testeur ----------------------------------------------------


def test_confirmer_cree_le_cas_et_range_son_execution(decideur):
    status, data = decider(decideur, 2, "confirme")
    assert status == 200, data
    assert data["cas"] == {"fichier": "CT-08_identifiant_en_majuscules.md", "titre": "CT-08 Identifiant en majuscules",
                           "id": "CT-08_identifiant_en_majuscules.md"}
    assert data["say"] == ("Bug confirmé. J'en ai fait le cas de test CT-08 : il échouera tant que le défaut est là. "
                           "Son exécution est rangée avec vos résultats.")
    assert data["a_decider"] == 1
    assert data["chasse"]["bugs"][0]["decision"] == "confirme" and data["chasse"]["bugs"][0]["cas_cree"] == data["cas"]["fichier"]
    # Le cas est dans la liste d'Alfred, prêt à être rejoué comme les autres
    cas = next(c for c in request(decideur, "GET", "/api/cases")[1]["cases"] if c["code"] == "CT-08")
    assert cas["title"] == "CT-08 Identifiant en majuscules" and cas["id"] == data["cas"]["id"]
    texte = (decideur.cases_dir / "CT-08_identifiant_en_majuscules.md").read_text(encoding="utf-8")
    assert "URL : https://boutique.exemple.fr/index.html" in texte and "Exigence : US-01 Compte" in texte
    assert "Saisir « secret_sauce » dans le second champ" in texte  # le vrai mot de passe, relu dans le cas du testeur
    # Son exécution compte dans le point de recette : un échec, avec sa fiche d'anomalie
    rapports = decideur.missions.reports_dir
    (execution,) = lire_executions(rapports)
    assert (execution.code, execution.statut, execution.titre) == ("CT-08", "FAIL", "CT-08 Identifiant en majuscules")
    assert data["resultat"] == execution.dossier
    bilan = synthese.synthetiser([execution])
    assert [(ligne.titre, ligne.etat) for ligne in bilan.lignes] == [("CT-08 Identifiant en majuscules", synthese.BLOQUANT)]
    assert not decideur.env_path.exists() and decideur.missions.current is None  # ni .env, ni mission : une décision ne lance rien


def test_confirmer_sur_un_autre_site_que_celui_du_cas(decideur, tmp_path):
    """La chasse a été jouée sur une autre adresse (champ « Site à tester ») : le cas créé garde l'adresse où le défaut a été vu."""
    donnees = json.loads((decideur.chasse.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["url"] = "https://recette.exemple.fr/index.html"
    (decideur.chasse.dossier / "batrang.json").write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    # La fenêtre le dit avant tout clic : un rejeu irait à cette adresse, pas à celle du cas
    chasse = bugs(decideur)["chasses"][0]
    assert (chasse["url"], chasse["autre_site"]) == ("https://recette.exemple.fr/index.html", True)
    status, data = decider(decideur, 2, "confirme")
    assert status == 200, data
    assert "URL : https://recette.exemple.fr/index.html" in (decideur.cases_dir / data["cas"]["fichier"]).read_text(encoding="utf-8")


def test_confirmer_sans_le_cas_d_origine_est_refuse(decideur):
    (decideur.cases_dir / "CT-01_connexion.md").unlink()
    status, data = decider(decideur, 2, "confirme")
    assert (status, data["error"]) == (400, "Le cas d'origine, « CT-01 Connexion avec un utilisateur valide », n'est plus dans vos cas "
                                            "de test : sans lui, je ne peux ni rejouer cette variante ni en faire un cas.")
    assert sorted(f.name for f in decideur.cases_dir.glob("*.md")) == ["CT-07_panier.md"] and bugs(decideur)["a_decider"] == 2
    # Écarter une piste ne demande pas le cas d'origine
    assert decider(decideur, 2, "fausse_piste")[0] == 200


@pytest.mark.parametrize("corps, message", [
    ({"numero": 1}, "La variante 1 n'est pas un bug à confirmer."),
    ({"numero": 9}, "La variante 9 n'est pas un bug à confirmer."),
    ({"numero": "2"}, "La variante 2 n'est pas un bug à confirmer."),
    ({"numero": True}, "La variante True n'est pas un bug à confirmer."),
    ({"decision": "peut-être"}, "Décision inconnue."),
    ({"decision": None}, "Décision inconnue."),
    ({"decision": ["confirme"]}, "Décision inconnue."),
    ({"chasse": "20261224-000000_absente"}, "Cette chasse est introuvable."),
    ({"chasse": "../../cas_de_test"}, "Cette chasse est introuvable."),
    ({"chasse": f"{ORIGINE}/V2_identifiant_en_majuscules"}, "Cette chasse est introuvable."),
    ({"chasse": f"../batrang/{ORIGINE}"}, "Cette chasse est introuvable."),
    ({"chasse": None}, "Cette chasse est introuvable."),
    ({"chasse": 7}, "Cette chasse est introuvable."),
])
def test_decisions_refusees(decideur, corps, message):
    avant = page_de(decideur)
    status, data = request(decideur, "POST", "/api/batrang/decision", {"chasse": ORIGINE, "numero": 2, "decision": "confirme", **corps})
    assert (status, data["error"]) == (400, message)
    assert page_de(decideur) == avant and sorted(f.name for f in decideur.cases_dir.glob("*.md")) == ["CT-01_connexion.md", "CT-07_panier.md"]


def test_un_bug_deja_confirme_le_dit(decideur):
    decider(decideur, 2, "confirme")
    for decision in ("confirme", "fausse_piste", ""):
        status, data = decider(decideur, 2, decision)
        assert (status, data["error"]) == (400, "Ce bug est déjà confirmé : son cas de test est CT-08_identifiant_en_majuscules.md.")
    assert len(list(decideur.cases_dir.glob("CT-0*.md"))) == 3


def test_une_decision_ne_sort_pas_du_dossier_des_chasses(decideur, tmp_path):
    """Un dossier de chasse qui est un lien vers ailleurs n'est pas une chasse d'Alfred."""
    ailleurs = tmp_path / "ailleurs" / "20261224-230000_ct_01"
    ailleurs.parent.mkdir()
    decideur.chasse.dossier.rename(ailleurs)
    lien = decideur.missions.reports_dir / "batrang" / "20261224-230000_ct_01"
    try:
        lien.symlink_to(ailleurs, target_is_directory=True)
    except OSError:
        pytest.skip("liens symboliques indisponibles ici")
    assert decider(decideur, 2, "fausse_piste", chasse="20261224-230000_ct_01") == (400, {"error": "Cette chasse est introuvable."})
    assert bugs(decideur)["chasses"] == []


# --- Rejouer : la variante seule, puis le résultat noté dans la chasse d'origine ---------------------------------


def chasse_de_la_demo(serveur, choix=(1,)) -> str:
    """Joue la démo sans IA de Batrang sur CT-90 (V1 : un bug) et renvoie le dossier de la chasse."""
    proposition = proposer(serveur)[1]["proposition"]
    missions = suite(serveur, chasser(serveur, proposition, list(choix))[1]["id"])
    return missions[-1][-1]["serie"]["batrang"]["page"].split("/")[2]


def test_rejouer_la_variante_seule_et_noter_le_resultat(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur, (1, 3))
    assert bugs(chasseur)["chasses"][0]["bugs"][0]["rejeu"] == "Pas encore rejouée"

    status, data = rejouer(chasseur, origine, 1)
    assert status == 201, data
    assert data["variantes"] == 1 and data["say"] == "Je rejoue la variante V1 de CT-90."
    (rejeu,) = suite(chasseur, data["id"])
    debut, fin = rejeu[0], rejeu[-1]
    assert debut["title"] == "CT-90 V1 Commande sans code postal" and debut["provider"] == "scripted"
    assert debut["serie"] == {"position": 1, "total": 1, "mode": "batrang",
                              "note": "Batrang, rejeu de la variante V1 Commande sans code postal (champ obligatoire vide)."}
    assert debut["say"] == "Je rejoue la variante : Commande sans code postal."
    assert fin["status"] == "FAIL" and fin["model_calls"] is None
    assert fin["batrang"] == {"numero": 1, "etat": "bug", "mot": "Défaut reproduit", "constat": CONSTAT, "gravite": ""}
    bilan = fin["serie"]["batrang"]
    assert (bilan["classe"], bilan["mot"], bilan["phrase"]) == ("KO", "Défaut reproduit", "Le défaut s'est reproduit au rejeu.")
    assert bilan["rejeu"] == {"chasse": origine, "numero": 1, "etat": "bug", "note": True}
    assert fin["say"] == ("Défaut reproduit : texte « Merci, votre commande est enregistrée » présent alors qu'il devrait être absent. "
                          "Rejeu terminé. À vous de décider : confirmer, ou fausse piste.")

    # Le rejeu est une petite chasse à part, avec sa page ; il n'est pas un bug de plus à confirmer
    nom = bilan["page"].split("/")[2]
    assert nom != origine and re.fullmatch(r"\d{8}-\d{6}_ct_90(-\d+)?", nom)
    status, page = request(chasseur, "GET", bilan["page"])
    assert status == 200 and "Batrang, rejeu d&#x27;une variante : CT-90" in page.decode()
    assert f'href="../{origine}/batrang.html"' in page.decode()
    data = bugs(chasseur)
    assert data["a_decider"] == 1 and [chasse["chasse"] for chasse in data["chasses"]] == [origine]
    # Noté dans la chasse d'origine : la fenêtre et la page le disent, avec le lien vers le rejeu
    bug = data["chasses"][0]["bugs"][0]
    assert re.fullmatch(r"Rejouée le \d\d/\d\d/\d{4} à \d\d:\d\d : le défaut s'est reproduit", bug["rejeu"]) and bug["rejeux"] == 1
    assert bug["decision"] == ""  # le rejeu informe, le testeur décide
    assert f"](../{nom}/batrang.html) |" in section(page_de(chasseur, origine), "Bugs à confirmer")
    # À l'écart, comme la chasse : ni résultat du testeur, ni mémoire, ni .env, aucun mot de passe écrit
    rapports = chasseur.missions.reports_dir
    assert read_results(rapports) == [] and not chasseur.env_path.exists()
    textes = [f for f in (rapports / "batrang" / nom).rglob("*") if f.suffix in (".md", ".html", ".json", ".py", ".robot", ".feature")]
    assert len(textes) >= 5 and not [f.name for f in textes if "secret_sauce" in f.read_text(encoding="utf-8")]


def test_rejouer_avec_un_modele_la_variante_est_relue_sur_le_disque(chasseur, monkeypatch):  # noqa: F811
    """Une chasse jouée avec un modèle : le rejeu part avec le moteur choisi dans la page, et le texte joué est celui du disque."""
    origine = chasse_de_la_demo(chasseur)
    fichier = chasseur.missions.reports_dir / "batrang" / origine / "batrang.json"
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    donnees.update(demo=False, modele="gemini (faux modèle)")
    fichier.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    scenario = batrang.lire_demo(DEMO / "scenario_batrang_CT-90.json")[1][0]
    appels = []
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: appels.append(name) or FauxGemini(scenario))

    assert rejouer(chasseur, origine, 1, provider="scripted") == (400, {
        "error": "Cette chasse a été jouée avec un modèle : choisissez Gemini ou Claude pour rejouer la variante."})
    status, data = rejouer(chasseur, origine, 1, provider="gemini")
    assert status == 201 and appels == ["gemini"]
    (rejeu,) = suite(chasseur, data["id"])
    assert rejeu[0]["provider"] == "gemini" and rejeu[-1]["batrang"]["etat"] == "bug"
    assert rejeu[-1]["model_calls"] == len(scenario)  # les appels du pilote : aucune IA n'a réécrit la variante
    nom = rejeu[-1]["serie"]["batrang"]["page"].split("/")[2]
    assert json.loads((chasseur.missions.reports_dir / "batrang" / nom / "batrang.json").read_text(encoding="utf-8"))["appels"] == len(scenario)
    assert not any(chasseur.missions.memory_dir.glob("*")) if chasseur.missions.memory_dir.exists() else True  # pas de mémoire


def test_rejouer_une_variante_de_la_demo_joue_son_scenario_a_elle(chasseur):  # noqa: F811
    """La variante 3 de la démo a son propre scénario : c'est lui qui est rejoué, pas celui de la première variante."""
    origine = chasse_de_la_demo(chasseur, (1, 3))
    fichier = chasseur.missions.reports_dir / "batrang" / origine / "batrang.json"
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    assert [v["numero"] for v in donnees["variantes"]] == [1, 3]
    donnees["variantes"][1].update(etat="bug", constat="Vu par le testeur")  # pour l'essai : la variante 3 devient un bug à confirmer
    fichier.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    status, data = rejouer(chasseur, origine, 3)
    assert status == 201, data
    (rejeu,) = suite(chasseur, data["id"])
    assert rejeu[0]["title"] == "CT-90 V3 Connexion sans mot de passe"
    assert rejeu[-1]["status"] == "PASS" and rejeu[-1]["batrang"]["mot"] == "Défaut non reproduit"
    assert rejeu[-1]["steps"] == 5  # les cinq actions du scénario de la variante 3, pas les dix de la première


def test_rejouer_fenetre_visible_par_defaut(chasseur, monkeypatch):  # noqa: F811
    """Un rejeu sert à voir le défaut : sans précision de la page, la fenêtre du navigateur est montrée."""
    origine = chasse_de_la_demo(chasseur)
    vues = []

    def faux_depart(source, variantes, providers, options, ecartees=None, numeros=None, rejeu_de=None):
        vues.append((options.headed, [v.titre for v in variantes], numeros, rejeu_de, source.title, source.url))
        raise alfred_server.MissionBusy("essai : rien ne part")

    monkeypatch.setattr(chasseur.missions, "start_chasse", faux_depart)
    assert request(chasseur, "POST", "/api/batrang/rejouer", {"chasse": origine, "numero": 1})[0] == 409
    assert request(chasseur, "POST", "/api/batrang/rejouer", {"chasse": origine, "numero": 1, "headed": False})[0] == 409
    assert [vue[0] for vue in vues] == [True, False]
    assert vues[0][1:4] == (["Commande sans code postal"], [1], {"chasse": origine, "variante": 1})
    assert vues[0][4] == TITRE and vues[0][5].endswith("/index.html")


def test_rejouer_dit_la_fenetre_quand_elle_est_montree():
    from alfred import narration

    assert narration.batrang_replay_start_speech(4, "CT-11 Commande complète", True) == "Je rejoue la variante V4 de CT-11, fenêtre visible."
    assert narration.batrang_replay_start_speech(4, "CT-11 Commande complète", False) == "Je rejoue la variante V4 de CT-11."
    assert narration.replay_note("V4 Mot de passe vide", "champ vide") == "Batrang, rejeu de la variante V4 Mot de passe vide (champ vide)."
    assert narration.replay_start_speech("Mot de passe vide.") == "Je rejoue la variante : Mot de passe vide."
    fin = narration.batrang_replay_done_speech
    assert fin("bug", False, True) == "Rejeu terminé. À vous de décider : confirmer, ou fausse piste."
    assert fin("rien", False, True) == "Rejeu terminé. À vous de décider : confirmer, ou fausse piste."
    assert fin("a_relancer", False, True) == "Rejeu terminé, sans réponse nette : vous pouvez le relancer."
    assert fin("non_testee", True, True) == "Rejeu arrêté, sans réponse nette : vous pouvez le relancer."
    assert fin("bug", False, False) == ("Rejeu terminé. Je n'ai pas pu le noter dans la chasse d'origine. "
                                        "À vous de décider : confirmer, ou fausse piste.")
    assert narration.batrang_decision_speech("fausse_piste") == "C'est noté : fausse piste. Cette variante sort des bugs à confirmer."
    assert narration.batrang_decision_speech("") == "Décision annulée : ce bug est de nouveau à confirmer."
    assert narration.batrang_confirm_speech("CT-08 Identifiant en majuscules", True) == (
        "Bug confirmé. J'en ai fait le cas de test CT-08 : il échouera tant que le défaut est là. Son exécution est rangée avec vos résultats.")
    assert narration.batrang_confirm_speech("CT-08 Identifiant en majuscules", False) == (
        "Bug confirmé. J'en ai fait le cas de test CT-08 : il échouera tant que le défaut est là. "
        "Son exécution n'a pas pu être rangée avec vos résultats : le dossier de la variante n'existe plus.")


def test_un_rejeu_qui_ne_reproduit_pas_le_defaut_le_note(chasseur, monkeypatch):  # noqa: F811
    """Le défaut a disparu (corrigé, ou la variante se trompait) : le rejeu le dit, et c'est toujours le testeur qui décide."""
    origine = chasse_de_la_demo(chasseur)
    fichier = chasseur.missions.reports_dir / "batrang" / origine / "batrang.json"
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    donnees.update(demo=False, modele="gemini (faux modèle)")
    fichier.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    # Les deux résultats de la variante ne citent aucun texte : le faux modèle rattache une vérification à chacun
    passe = [{"action": "check_url", "args": {"contains": "index", "resultat": 1}},
             {"action": "check_url", "args": {"contains": "index", "resultat": 2}},
             {"action": "finish", "args": {"status": "PASS", "summary": "Rien à signaler"}}]
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(passe))
    (rejeu,) = suite(chasseur, rejouer(chasseur, origine, 1, provider="gemini")[1]["id"])
    fin = rejeu[-1]
    assert fin["status"] == "PASS" and fin["batrang"]["mot"] == "Défaut non reproduit"
    assert fin["serie"]["batrang"]["rejeu"] == {"chasse": origine, "numero": 1, "etat": "rien", "note": True}
    assert fin["say"] == ("Défaut non reproduit : l'application a réagi comme attendu. "
                          "Rejeu terminé. À vous de décider : confirmer, ou fausse piste.")
    bug = bugs(chasseur)["chasses"][0]["bugs"][0]
    assert bug["rejeu"].endswith(": le défaut ne s'est pas reproduit") and bug["decision"] == ""


def test_un_rejeu_dont_la_chasse_a_disparu_se_termine_quand_meme(chasseur, monkeypatch):  # noqa: F811
    """Le dossier de la chasse d'origine est supprimé pendant le rejeu : le rejeu garde sa page, et Alfred dit ce qu'il n'a pas pu noter."""
    import shutil

    origine = chasse_de_la_demo(chasseur)
    vraie = batrang.noter_rejeu

    def chasse_supprimee(dossier, numero, rejeu):
        shutil.rmtree(dossier)
        return vraie(dossier, numero, rejeu)

    monkeypatch.setattr(batrang, "noter_rejeu", chasse_supprimee)
    (rejeu,) = suite(chasseur, rejouer(chasseur, origine, 1)[1]["id"])
    fin = rejeu[-1]
    assert fin["serie"]["batrang"]["rejeu"] == {"chasse": origine, "numero": 1, "etat": "bug", "note": False}
    assert fin["say"].endswith("Rejeu terminé. Je n'ai pas pu le noter dans la chasse d'origine. À vous de décider : confirmer, ou fausse piste.")
    assert request(chasseur, "GET", fin["serie"]["batrang"]["page"])[0] == 200


@pytest.mark.parametrize("corps, code, message", [
    ({"numero": 3}, 400, "La variante 3 n'est pas un bug à confirmer."),
    ({"numero": 7}, 400, "La variante 7 n'est pas un bug à confirmer."),
    ({"numero": [1]}, 400, "La variante [1] n'est pas un bug à confirmer."),
    ({"chasse": "20261224-000000_absente"}, 400, "Cette chasse est introuvable."),
    ({"chasse": "../../cas_de_test"}, 400, "Cette chasse est introuvable."),
    ({"navigateur": "netscape"}, 400, "Navigateur inconnu : « netscape ». Choisis chromium, firefox ou webkit."),
])
def test_rejeux_refuses(chasseur, corps, code, message):  # noqa: F811
    origine = chasse_de_la_demo(chasseur, (1, 3))
    status, data = rejouer(chasseur, **{"chasse": origine, "numero": 1, **corps})
    assert (status, data["error"]) == (code, message)
    assert chasseur.missions.current.finished and len(list((chasseur.missions.reports_dir / "batrang").iterdir())) == 1


def test_rejouer_sans_le_cas_d_origine_est_refuse(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    (chasseur.cases_dir / CT90).unlink()
    status, data = rejouer(chasseur, origine, 1)
    assert (status, data["error"]) == (400, f"Le cas d'origine, « {TITRE} », n'est plus dans vos cas de test : sans lui, "
                                            "je ne peux ni rejouer cette variante ni en faire un cas.")


def test_rejouer_la_demo_sans_son_scenario_est_refuse(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    (chasseur.cases_dir / "demo" / "scenario_batrang_CT-90.json").unlink()
    status, data = rejouer(chasseur, origine, 1)
    assert (status, data["error"]) == (400, "Le scénario de cette démo n'est plus là : cette variante ne peut pas être rejouée sans IA.")


def test_rejouer_la_demo_ne_joue_pas_le_scenario_d_une_autre_variante(chasseur):  # noqa: F811
    """Le fichier de la démo a changé depuis la chasse : la variante n° 1 n'y est plus la même. Rien n'est joué."""
    origine = chasse_de_la_demo(chasseur)
    fichier = chasseur.cases_dir / "demo" / "scenario_batrang_CT-90.json"
    etapes = json.loads(fichier.read_text(encoding="utf-8"))
    etapes[0]["variantes"][0]["titre"] = "Une autre idée"
    fichier.write_text(json.dumps(etapes, ensure_ascii=False), encoding="utf-8")
    status, data = rejouer(chasseur, origine, 1)
    assert (status, data["error"]) == (400, "Le scénario de cette démo n'est plus là : cette variante ne peut pas être rejouée sans IA.")
    assert len(list((chasseur.missions.reports_dir / "batrang").iterdir())) == 1


def test_une_variante_modifiee_sur_le_disque_ne_sort_pas_du_terrain(chasseur, monkeypatch):  # noqa: F811
    """Le fichier de la chasse est du texte sur le disque : une variante qui y écrirait une autre adresse est refusée au rejeu,
    comme elle l'aurait été le jour de la chasse."""
    origine = chasse_de_la_demo(chasseur)
    fichier = chasseur.missions.reports_dir / "batrang" / origine / "batrang.json"
    donnees = json.loads(fichier.read_text(encoding="utf-8"))
    donnees.update(demo=False, modele="gemini (faux modèle)")
    donnees["variantes"][0]["etapes"].append("Ouvrir https://ailleurs.example.org/compte et saisir le mot de passe")
    fichier.write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: pytest.fail("aucun moteur ne doit être préparé"))
    status, data = rejouer(chasseur, origine, 1, provider="gemini")
    assert (status, data["error"]) == (400, "Cette variante ne peut pas être rejouée : elle sort du terrain du cas "
                                            "(https://ailleurs.example.org/compte).")
    assert len(list((chasseur.missions.reports_dir / "batrang").iterdir())) == 1


def test_pas_de_rejeu_pendant_une_mission(chasseur, monkeypatch):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    monkeypatch.setattr(chasseur.missions.current, "finished", False)
    status, data = rejouer(chasseur, origine, 1)
    assert (status, data["error"]) == (409, "Une mission est déjà en cours : attendez sa fin ou arrêtez-la.")


def test_un_bug_confirme_ne_se_rejoue_plus_comme_une_variante(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    status, data = decider(chasseur, 1, "confirme", chasse=origine)
    assert status == 200 and data["cas"]["titre"] == "CT-06 Commande sans code postal"  # le numéro libre suivant, hors démos
    status, data = rejouer(chasseur, origine, 1)
    assert (status, data["error"]) == (400, "Ce bug est déjà confirmé : son cas de test est CT-06_commande_sans_code_postal.md.")
    # Le cas créé est dans la liste d'Alfred : il se rejoue désormais comme un cas du testeur
    assert "CT-06" in [cas["code"] for cas in request(chasseur, "GET", "/api/cases")[1]["cases"]]


def test_un_rejeu_ne_se_decide_pas(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    (rejeu,) = suite(chasseur, rejouer(chasseur, origine, 1)[1]["id"])
    nom = rejeu[-1]["serie"]["batrang"]["page"].split("/")[2]
    message = {"error": "Cette chasse est un rejeu : la décision se prend sur la chasse d'origine."}
    assert decider(chasseur, 1, "confirme", chasse=nom) == (400, message)
    assert decider(chasseur, 1, "fausse_piste", chasse=nom) == (400, message)
    assert rejouer(chasseur, nom, 1) == (400, message)
    assert sorted(f.name for f in chasseur.cases_dir.glob("*.md")) == ["CT-01_autre.md"]  # aucun cas créé


def test_la_date_du_rejeu_vient_de_l_horloge_du_serveur(chasseur):  # noqa: F811
    origine = chasse_de_la_demo(chasseur)
    avant = datetime.now().replace(microsecond=0)
    suite(chasseur, rejouer(chasseur, origine, 1)[1]["id"])
    donnees = json.loads((chasseur.missions.reports_dir / "batrang" / origine / "batrang.json").read_text(encoding="utf-8"))
    (note,) = donnees["variantes"][0]["rejeux"]
    assert avant <= datetime.fromisoformat(note["quand"]) <= datetime.now() and note["etat"] == "bug" and note["constat"] == CONSTAT


# --- L'interface : la fenêtre « Bugs à confirmer » -------------------------------------------------------------


def test_interface_bugs_a_confirmer(decideur, pw_page, monkeypatch):
    """Le bouton apparaît quand un bug attend une décision. Dans la fenêtre : chaque bug, ce qu'il coûte de rejouer, et les
    trois boutons. Fausse piste s'annule, confirmer crée le cas, et la liste des cas suit."""
    from playwright.sync_api import expect

    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")  # un moteur prêt : le rejeu d'une chasse jouée avec un modèle est possible
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    errors, envois = [], []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.on("request", lambda r: envois.append(r.post_data_json) if r.url.endswith("/api/batrang/decision") else None)
    pw_page.goto(decideur.url)
    bouton = pw_page.locator("#bouton-bugs")
    expect(bouton).to_be_visible()
    expect(bouton).to_have_text("Bugs à confirmer (2)")
    bouton.click()
    fenetre = pw_page.locator("#fenetre-bugs")
    expect(fenetre).to_be_visible()
    expect(pw_page.locator("#bugs-titre")).to_have_text("Bugs à confirmer")
    expect(fenetre.locator(".bugs-mode-emploi")).to_contain_text("Une décision ne lance rien.")
    chasses = fenetre.locator(".bugs-chasse")
    expect(chasses).to_have_count(1)
    expect(chasses.locator("h3")).to_have_text("CT-01 Connexion avec un utilisateur valide")
    expect(chasses.locator(".bugs-origine")).to_have_text("Chasse du 24/12/2026 à 22:30 · claude (claude-haiku-5-5)")
    cartes = fenetre.locator(".bug")
    expect(cartes).to_have_count(2)
    premiere = cartes.nth(0)
    expect(premiere.locator(".proposition-titre")).to_have_text("V2 Identifiant en majuscules")
    expect(premiere.locator(".priorite")).to_have_text("casse")
    expect(premiere.locator(".proposition-phrase")).to_have_text("L'identifiant ne devrait pas dépendre de la casse.")
    expect(premiere.locator(".bug-constat")).to_have_text("Constat : L'identifiant en majuscules est refusé. Gravité majeure, selon l'IA.")
    expect(premiere.locator(".bug-rejeu")).to_have_text("Pas encore rejouée.")
    expect(premiere.locator("summary")).to_have_text("3 étapes, 1 résultat attendu")
    premiere.locator("summary").click()
    expect(premiere.locator("pre")).to_contain_text("2. Saisir « [mot de passe] » dans le second champ")  # le repère, jamais le mot de passe
    assert "secret_sauce" not in fenetre.inner_text()
    # Ce que coûte un rejeu est écrit avant le clic, avec le moteur qui jouera
    expect(pw_page.locator("#bugs-moteur")).to_have_value("gemini")
    assert pw_page.locator("#bugs-moteur option:not([disabled])").all_text_contents() == ["Gemini"]
    expect(premiere.locator(".bug-cout")).to_have_text(
        "Rejouer : la variante seule, fenêtre visible, avec Gemini. 26 appels au modèle au plus (20 actions, 5 regards d'Oracle, 1 diagnostic).")
    assert [b.inner_text() for b in premiere.locator(".bug-actions button").all()] == ["Rejouer", "Confirmer", "Fausse piste"]
    expect(premiere.locator(".bug-rejouer")).to_be_enabled()

    # Fausse piste : la carte le dit, le compteur baisse, et la décision s'annule
    premiere.locator(".bug-ecarter").click()
    expect(premiere.locator(".bug-etat")).to_have_text("Écartée : fausse piste.")
    expect(premiere).to_have_attribute("data-decision", "fausse_piste")
    expect(premiere.locator(".bug-actions")).to_be_hidden()
    assert premiere.locator(".bug-cout").count() == 0  # plus de bouton « Rejouer », plus de coût annoncé
    expect(bouton).to_have_text("Bugs à confirmer (1)")
    expect(pw_page.locator("#voix")).to_have_text("C'est noté : fausse piste. Cette variante sort des bugs à confirmer.")
    premiere.locator(".bug-annuler").click()
    expect(premiere.locator(".bug-actions")).to_be_visible()
    expect(premiere).to_have_attribute("data-decision", "")
    expect(bouton).to_have_text("Bugs à confirmer (2)")
    # La page n'envoie que le nom de la chasse, le numéro et la décision : jamais le texte d'une variante
    assert envois == [{"chasse": ORIGINE, "numero": 2, "decision": "fausse_piste"}, {"chasse": ORIGINE, "numero": 2, "decision": ""}]

    # La page de la chasse et la fiche d'anomalie s'ouvrent par-dessus, dans la fenêtre des fichiers
    chasses.locator('.lien:has-text("Lire la chasse")').click()
    expect(pw_page.locator("#fenetre-fichier")).to_be_visible()
    expect(pw_page.locator("#fichier-page")).to_have_attribute("src", f"/batrang/{ORIGINE}/batrang.html")
    pw_page.click("#fichier-fermer")
    expect(fenetre).to_be_visible()
    premiere.locator('.lien:has-text("Fiche d\'anomalie")').click()
    expect(pw_page.locator("#fichier-page")).to_have_attribute("src", f"/batrang/{ORIGINE}/V2_identifiant_en_majuscules/anomalie.html")
    pw_page.click("#fichier-fermer")

    # Confirmer : le bug devient un cas de test, qui apparaît dans la liste d'Alfred
    assert pw_page.locator(".carte-cas", has_text="CT-08").count() == 0
    pw_page.click("#bugs-fermer")
    pw_page.locator(".carte-cas", has_text="CT-07").click()
    pw_page.fill("#url-mission", "https://recette.exemple.fr/panier.html")  # le testeur prépare autre chose à côté
    bouton.click()
    premiere.locator(".bug-confirmer").click()
    expect(premiere.locator(".bug-etat")).to_have_text(
        "Confirmé : c'est maintenant votre cas de test CT-08 (CT-08_identifiant_en_majuscules.md). "
        "Son exécution compte dans le point de recette, à la date de la chasse.")
    expect(premiere.locator(".bug-actions")).to_be_hidden()
    assert premiere.locator(".bug-annuler").count() == 0  # un cas créé ne s'annule pas d'un clic : c'est un fichier du testeur
    expect(bouton).to_have_text("Bugs à confirmer (1)")
    expect(pw_page.locator("#voix")).to_contain_text("Bug confirmé. J'en ai fait le cas de test CT-08")
    expect(pw_page.locator(".carte-cas", has_text="CT-08")).to_have_count(1)
    assert (decideur.cases_dir / "CT-08_identifiant_en_majuscules.md").is_file()
    # La liste a gagné un cas, rien d'autre n'a bougé : ni le cas choisi, ni l'adresse que le testeur avait changée
    expect(pw_page.locator(".carte-cas", has_text="CT-07")).to_have_attribute("aria-pressed", "true")
    expect(pw_page.locator(".carte-cas", has_text="CT-08")).to_have_attribute("aria-pressed", "false")
    expect(pw_page.locator("#url-mission")).to_have_value("https://recette.exemple.fr/panier.html")

    # Fermée puis rouverte : la chasse a encore un bug à décider, et le bug confirmé y garde sa mention
    pw_page.click("#bugs-fermer")
    expect(fenetre).to_be_hidden()
    bouton.click()
    expect(cartes).to_have_count(2)
    expect(cartes.nth(0).locator(".bug-etat")).to_contain_text("Confirmé : c'est maintenant votre cas de test CT-08")
    # Le dernier bug décidé : plus rien à confirmer, le bouton de gauche s'efface ; la fenêtre ouverte garde ses lignes
    cartes.nth(1).locator(".bug-ecarter").click()
    expect(cartes.nth(1).locator(".bug-etat")).to_have_text("Écartée : fausse piste.")
    expect(bouton).to_be_hidden()
    expect(cartes).to_have_count(2)
    assert errors == []


def test_interface_bugs_sans_moteur_ni_cas_d_origine(decideur, pw_page, monkeypatch):
    """Aucun moteur prêt : le rejeu d'une chasse jouée avec un modèle est grisé, et la fenêtre dit pourquoi. Cas d'origine
    disparu : ni rejeu ni cas créé, mais une piste peut encore être écartée."""
    from playwright.sync_api import expect

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pw_page.goto(decideur.url)
    pw_page.click("#bouton-bugs")
    carte = pw_page.locator("#fenetre-bugs .bug").nth(0)
    expect(carte.locator(".bug-rejouer")).to_be_disabled()
    expect(carte.locator(".bug-confirmer")).to_be_enabled()
    expect(carte.locator(".bug-cout")).to_have_text(
        "Rejouer : aucun moteur n'est prêt. Cette chasse a été jouée avec un modèle : il faut la clé de Gemini ou de Claude.")
    pw_page.click("#bugs-fermer")

    (decideur.cases_dir / "CT-01_connexion.md").unlink()
    pw_page.click("#bouton-bugs")
    expect(pw_page.locator("#fenetre-bugs .bugs-sans-source")).to_have_text(
        "Le cas d'origine n'est plus dans vos cas de test : sans lui, ni rejeu ni cas créé. Vous pouvez encore écarter une piste.")
    expect(carte.locator(".bug-rejouer")).to_be_disabled()
    expect(carte.locator(".bug-confirmer")).to_be_disabled()
    expect(carte.locator(".bug-ecarter")).to_be_enabled()
    assert carte.locator(".bug-cout").count() == 0  # pas de coût annoncé pour un rejeu qui ne peut pas avoir lieu


def test_interface_une_chasse_jouee_sur_un_autre_site_le_dit(decideur, pw_page):
    """La chasse a été jouée ailleurs que sur l'adresse du cas : la fenêtre montre cette adresse, là où un rejeu irait."""
    from playwright.sync_api import expect

    pw_page.goto(decideur.url)
    pw_page.click("#bouton-bugs")
    expect(pw_page.locator("#fenetre-bugs .bugs-chasse")).to_have_count(1)
    assert pw_page.locator("#fenetre-bugs .bugs-autre-site").count() == 0  # jouée sur l'adresse du cas : rien à signaler
    pw_page.click("#bugs-fermer")
    donnees = json.loads((decideur.chasse.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["url"] = "https://recette.exemple.fr/index.html"
    (decideur.chasse.dossier / "batrang.json").write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    pw_page.click("#bouton-bugs")
    expect(pw_page.locator("#fenetre-bugs .bugs-autre-site")).to_have_text(
        "Jouée sur une autre adresse que celle du cas : https://recette.exemple.fr/index.html. Un rejeu ira à cette adresse.")


def test_interface_le_cout_du_rejeu_suit_oracle_et_une_mission_en_cours(decideur, pw_page, monkeypatch):
    """Oracle interdit dans la page : ses regards ne sont pas comptés. Mission en cours : le rejeu attend, et la fenêtre le dit."""
    from playwright.sync_api import expect

    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    pw_page.goto(decideur.url)
    pw_page.locator(".carte-cas", has_text="CT-07").click()
    pw_page.uncheck("#option-oracle")
    pw_page.click("#bouton-bugs")
    carte = pw_page.locator("#fenetre-bugs .bug").nth(0)
    expect(pw_page.locator("#bugs-moteur")).to_have_value("claude")  # le seul moteur prêt
    expect(carte.locator(".bug-cout")).to_have_text(
        "Rejouer : la variante seule, fenêtre visible, avec Claude. 21 appels au modèle au plus (20 actions, 1 diagnostic).")
    pw_page.click("#bugs-fermer")
    pw_page.evaluate("() => { window.Alfred.etat.mission = { id: 'en-cours', fini: false }; }")
    pw_page.click("#bouton-bugs")
    expect(carte.locator(".bug-rejouer")).to_be_disabled()
    expect(carte.locator(".bug-cout")).to_have_text(
        "Rejouer : la variante seule, fenêtre visible, avec Claude. 21 appels au modèle au plus (20 actions, 1 diagnostic). "
        "Une mission est en cours : attendez sa fin pour rejouer.")
    expect(carte.locator(".bug-confirmer")).to_be_enabled()  # décider ne joue rien : une mission en cours ne l'empêche pas


def test_interface_le_moteur_d_un_rejeu_se_choisit(decideur, pw_page, monkeypatch):
    """Deux moteurs prêts : la fenêtre propose celui de la page, et le coût annoncé suit le choix."""
    from playwright.sync_api import expect

    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    pw_page.goto(decideur.url)
    pw_page.locator(".carte-cas", has_text="CT-07").click()
    pw_page.locator('input[name="moteur"][value="claude"]').check(force=True)
    pw_page.click("#bouton-bugs")
    carte = pw_page.locator("#fenetre-bugs .bug").nth(0)
    expect(pw_page.locator("#bugs-moteur-ligne")).to_be_visible()
    expect(pw_page.locator("#bugs-moteur")).to_have_value("claude")  # le moteur choisi dans la page
    expect(carte.locator(".bug-cout")).to_contain_text("fenêtre visible, avec Claude. 26 appels au modèle au plus")
    pw_page.select_option("#bugs-moteur", "gemini")
    expect(carte.locator(".bug-cout")).to_contain_text("fenêtre visible, avec Gemini. 26 appels au modèle au plus")
    with pw_page.expect_request(lambda r: r.url.endswith("/api/batrang/rejouer")) as envoi:
        pw_page.route("**/api/batrang/rejouer", lambda route: route.fulfill(status=409, content_type="application/json",
                                                                            body='{"error": "essai : rien ne part"}'))
        carte.locator(".bug-rejouer").click()
    assert envoi.value.post_data_json["provider"] == "gemini"  # le moteur de la fenêtre, pas celui de la page
    expect(pw_page.locator("#bugs-message")).to_have_text("essai : rien ne part")  # un refus s'affiche dans la fenêtre, qui reste ouverte
    expect(pw_page.locator("#fenetre-bugs")).to_be_visible()


def test_interface_chasse_sans_bug_rien_a_decider(chasseur, pw_page):  # noqa: F811
    """Une chasse qui ne trouve rien ne propose pas de décider, et le bouton de gauche ne vient pas."""
    from playwright.sync_api import expect

    pw_page.goto(chasseur.url)
    pw_page.locator(".carte-cas", has_text="CT-90").click()
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-batrang")
    cartes = pw_page.locator("#fenetre-batrang .proposition")
    expect(cartes).to_have_count(3)
    for rang in (0, 1):
        cartes.nth(rang).locator("input").uncheck()
    pw_page.click("#batrang-lancer")
    resultat = pw_page.locator(".verdict-batrang")
    expect(resultat).to_be_visible(timeout=60_000)
    expect(resultat).to_have_attribute("data-classe", "OK")
    expect(resultat.locator('.bouton-fichier:has-text("Décider des bugs")')).to_be_hidden()
    expect(resultat.locator('.bouton-fichier:has-text("Lire la chasse")')).to_be_visible()
    expect(pw_page.locator("#bouton-bugs")).to_be_hidden()


def test_interface_la_fenetre_s_ouvre_sur_la_chasse_dont_on_vient(decideur, pw_page, tmp_path):
    """Plusieurs chasses attendent une décision : depuis le résultat d'une chasse ou d'un rejeu, la fenêtre s'ouvre sur la bonne."""
    from playwright.sync_api import expect

    for heure in ("10", "11", "12"):  # trois chasses plus récentes, qui passent devant dans la liste
        recente = batrang.Chasse(f"CT-07 Panier à {heure} h", "https://boutique.exemple.fr/panier.html", datetime(2026, 12, 25, int(heure), 0),
                                 tmp_path / "rapports" / "batrang" / f"20261225-{heure}0000_ct_07", "claude (claude-haiku-5-5)",
                                 [batrang.Passage(numero, MAJUSCULES, "bug", "FAIL", "Le total oublie la livraison", "majeure")
                                  for numero in (1, 2, 3)])
        batrang.ecrire(recente)
    pw_page.set_viewport_size({"width": 1280, "height": 720})
    pw_page.goto(decideur.url)
    expect(pw_page.locator("#bouton-bugs")).to_have_text("Bugs à confirmer (11)")
    pw_page.click("#bouton-bugs")
    blocs = pw_page.locator("#fenetre-bugs .bugs-chasse")
    expect(blocs).to_have_count(4)
    ancienne = pw_page.locator(f'#fenetre-bugs .bugs-chasse[data-chasse="{ORIGINE}"] h3')
    expect(blocs.nth(0).locator("h3")).to_be_in_viewport()
    expect(ancienne).not_to_be_in_viewport()  # ouverte par son bouton : la liste commence par la chasse la plus récente
    pw_page.click("#bugs-fermer")
    pw_page.evaluate("chasse => document.dispatchEvent(new CustomEvent('alfred:bugs', { detail: { chasse } }))", ORIGINE)
    expect(pw_page.locator("#fenetre-bugs")).to_be_visible()
    expect(ancienne).to_be_in_viewport()
    expect(blocs.nth(0).locator("h3")).not_to_be_in_viewport()


def test_interface_statut_illisible_pas_de_bouton(decideur, pw_page):
    """La page n'a pas pu lire le statut d'Alfred : elle n'affiche pas un bouton « Bugs à confirmer » sans rien derrière."""
    from playwright.sync_api import expect

    pw_page.route("**/api/status", lambda route: route.abort())
    pw_page.goto(decideur.url)
    expect(pw_page.locator("#voix")).to_contain_text("Alfred ne répond plus")
    expect(pw_page.locator("#bouton-bugs")).to_be_hidden()


def test_interface_sans_bug_pas_de_bouton(alfred, pw_page):  # noqa: F811
    from playwright.sync_api import expect

    pw_page.goto(alfred.url)
    expect(pw_page.locator("#bouton-synthese")).to_be_visible()
    expect(pw_page.locator("#bouton-bugs")).to_be_hidden()


def test_interface_rejouer_un_bug(chasseur, pw_page, monkeypatch):  # noqa: F811
    """Après une chasse : « Décider des bugs » sous le résultat, « Rejouer » dans la fenêtre. Le rejeu se suit comme une
    mission ; à la fin, Alfred dit si le défaut est revenu et propose de décider."""
    import json as _json

    from playwright.sync_api import expect

    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")  # un moteur est prêt : il ne sert pas pour une chasse de la démo
    errors, envois = [], []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))

    def sans_fenetre(route):  # les essais tournent sans écran : la demande de la page est notée, puis jouée sans fenêtre
        corps = route.request.post_data_json
        envois.append(corps)
        route.continue_(post_data=_json.dumps({**corps, "headed": False}))

    pw_page.route("**/api/batrang/rejouer", sans_fenetre)
    pw_page.goto(chasseur.url)
    pw_page.evaluate("() => { window.cibles = []; document.addEventListener('alfred:bugs', (e) => window.cibles.push(e.detail && e.detail.chasse)); }")
    pw_page.locator(".carte-cas", has_text="CT-90").click()
    pw_page.fill("#option-pause", "0")
    expect(pw_page.locator("#bouton-bugs")).to_be_hidden()
    pw_page.click("#bouton-batrang")
    cartes = pw_page.locator("#fenetre-batrang .proposition")
    expect(cartes).to_have_count(3)
    for rang in (1, 2):
        cartes.nth(rang).locator("input").uncheck()
    pw_page.click("#batrang-lancer")
    resultat = pw_page.locator(".verdict-batrang")
    expect(resultat).to_be_visible(timeout=60_000)
    expect(resultat.locator(".verdict-batrang-phrase")).to_have_text("1 bug à confirmer sur 1 variante jouée.")
    # La chasse a trouvé un bug : le bouton de gauche apparaît, et le résultat propose de décider
    expect(pw_page.locator("#bouton-bugs")).to_have_text("Bugs à confirmer (1)")
    resultat.locator('.bouton-fichier:has-text("Décider des bugs")').click()
    fenetre = pw_page.locator("#fenetre-bugs")
    expect(fenetre).to_be_visible()
    carte = fenetre.locator(".bug")
    expect(carte).to_have_count(1)
    expect(fenetre.locator(".bugs-origine")).to_have_text(re.compile(r"^Chasse du \d\d/\d\d/\d{4} à \d\d:\d\d · démo sans IA$"))
    expect(carte.locator(".bug-cout")).to_have_text("Rejouer : la variante seule, fenêtre visible. Démo sans IA : aucun appel au modèle.")
    expect(pw_page.locator("#bugs-moteur-ligne")).to_be_hidden()  # une chasse de la démo se rejoue avec son scénario
    carte.locator(".bug-rejouer").click()
    expect(fenetre).to_be_hidden()
    # La page envoie la chasse, le numéro et les réglages de la mission ; la fenêtre du navigateur est demandée
    (corps,) = envois
    assert sorted(corps) == ["appareil", "chasse", "headed", "memoire", "navigateur", "numero", "oracle", "pause", "provider"]
    assert (corps["numero"], corps["headed"], corps["pause"]) == (1, True, 0) and re.fullmatch(r"\d{8}-\d{6}_ct_90", corps["chasse"])

    rejeu = pw_page.locator('.verdict-batrang[data-rejeu="oui"]')
    expect(rejeu).to_be_visible(timeout=60_000)
    expect(rejeu).to_have_attribute("data-classe", "KO")
    expect(rejeu.locator(".verdict-batrang-mot")).to_have_text("Batrang : rejeu de la variante")
    expect(rejeu.locator(".verdict-batrang-phrase")).to_have_text("Le défaut s'est reproduit au rejeu.")
    assert rejeu.locator(".verdict-batrang-pistes").count() == 0
    expect(pw_page.locator(".note-journal").first).to_have_text(
        "Batrang, rejeu de la variante V1 Commande sans code postal (champ obligatoire vide).")
    expect(pw_page.locator(".verdict-variante")).to_have_text("Pour la chasse : défaut reproduit.")
    expect(pw_page.locator("#cadran-mot")).to_have_text("REJEU")
    expect(pw_page.locator("#cadran-compteur")).to_have_text("Défaut reproduit")
    assert pw_page.locator("#cadran").get_attribute("aria-label") == "Alfred : rejeu terminé, défaut reproduit"
    expect(pw_page.locator("#voix")).to_contain_text("Rejeu terminé. À vous de décider : confirmer, ou fausse piste.")
    expect(pw_page.locator("#bouton-bugs")).to_have_text("Bugs à confirmer (1)")  # le rejeu n'est pas un bug de plus
    assert [b.inner_text() for b in rejeu.locator("button").all()] == ["Décider de ce bug", "Lire le rejeu"]

    # Le rejeu informe, le testeur décide : la fenêtre se rouvre sur le bug, avec ce que le rejeu a donné
    rejeu.locator('.bouton-fichier:has-text("Décider de ce bug")').click()
    expect(fenetre).to_be_visible()
    expect(carte.locator(".bug-rejeu")).to_have_text(re.compile(r"^Rejouée le \d\d/\d\d/\d{4} à \d\d:\d\d : le défaut s'est reproduit\.$"))
    # Les deux boutons ouvrent la fenêtre sur la chasse où la décision se prend : celle d'origine, même depuis le rejeu
    assert pw_page.evaluate("() => window.cibles") == [corps["chasse"], corps["chasse"]]
    carte.locator(".bug-confirmer").click()
    expect(carte.locator(".bug-etat")).to_contain_text("Confirmé : c'est maintenant votre cas de test CT-06")
    expect(pw_page.locator("#bouton-bugs")).to_be_hidden()
    assert errors == []
