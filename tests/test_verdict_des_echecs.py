"""Un échec se prouve comme un « Réussi » : par une vérification qui porte sur un résultat attendu.

Avant, toute vérification fausse donnait « Échec », même celle d'un texte que le modèle avait inventé, et le modèle
pouvait conclure « Échec » alors que chaque résultat attendu était prouvé. Deux fausses alertes vues en recette.

- Une vérification fausse ne met un résultat en échec que si, vraie, elle l'aurait prouvé (ou en partie) ;
- ne pas trouver un texte que le cas ne cite nulle part ne prouve rien : le modèle l'a deviné ;
- une vérification fausse qui ne porte sur aucun résultat attendu ne condamne plus le cas ;
- un « Échec » conclu alors que tout est prouvé et que rien n'a échoué est refusé ; si le modèle insiste, le test
  n'est pas concluant, et c'est au testeur de trancher.
"""

import json

import pytest
from test_alfred import read_events, request
from test_couverture import ABSENT, CASE, PAGE, VIDE, attendu, etape
from test_verdict_resultats import COMPLET, INSISTE, PASS, VRAIS, jouer

from agent import browser, couverture
from agent.memoire import Memory
from agent.prompts import build_user_message
from agent.runner import MAX_REFUS_DE_CONCLURE, final_status
from agent.testcase import parse_test_case, resultats_attendus

PANIER = attendu("Le panier contient 3 articles")
LETTRE = "Je souhaite recevoir la lettre"


def etat(ligne, verification, cas=""):
    return couverture.bilan([ligne], [verification], cas)[0].etat


# --- Quelle vérification fausse met un résultat en échec --------------------------------------------------


@pytest.mark.parametrize("ligne, verification", [
    (PAGE, etape("check_text", vrai=False, text="Products")),  # le texte du testeur, cherché et absent
    (PAGE, etape("check_text", vrai=False, text="Products", resultat=1)),
    (ABSENT, etape("check_text", vrai=False, text="Products", absent=True)),  # le texte interdit est là
    (CASE, etape("check_state", vrai=False, ref=4, state="checked", element=LETTRE, resultat=1)),
    (PANIER, etape("check_count", vrai=False, text="article", count=3, resultat=1)),
    (VIDE, etape("check_value", vrai=False, ref=4, value="", element="Code postal", resultat=1)),
    # Oracle a jugé la ligne du testeur, telle quelle, et ne la voit pas : pas besoin de numéro
    (attendu("Chaque produit a sa propre image"),
     etape("check_visual", vrai=False, expected="Chaque produit a sa propre image", par_ia=True)),
])
def test_une_verification_fausse_qui_aurait_prouve_le_resultat_le_met_en_echec(ligne, verification):
    assert etat(ligne, verification) == couverture.EN_ECHEC


@pytest.mark.parametrize("ligne, verification", [
    # Le cas attend l'absence de « Products » : ne pas le trouver va dans son sens, même si le modèle vise ce résultat
    (ABSENT, etape("check_text", vrai=False, text="Products", resultat=1)),
    # Le cas attend « Products », le modèle a cherché autre chose
    (PAGE, etape("check_text", vrai=False, text="Bienvenue", resultat=1)),
    (PAGE, etape("check_url", vrai=False, contains="Products", resultat=1)),  # dans l'adresse : le cas parle de la page
    # Le cas attend « cochée », le modèle a regardé si la case est active
    (CASE, etape("check_state", vrai=False, ref=4, state="enabled", element=LETTRE, resultat=1)),
    # Le cas attend 3 articles, le modèle en a cherché 2
    (PANIER, etape("check_count", vrai=False, text="article", count=2, resultat=1)),
    # Une vérification sans numéro, sur un texte que le cas ne cite pas
    (VIDE, etape("check_text", vrai=False, text="Sans rapport")),
])
def test_une_verification_fausse_a_cote_du_resultat_ne_le_met_pas_en_echec(ligne, verification):
    assert etat(ligne, verification) == couverture.NON_VERIFIE


MESSAGE = attendu("Un message d'erreur s'affiche")
CAS_DEVINE = """# CT-80 Connexion refusée
URL : https://exemple.test/

## Étapes
1. Saisir « alfred » dans le champ Identifiant
2. Cliquer sur Connexion

## Résultats attendus
- Un message d'erreur s'affiche
"""


def test_ne_pas_trouver_un_texte_que_le_cas_ne_cite_pas_ne_prouve_rien():
    """La ligne ne cite rien : le modèle devine un texte, ne le trouve pas, et le rattache au résultat. Son absence ne
    dit pas que le résultat manque (le site écrit peut-être son message autrement)."""
    devine = etape("check_text", vrai=False, text="Identifiants invalides", resultat=1)
    assert etat(MESSAGE, devine, CAS_DEVINE) == couverture.NON_VERIFIE
    assert etat(MESSAGE, etape("check_url", vrai=False, contains="erreur", resultat=1), CAS_DEVINE) == couverture.NON_VERIFIE
    # Un texte que le cas donne, lui, n'est pas deviné : « alfred » vient de l'étape 1
    assert etat(MESSAGE, etape("check_text", vrai=False, text="alfred", resultat=1), CAS_DEVINE) == couverture.EN_ECHEC
    assert etat(MESSAGE, etape("check_text", vrai=False, text="Bonjour Alfred !", resultat=1), CAS_DEVINE) == couverture.EN_ECHEC
    # Trouver un texte qui devait être absent est un constat sur la page, pas une supposition
    present = etape("check_text", vrai=False, text="Identifiants invalides", absent=True, resultat=1)
    assert etat(attendu("Aucun message d'erreur ne s'affiche"), present, CAS_DEVINE) == couverture.EN_ECHEC
    # Les autres vérifications comparent ce que la page montre : elles comptent toujours
    assert etat(MESSAGE, etape("check_count", vrai=False, text="erreur", count=1, resultat=1), CAS_DEVINE) == couverture.EN_ECHEC
    # Sans le texte du cas, le programme ne sait pas d'où vient le texte cherché : il garde l'ancienne règle
    assert etat(MESSAGE, devine) == couverture.EN_ECHEC


# --- Ce que le modèle lit après une vérification fausse qui ne compte pas ---------------------------------------


@pytest.mark.parametrize("ligne, verification, constat, quoi_faire", [
    (ABSENT, etape("check_text", vrai=False, text="Products", resultat=1),
     "le cas attend l'absence de « Products », et ne pas le trouver va dans son sens.", "Pour le prouver, ajoute \"absent\": true."),
    (PAGE, etape("check_text", vrai=False, text="Bienvenue", resultat=1),
     "le cas y attend « Products ».", "Vérifie ce texte, tel que le cas l'écrit."),
    (PAGE, etape("check_url", vrai=False, contains="Products", resultat=1),
     "le cas attend que « Products » s'affiche dans la page, pas dans son adresse.", ""),
    (CASE, etape("check_state", vrai=False, ref=4, state="enabled", element=LETTRE, resultat=1),
     "le cas n'attend pas cet état (actif).", ""),
    (PANIER, etape("check_count", vrai=False, text="article", count=2, resultat=1),
     "le cas y attend 3.", "Vérifie cette valeur."),
])
def test_le_modele_lit_pourquoi_son_echec_ne_dit_rien_du_resultat(ligne, verification, constat, quoi_faire):
    debut = "Cette vérification a échoué, mais elle ne dit rien du résultat 1 : "
    assert couverture.objection(ligne, verification) == debut + constat
    assert couverture.conseil(ligne, verification) == quoi_faire


def test_le_modele_lit_qu_un_texte_devine_ne_prouve_rien():
    devine = etape("check_text", vrai=False, text="Identifiants invalides", resultat=1)
    assert couverture.objection(MESSAGE, devine, CAS_DEVINE) == (
        "Cette vérification a échoué, mais elle ne dit rien du résultat 1 : le cas ne cite pas ce texte, et ne pas le "
        "trouver ne prouve rien.")
    assert couverture.conseil(MESSAGE, devine, CAS_DEVINE) == (
        "Lis la page : vérifie un texte qu'elle affiche vraiment, ou soumets la ligne à Oracle avec check_visual.")
    # Une vérification fausse qui met bien le résultat en échec n'appelle aucune remarque
    assert couverture.objection(PAGE, etape("check_text", vrai=False, text="Products", resultat=1)) is None
    assert couverture.objection(MESSAGE, etape("check_text", vrai=False, text="alfred", resultat=1), CAS_DEVINE) is None


# --- Le verdict --------------------------------------------------------------------------------------------

TROIS = resultats_attendus(VRAIS)
PROUVES = [etape("check_text", numero=2, text="Boutique Démo"), etape("check_text", numero=3, text="Site local"),
           etape("check_value", numero=4, ref=2, value="", element="Identifiant", resultat=3)]
INVENTEE = etape("check_text", vrai=False, numero=5, text="Bienvenue dans la boutique")
HORS_CAS = "Une vérification qui ne porte sur aucun résultat attendu a échoué (étape 5) : elle ne compte pas dans le verdict."


def test_une_verification_inventee_qui_echoue_ne_condamne_plus_le_cas():
    assert final_status("PASS", "Tout est bon", [*PROUVES, INVENTEE], TROIS) == ("PASS", f"Tout est bon {HORS_CAS}")
    deux = [*PROUVES, INVENTEE, etape("check_url", vrai=False, numero=6, contains="panier")]
    assert final_status("PASS", "Tout est bon", deux, TROIS) == (
        "PASS", "Tout est bon Des vérifications qui ne portent sur aucun résultat attendu ont échoué (étapes 5 et 6) : "
                "elles ne comptent pas dans le verdict.")
    # Elle ne donne pas un « Réussi » non plus : chaque résultat attendu reste à prouver
    statut, conclusion = final_status("PASS", "Tout est bon", [PROUVES[0], INVENTEE], TROIS)
    assert statut == "BLOQUE" and conclusion.startswith("Résultats attendus non vérifiés : 2 (")
    assert final_status("BLOQUE", "Bouton introuvable", [PROUVES[0], INVENTEE], TROIS) == ("BLOQUE", "Bouton introuvable")


def test_un_resultat_trouve_faux_reste_un_echec_quoi_que_dise_le_modele():
    faux = [PROUVES[0], etape("check_text", vrai=False, numero=3, text="Site local")]
    assert final_status("PASS", "Tout est bon", faux, TROIS) == ("FAIL", "Au moins une vérification a échoué. Tout est bon")
    assert final_status("BLOQUE", "Je ne sais pas", faux, TROIS) == ("FAIL", "Au moins une vérification a échoué. Je ne sais pas")
    assert final_status("FAIL", "Le texte manque", faux, TROIS) == ("FAIL", "Le texte manque")


def test_un_echec_conclu_alors_que_tout_est_prouve_n_est_pas_un_echec():
    statut, conclusion = final_status("FAIL", "Le ticket a été créé sans titre", PROUVES, TROIS)
    assert statut == "BLOQUE" and conclusion == (
        "Test non concluant : l'IA conclut à un échec, alors que chaque résultat attendu est prouvé et qu'aucune de leurs "
        "vérifications n'a échoué. À trancher par le testeur. Ce que dit l'IA : Le ticket a été créé sans titre")
    assert final_status("FAIL", "", PROUVES, TROIS)[1].endswith("À trancher par le testeur.")
    # Tant qu'un résultat attendu n'est pas prouvé, le modèle peut toujours conclure à un échec : il a pu être arrêté avant
    assert final_status("FAIL", "Bouton absent", PROUVES[:2], TROIS) == ("FAIL", "Bouton absent")
    assert final_status("FAIL", "Bouton absent", [PROUVES[0], INVENTEE], TROIS) == ("FAIL", "Bouton absent")


def test_un_cas_sans_resultats_attendus_garde_l_ancienne_regle():
    assert final_status("PASS", "Tout est bon", [PROUVES[0], INVENTEE]) == ("FAIL", "Au moins une vérification a échoué. Tout est bon")
    assert final_status("FAIL", "x", PROUVES) == ("FAIL", "x")


# --- Dans une vraie exécution ----------------------------------------------------------------------------------

ECHEC = {"action": "finish", "args": {"status": "FAIL", "summary": "Le ticket a été créé sans titre"}}
DEVINE = {"action": "check_text", "args": {"text": "Bienvenue dans la boutique"}}
SAISIE = {"action": "fill", "target": "#user-name", "args": {"text": "alfred"}}


@pytest.fixture
def verifications_rapides(monkeypatch):
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)  # un texte absent : inutile de l'attendre longtemps


def test_un_texte_invente_puis_les_vraies_preuves_donnent_un_reussi(pw_page, demo_url, tmp_path, verifications_rapides):
    memoire = Memory(tmp_path / "memoire")
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [DEVINE, *COMPLET, PASS], memory=memoire)
    assert run.status == "PASS"
    assert run.summary == ("Tout est bon Une vérification qui ne porte sur aucun résultat attendu a échoué (étape 2) : "
                           "elle ne compte pas dans le verdict.")
    assert [ligne.etat for ligne in couverture.du_run(run)] == [couverture.VERIFIE] * 3
    # La mémoire ne garde pas la vérification inutile : le rejeu ne la refera pas
    assert run.memory_saved is True
    gardees = [entree["args"].get("text") for entree in memoire.load(run.case)["steps"]]
    assert "Bienvenue dans la boutique" not in gardees and "Boutique Démo" in gardees


# --- Ce que lisent le testeur, le développeur et le PO ----------------------------------------------------------


def rate(pw_page, demo_url, dossier):
    """Un vrai échec, précédé d'une vérification sur un texte que l'IA a inventé : étape 2, le texte inventé ; étape 6,
    le champ de l'identifiant n'est pas vide, contrairement au résultat attendu 3."""
    run = jouer(pw_page, demo_url, dossier, VRAIS, [
        DEVINE, *COMPLET[:2], SAISIE, {"action": "check_value", "target": "#user-name", "args": {"value": "", "resultat": 3}},
        {"action": "finish", "args": {"status": "FAIL", "summary": "Le champ garde l'ancien identifiant"}}])
    assert run.status == "FAIL" and [s.number for s in run.steps if s.result.check is False] == [2, 6]
    return run


def test_les_rapports_parlent_de_l_echec_qui_compte(pw_page, demo_url, tmp_path, verifications_rapides):
    """Le premier échec de la liste était le texte inventé : la fiche d'anomalie, la voix, Batrang et le point pour le PO
    en faisaient le titre, et montraient sa capture."""
    from agent import batrang
    from agent.anomalie import _contenu, build_diagnosis_request
    from agent.report import build_report
    from agent.report_html import build_report_html
    from agent.resultat import summary
    from alfred import narration, stabilite

    run = rate(pw_page, demo_url, tmp_path)
    invente, vrai = run.steps[1].result.detail, run.steps[5].result.detail
    assert "Bienvenue dans la boutique" in invente and "Bienvenue" not in vrai
    assert [step.number for step in couverture.echecs(run)] == [6] and couverture.sans_effet(run) == {2}
    fiche = _contenu(run, None)
    assert fiche["titre"] == vrai and fiche["obtenu"][0] == vrai and invente not in fiche["obtenu"]
    assert fiche["capture"] == (6, run.steps[5].screenshot)
    faits = build_diagnosis_request(run)
    assert f"## Vérifications en échec\n- {vrai}\n\n" in faits  # l'IA qui rédige le diagnostic ne part pas du texte inventé
    assert "autre vérification" not in narration._finding(run) and "Bienvenue" not in narration._finding(run)
    assert batrang.classer(run)[1] == vrai and stabilite.passage(run)["lieu"] == vrai[:160]
    donnees = summary(run)
    assert donnees["verifications_echouees"] == [vrai]
    assert [etape["resultat"] for etape in donnees["etapes"]] == ["ok", "sans_effet", "verifie", "verifie", "ok", "echec"]
    # Les rapports montrent toujours l'étape, sans la présenter comme un échec
    rapport = build_report(run)
    assert f"- ➖ {invente} (ne compte pas dans le verdict)" in rapport and f"- ❌ {vrai}" in rapport
    assert "| ➖ ne compte pas |" in rapport
    page = build_report_html(run)
    assert "2 sur 3" in page and "Ne compte pas" in page  # deux vérifications réussies sur les trois qui comptent


def test_le_po_voit_la_capture_de_l_echec_qui_compte(pw_page, demo_url, tmp_path, verifications_rapides):
    from types import SimpleNamespace

    from agent.point_po import preuve
    from agent.resultat import write_result

    run = rate(pw_page, demo_url, tmp_path)
    write_result(run)
    montree = preuve(run.out_dir.parent, SimpleNamespace(dossier=run.out_dir.name))
    assert montree.numero == 6 and montree.capture.endswith("etape-06.png")


def test_un_reussi_n_annonce_aucune_verification_en_echec(pw_page, demo_url, tmp_path, verifications_rapides):
    """Alfred lit « Réussi, 3 vérifications réussies, 1 en échec » : de quoi douter du verdict pour un texte inventé."""
    from agent.resultat import summary

    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [DEVINE, *COMPLET, PASS])
    assert run.status == "PASS" and couverture.echecs(run) == [] and summary(run)["verifications_echouees"] == []


def test_alfred_annonce_reussi_sans_compter_le_texte_invente(alfred, demo_url, verifications_rapides):
    """Sous le verdict, la page écrit « 3 vérifications réussies », et n'ajoute pas « 1 en échec »."""
    (alfred.cases_dir / "CT-84_invente.md").write_text(VRAIS.replace("CT-72", "CT-84").format(url=demo_url), encoding="utf-8")
    (alfred.cases_dir / "scenario_CT-84.json").write_text(json.dumps([DEVINE, *COMPLET, PASS]), encoding="utf-8")
    status, mission = request(alfred, "POST", "/api/missions", {"case": "CT-84_invente.md", "provider": "scripted"})
    assert status == 201, mission
    fin = read_events(alfred, mission["id"])[-1]
    assert (fin["status"], fin["checks_ok"], fin["checks_failed"]) == ("PASS", 3, 0)


def test_la_stabilite_dit_ou_le_test_casse_vraiment(pw_page, demo_url, tmp_path, verifications_rapides):
    """Un test joué plusieurs fois : « là où ça casse » est la vérification qui compte, même suivie d'un texte inventé."""
    from alfred import stabilite

    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [
        SAISIE, {"action": "check_value", "target": "#user-name", "args": {"value": "", "resultat": 3}}, DEVINE,
        {"action": "finish", "args": {"status": "FAIL", "summary": "Le champ garde l'ancien identifiant"}}])
    assert [s.number for s in run.steps if s.result.check is False] == [3, 4]
    assert stabilite.passage(run)["lieu"] == run.steps[2].result.detail[:160]


def test_un_cas_sans_resultats_attendus_garde_tous_ses_echecs(pw_page, demo_url, tmp_path, verifications_rapides):
    sans = "# CT-83 Sans résultats\nURL : {url}/index.html\n\n## Étapes\n1. Ouvrir la page de connexion\n"
    run = jouer(pw_page, demo_url, tmp_path, sans, [DEVINE, PASS])
    assert run.status == "FAIL" and [step.number for step in couverture.echecs(run)] == [2] and couverture.sans_effet(run) == set()


def test_les_tests_generes_ne_rejouent_pas_la_verification_qui_ne_comptait_pas(pw_page, demo_url, tmp_path,
                                                                                verifications_rapides):
    """Le test est réussi : le script pytest, le test Robot et le scénario Gherkin qu'Alfred en tire doivent réussir
    aussi. Ils ne reprennent donc pas le texte inventé, qui n'est pas dans la page."""
    from agent.codegen import generate_script
    from agent.codegen_gherkin import generate_bdd_robot, generate_feature
    from agent.codegen_robot import generate_robot

    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [DEVINE, *COMPLET, PASS])
    assert run.status == "PASS"
    for fichier in (generate_script(run), generate_robot(run), generate_feature(run), generate_bdd_robot(run)):
        assert "Bienvenue dans la boutique" not in fichier and "Boutique Démo" in fichier
    # Un test en échec garde la vérification qui le fait échouer, et elle seule : sans quoi le test généré tomberait sur
    # le texte inventé, même une fois le défaut corrigé
    script = generate_script(rate(pw_page, demo_url, tmp_path / "bis"))
    assert "to_have_value('')" in script and "Bienvenue dans la boutique" not in script


def test_apres_un_texte_invente_un_reussi_doit_encore_tout_prouver(pw_page, demo_url, tmp_path, verifications_rapides):
    """Avant, l'échec du texte inventé donnait « Échec » tout de suite. Maintenant il ne compte pas, et le « Réussi »
    conclu trop tôt est refusé comme les autres."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [DEVINE, COMPLET[0], *INSISTE])
    assert run.status == "BLOQUE" and run.summary.startswith("Résultats attendus non vérifiés : 2 (")
    assert sum(1 for step in run.steps if step.action is not None and step.action.name == "finish") == MAX_REFUS_DE_CONCLURE


def test_un_echec_conclu_alors_que_tout_est_prouve_est_refuse_et_le_modele_se_reprend(pw_page, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [*COMPLET, ECHEC, PASS])
    assert (run.status, run.summary) == ("PASS", "Tout est bon")
    refus = next(step for step in run.steps if step.action is not None and step.action.name == "finish")
    assert refus.result.ok is False and refus.result.detail == (
        "Conclusion FAIL refusée : chaque résultat attendu est prouvé, et aucune de leurs vérifications n'a échoué.")
    assert refus.result.conseil == (
        "Si un résultat attendu n'est pas obtenu, refais sa vérification : elle échouera, et l'échec sera prouvé. "
        "Sinon, conclus PASS.")
    assert run.model_calls == 5


def test_le_modele_insiste_sur_un_echec_que_rien_ne_prouve(pw_page, demo_url, tmp_path):
    memoire = Memory(tmp_path / "memoire")
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [*COMPLET, *[ECHEC] * (MAX_REFUS_DE_CONCLURE + 1)], memory=memoire)
    assert run.status == "BLOQUE"
    assert run.summary == (
        "Test non concluant : l'IA conclut à un échec, alors que chaque résultat attendu est prouvé et qu'aucune de leurs "
        "vérifications n'a échoué. À trancher par le testeur. Ce que dit l'IA : Le ticket a été créé sans titre")
    assert run.memory_saved is False
    assert sum(1 for step in run.steps if step.action is not None and step.action.name == "finish") == MAX_REFUS_DE_CONCLURE


def test_ce_qu_alfred_propose_quand_l_ia_voit_un_echec_que_rien_ne_prouve(pw_page, demo_url, tmp_path):
    """« Sans cause que le programme reconnaisse » serait faux : la cause est connue, et c'est au testeur de trancher."""
    from agent.solutions import proposer

    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [*COMPLET, *[ECHEC] * (MAX_REFUS_DE_CONCLURE + 1)])
    run.provider = "gemini"
    constat = "L'IA dit avoir vu un problème que le cas ne vérifie pas."
    trancher, second_avis = proposer(run, moteurs=["gemini", "claude"])
    assert (trancher.code, trancher.constat, trancher.applicable) == ("a_trancher", constat, False)
    assert trancher.proposition == ("Regarder la dernière capture du rapport. Si l'IA a raison, ajouter au cas le résultat attendu "
                                    "qui manque, puis relancer : l'échec sera alors prouvé.")
    assert (second_avis.proposition, second_avis.relance) == ("Relancer avec Claude pour avoir un second avis.", {"provider": "claude"})
    # Sans second moteur, la même relance ; et une solution déjà essayée n'est pas proposée deux fois
    assert [(s.code, s.relance) for s in proposer(run, moteurs=["gemini"])] == [("a_trancher", None), ("relancer", {})]
    assert [s.code for s in proposer(run, moteurs=["gemini", "claude"], deja=["autre_moteur", "relancer"])] == ["a_trancher"]


def test_un_echec_prouve_apres_le_refus_est_accepte(pw_page, demo_url, tmp_path):
    """Après le refus, le modèle refait la vérification du résultat qui, selon lui, n'est pas obtenu. Si elle échoue,
    l'échec est prouvé : le champ de l'identifiant, vide tout à l'heure, ne l'est plus."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [
        *COMPLET, ECHEC, SAISIE, {"action": "check_value", "target": "#user-name", "args": {"value": "", "resultat": 3}}, ECHEC])
    assert (run.status, run.summary) == ("FAIL", "Le ticket a été créé sans titre")
    assert [ligne.etat for ligne in couverture.du_run(run)] == [couverture.VERIFIE, couverture.VERIFIE, couverture.EN_ECHEC]


DEUX = """# CT-81 Un texte attendu, un texte interdit
URL : {url}/index.html

## Étapes
1. Ouvrir la page de connexion

## Résultats attendus
- Le message « Commande confirmée » ne s'affiche pas
- Le titre « Boutique Démo » s'affiche
"""


def test_chercher_un_texte_dont_le_cas_attend_l_absence(pw_page, demo_url, tmp_path, verifications_rapides):
    """Le cas attend que « Commande confirmée » ne s'affiche pas. Le modèle le cherche, ne le trouve pas, et rattache cet
    « échec » au résultat 1 : avant, c'était un « Échec » ; c'est le contraire, le résultat va dans le sens du cas."""
    run = jouer(pw_page, demo_url, tmp_path, DEUX, [
        {"action": "check_text", "args": {"text": "Commande confirmée", "resultat": 1}},
        {"action": "check_text", "args": {"text": "Commande confirmée", "absent": True}},
        {"action": "check_text", "args": {"text": "Boutique Démo"}}, PASS])
    assert run.status == "PASS"
    cherche = next(step for step in run.steps if step.action is not None and step.action.name == "check_text")
    assert cherche.result.check is False and cherche.result.detail.endswith(
        "Cette vérification a échoué, mais elle ne dit rien du résultat 1 : le cas attend l'absence de « Commande confirmée », "
        "et ne pas le trouver va dans son sens.")
    assert cherche.result.conseil == "Pour le prouver, ajoute \"absent\": true."


ACCUEIL = """# CT-82 Une ligne qui ne cite rien
URL : {url}/index.html

## Étapes
1. Saisir « alfred » dans le champ Identifiant

## Résultats attendus
- Un message d'accueil s'affiche
"""


def test_un_texte_devine_pour_une_ligne_qui_ne_cite_rien(pw_page, demo_url, tmp_path, verifications_rapides):
    """Le cas de la recette : « un message s'affiche », le modèle devine lequel, ne le trouve pas. Il lit pourquoi cela
    ne prouve rien, vérifie un texte que la page affiche vraiment, et conclut."""
    run = jouer(pw_page, demo_url, tmp_path, ACCUEIL, [
        SAISIE, {"action": "check_text", "args": {"text": "Bienvenue sur la boutique", "resultat": 1}},
        {"action": "check_text", "args": {"text": "Site local", "resultat": 1}}, PASS])
    assert run.status == "PASS"
    devine = next(step for step in run.steps if step.action is not None and step.action.name == "check_text")
    assert devine.result.check is False and devine.result.detail.endswith(
        "Cette vérification a échoué, mais elle ne dit rien du résultat 1 : le cas ne cite pas ce texte, et ne pas le "
        "trouver ne prouve rien.")
    # Le rapport dit la même chose que le verdict : le résultat est prouvé, pas « en échec » à cause du texte deviné
    assert [ligne.etat for ligne in couverture.du_run(run)] == [couverture.VERIFIE]
    # Le modèle lit où en est chaque résultat : celui-ci n'est pas « en échec »
    message = build_user_message(run.case, run.steps[:3], browser.observe(pw_page))
    assert "1. [à prouver] Un message d'accueil s'affiche" in message


def test_un_texte_du_cas_qui_manque_reste_un_echec_meme_sur_une_ligne_qui_ne_cite_rien(pw_page, demo_url, tmp_path,
                                                                                    verifications_rapides):
    """« alfred » vient de l'étape 1 : le modèle ne l'a pas deviné. Ne pas le trouver dans la page est un vrai constat."""
    run = jouer(pw_page, demo_url, tmp_path, ACCUEIL, [
        SAISIE, {"action": "check_text", "args": {"text": "Bonjour alfred", "resultat": 1}},
        {"action": "finish", "args": {"status": "FAIL", "summary": "Aucun message d'accueil"}}])
    assert (run.status, run.summary) == ("FAIL", "Aucun message d'accueil")
    assert [ligne.etat for ligne in couverture.du_run(run)] == [couverture.EN_ECHEC]


def test_la_consigne_dit_quand_conclure_un_echec():
    from agent.prompts import SYSTEM_PROMPT
    assert "FAIL si la vérification d'un résultat attendu a échoué" in SYSTEM_PROMPT
    assert "FAIL si une vérification a échoué" not in SYSTEM_PROMPT


def test_parse_test_case_garde_les_resultats(demo_url):
    """Garde-fou de ce fichier : les cas d'essai ont bien les résultats attendus que les tests supposent."""
    assert len(parse_test_case(DEUX.format(url=demo_url)).attendus) == 2
    assert len(parse_test_case(ACCUEIL.format(url=demo_url)).attendus) == 1
