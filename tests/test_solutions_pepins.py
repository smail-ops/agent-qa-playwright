"""Solutions en cas de pépin : Alfred dit ce qui a coincé et propose quoi faire.

Demandé le 25/12/2026 : « ce que je veux surtout c'est qu'il propose une résolution des problèmes en cas de pépin ».
Jusque-là, un test bloqué affichait son résumé et l'avis de l'IA ; le conseil restait dans la fiche d'anomalie, et
c'était au testeur de trouver le réglage à changer. Les pépins connus sont reconnus par le programme, sans appel à
l'IA. Alfred propose : c'est le clic du testeur qui applique, une fois, et le rapport en garde la trace.
"""

import email.message
import io
import json
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import FauxGemini, alfred, read_events, request  # noqa: F401  (alfred : le serveur des tests)
from test_industrialisation import in_thread
from test_oracle import DIAGNOSTIC as DIAGNOSTIC_IMAGES
from test_oracle import Pilote, boutique, commande, fin, regard

from agent import bornes, oracle, providers, report, report_html, solutions
from agent.actions import Action
from agent.bornes import Bornes
from agent.browser import ActionResult
from agent.coffre import Coffre
from agent.execution import run_case
from agent.providers import ProviderError
from agent.runner import RunResult, Step
from agent.solutions import Solution, proposer
from agent.testcase import parse_test_case
from alfred import missions as alfred_missions
from alfred import narration
from alfred import server as alfred_server

CAS = ("# CT-07 Paiement\nURL : https://boutique.test/panier\n\n## Étapes\n1. Payer la commande\n\n"
       "## Résultats attendus\n- Le message « Commande confirmée » s'affiche\n")


CLIC = Action("click", {"ref": 12}, "Cliquer sur « Payer »")


def etape(detail, ok=False, check=None, numero=2, action=CLIC):
    return Step(numero, action, ActionResult(ok, detail, check=check))


def bilan(resume="", statut="BLOQUE", interruption=None, etapes=(), diagnostic=None, moteur="gemini", panne=None, texte=CAS,
          rejouees=0, **reglages):
    """Le bilan d'un test, tel que l'agent le rend : assez pour que le programme reconnaisse le pépin."""
    run = RunResult(parse_test_case(texte), moteur, "modèle-de-test", statut, resume, list(etapes),
                    datetime(2026, 12, 25, 12, 0), 12.0, Path("rapports/essai"))
    run.interruption, run.diagnosis, run.panne, run.memory_replayed = interruption, diagnostic, panne, rejouees
    run.reglages = {"max_steps": 20, "pause_s": 0.0, "headed": False, "use_memory": True, "oracle": True, **reglages}
    return run


def codes(trouvees):
    return [solution.code for solution in trouvees]


# --- Rien à proposer ------------------------------------------------------------------------------


def test_test_reussi_ou_arrete_par_le_testeur_rien_a_proposer():
    assert proposer(bilan("Tout est conforme.", statut="PASS")) == []
    croise = [etape(Bornes({"boutique.test"}).refus(Action("goto", {"url": "https://pub.test/"}, "Ouvrir"), "https://boutique.test/")),
              etape(oracle.INTERDIT, numero=3)]
    assert proposer(bilan("Tout est conforme.", statut="PASS", etapes=croise, diagnostic=DIAGNOSTIC)) == []  # réussi quand même
    assert proposer(bilan("Mission arrêtée à la demande de l'utilisateur.", interruption="arret")) == []


# --- La limite d'actions --------------------------------------------------------------------------


def test_limite_d_actions_relancer_avec_le_double():
    (solution,) = proposer(bilan("Nombre maximal d'actions atteint (20)."))
    assert solution == Solution("plus_d_actions", "Le test s'est arrêté à la limite de 20 actions, sans avoir conclu.",
                                "Relancer avec 40 actions.", {"max_steps": 40})
    assert solution.applicable and solution.source == "programme"


def test_limite_d_actions_le_double_a_un_plafond():
    (solution,) = proposer(bilan("Nombre maximal d'actions atteint (60)."))
    assert solution.relance == {"max_steps": solutions.MAX_ACTIONS} and solution.proposition == "Relancer avec 80 actions."
    assert solutions.MAX_ACTIONS == 80
    (plafond,) = proposer(bilan("Nombre maximal d'actions atteint (80)."))
    assert plafond.code == "cas_trop_long" and not plafond.applicable


def test_limite_d_actions_deja_doublee_alfred_ne_double_pas_deux_fois():
    (solution,) = proposer(bilan("Nombre maximal d'actions atteint (40)."), deja=["plus_d_actions"])
    assert solution == Solution(
        "cas_trop_long", "Même avec 40 actions, le test ne conclut pas.",
        "Regarder les dernières étapes du rapport : si l'agent répète la même action, préciser cette étape dans le cas ; "
        "sinon, découper le cas en deux.")
    assert not solution.applicable  # rien à appliquer : c'est au testeur de revoir le cas


def test_un_echec_ne_se_regle_pas_avec_plus_d_actions():
    """Une vérification a échoué : relancer avec plus d'actions redonnerait le même échec."""
    run = bilan("Au moins une vérification a échoué. Nombre maximal d'actions atteint (20).", statut="FAIL",
                etapes=[etape("Texte « Commande confirmée » absent de la page", ok=True, check=False)])
    assert proposer(run) == []


# --- Le modèle n'a pas répondu --------------------------------------------------------------------


def test_quota_du_jour_relancer_avec_l_autre_moteur_s_il_a_une_cle():
    run = bilan("Le modèle n'a pas pu répondre : quota du jour épuisé.", interruption="quota_jour")
    (solution,) = proposer(run, moteurs=["gemini", "claude"])
    assert solution == Solution("autre_moteur", "Le quota de Gemini est épuisé : attendre quelques minutes ne suffira pas.",
                                "Relancer avec Claude.", {"provider": "claude"})
    (seul,) = proposer(run, moteurs=["gemini"])
    assert seul.code == "quota_jour" and not seul.applicable and seul.constat == solution.constat
    assert seul.proposition == "Choisir un autre modèle dans les réglages, ou reprendre demain."
    (deja,) = proposer(run, moteurs=["gemini", "claude"], deja=["autre_moteur"])
    assert deja.code == "quota_jour"  # l'autre moteur a déjà été essayé dans cette suite de relances


def test_quota_du_jour_de_claude_l_autre_moteur_est_gemini():
    run = bilan("Le modèle n'a pas pu répondre : quota.", interruption="quota_jour", moteur="claude")
    (solution,) = proposer(run, moteurs=["gemini", "claude"])
    assert solution.relance == {"provider": "gemini"} and solution.proposition == "Relancer avec Gemini."
    assert solution.constat.startswith("Le quota de Claude est épuisé")


def test_quota_par_minute_relancer_une_seule_fois():
    run = bilan("Le modèle n'a pas pu répondre : quota par minute.", interruption="quota")
    (solution,) = proposer(run, moteurs=["gemini", "claude"])
    assert solution == Solution("relancer", "Le quota par minute de Gemini est resté dépassé, malgré les pauses.",
                                "Relancer : si le quota le demande encore, l'agent patientera.", {})
    assert narration.proposal_speech([solution]) == "Je propose : relancer."  # le bouton relance tout de suite
    assert solution.applicable  # un dictionnaire vide : relancer tel quel
    (ensuite,) = proposer(run, deja=["relancer"])
    assert ensuite.code == "patienter" and not ensuite.applicable
    assert ensuite.proposition == "Attendre quelques minutes avant de relancer, ou choisir un autre modèle dans les réglages."


def test_modele_qui_decline_un_autre_peut_repondre():
    run = bilan("Le modèle n'a pas pu répondre : demande déclinée.", interruption="refus", moteur="claude")
    (solution,) = proposer(run, moteurs=["claude", "gemini"])
    assert solution == Solution("autre_moteur", "Claude a décliné la demande (filtre de sécurité) : il la déclinerait encore.",
                                "Relancer avec Gemini.", {"provider": "gemini"})
    (seul,) = proposer(run, moteurs=["claude"])
    assert seul.code == "autre_modele" and seul.proposition == "Choisir un autre modèle dans les réglages, puis relancer."


@pytest.mark.parametrize("panne, constat", [
    ("reseau", "La connexion avec Gemini a été coupée."),
    ("delai", "Gemini a mis trop de temps à répondre."),
    ("surcharge", "Le service de Gemini est surchargé."),
    (None, "Gemini n'a pas pu répondre."),
    ("autre", "Gemini n'a pas pu répondre."),
])
def test_modele_muet_relancer(panne, constat):
    run = bilan("Le modèle n'a pas pu répondre : …", interruption="modele", panne=panne)
    assert proposer(run)[0] == Solution("relancer", constat, "Relancer.", {})


def test_reseau_coupe_la_relance_n_a_pas_suffi():
    run = bilan("Le modèle n'a pas pu répondre : …", interruption="modele", panne="reseau")
    assert codes(proposer(run, moteurs=["gemini", "claude"])) == ["relancer"]  # le réseau manquerait aussi à l'autre moteur
    (ensuite,) = proposer(run, moteurs=["gemini", "claude"], deja=["relancer"])
    assert ensuite == Solution("connexion", "La connexion avec Gemini a été coupée.",
                               "Vérifier la connexion (Wi-Fi, partage de connexion, VPN) avant de relancer.")


def test_service_surcharge_l_autre_moteur_est_propose_aussi():
    run = bilan("Le modèle n'a pas pu répondre : …", interruption="modele", panne="surcharge")
    relancer, autre = proposer(run, moteurs=["gemini", "claude"])
    assert relancer.code == "relancer" and autre.code == "autre_moteur" and autre.relance == {"provider": "claude"}
    assert autre.constat == relancer.constat  # le même pépin, deux façons d'en sortir
    plus_tard, encore = proposer(run, moteurs=["gemini", "claude"], deja=["relancer"])
    assert plus_tard == Solution("plus_tard", "Le service de Gemini est surchargé.",
                                 "Relancer plus tard, ou choisir un autre modèle dans les réglages.")
    assert encore.code == "autre_moteur"
    assert codes(proposer(run, moteurs=["gemini", "claude"], deja=["relancer", "autre_moteur"])) == ["plus_tard"]


def test_cle_refusee_credit_epuise_modele_inconnu():
    cle, autre = proposer(bilan("Le modèle n'a pas pu répondre : Erreur API 401", interruption="modele", panne="cle"),
                          moteurs=["gemini", "claude"])
    assert cle == Solution("cle", "Gemini refuse la clé d'API.",
                           "Vérifier la ligne GEMINI_API_KEY du fichier .env, puis relancer Alfred.")
    assert autre.code == "autre_moteur"
    (claude,) = proposer(bilan("…", interruption="modele", panne="cle", moteur="claude"))
    assert "ANTHROPIC_API_KEY" in claude.proposition
    (credit,) = proposer(bilan("…", interruption="modele", panne="credit", moteur="claude"))
    assert credit == Solution("credit", "Le crédit du compte Claude est épuisé.", "Recharger le compte, ou choisir un autre moteur.")
    (inconnu,) = proposer(bilan("…", interruption="modele", panne="modele_inconnu"))
    assert inconnu == Solution("autre_modele", "Gemini ne connaît pas le modèle « modèle-de-test ».",
                               "Choisir un autre modèle dans les réglages, puis relancer.")


# --- Des actions qui échouent de suite ------------------------------------------------------------


ERREURS = [etape("Élément 12 introuvable", numero=3),  # trois actions différentes, qui échouent l'une après l'autre
           etape("Élément 14 introuvable", numero=4, action=Action("fill", {"ref": 14, "value": "4242"}, "Saisir la carte")),
           etape("Le clic n'a pas abouti : un autre élément recouvre le bouton « Payer »", numero=5,
                 action=Action("click", {"ref": 15}, "Cliquer sur « Payer »"))]
# Vu le 25/12/2026 sur CT-41 : le modèle a demandé trois fois la même sélection, qui échouait trois fois de la même façon.
# Un autre modèle a réussi le cas à la relance.
TRI = Action("select", {"ref": 14, "value": "Price (Low - High)"}, "Trier par prix croissant")
REPETEES = [etape("Erreur Playwright : Locator.select_option: Timeout 5000ms exceeded.", numero=numero, action=TRI) for numero in (2, 3, 4)]


def test_erreurs_de_suite_une_pause_ou_la_fenetre():
    pause, fenetre = proposer(bilan("3 erreurs de suite : l'agent s'arrête.", etapes=ERREURS))
    constat = ("3 actions de suite ont échoué. Dernière erreur : Le clic n'a pas abouti : un autre élément recouvre le "
               "bouton « Payer »")
    assert pause == Solution("avec_pause", constat, "Relancer avec une pause de 2 secondes entre les actions : la page a "
                             "peut-être besoin de temps.", {"pause_s": 2.0})
    assert fenetre == Solution("a_l_ecran", constat, "Relancer en montrant la fenêtre du navigateur, pour voir où l'agent bute.",
                               {"headed": True})


def test_erreurs_de_suite_seulement_ce_qui_change_quelque_chose():
    resume = "3 erreurs de suite : l'agent s'arrête."
    assert codes(proposer(bilan(resume, etapes=ERREURS, pause_s=2.0))) == ["a_l_ecran"]  # la pause y est déjà
    assert codes(proposer(bilan(resume, etapes=ERREURS, headed=True))) == ["avec_pause"]  # la fenêtre est déjà montrée
    assert codes(proposer(bilan(resume, etapes=ERREURS), deja=["avec_pause"])) == ["a_l_ecran"]
    (reste,) = proposer(bilan(resume, etapes=ERREURS, pause_s=2.0, headed=True))
    assert reste.code == "revoir_le_cas" and not reste.applicable
    # Le parcours venait de la mémoire : c'est peut-être lui qui ne correspond plus à la page
    memoire = proposer(bilan(resume, etapes=ERREURS, rejouees=4))
    assert codes(memoire) == ["sans_memoire", "avec_pause", "a_l_ecran"] and memoire[0].relance == {"use_memory": False}
    assert memoire[0].proposition == ("Relancer sans la mémoire : le parcours enregistré ne correspond peut-être plus à la page.")
    assert codes(proposer(bilan(resume, etapes=ERREURS, rejouees=4, use_memory=False))) == ["avec_pause", "a_l_ecran"]


def test_meme_action_repetee_un_autre_modele_d_abord():
    run = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=REPETEES)
    constat = ("L'agent a répété 3 fois la même action, qui échoue. Dernière erreur : Erreur Playwright : "
               "Locator.select_option: Timeout 5000ms exceeded.")
    autre, pause, fenetre = proposer(run, moteurs=["gemini", "claude"])
    assert autre == Solution("autre_moteur", constat, "Relancer avec Claude : un autre modèle peut s'y prendre autrement.",
                             {"provider": "claude"})
    assert (pause.code, fenetre.code) == ("avec_pause", "a_l_ecran") and pause.constat == fenetre.constat == constat
    # Pas d'autre moteur avec une clé, ou déjà essayé : changer de modèle reste à faire à la main, après le reste
    for trouvees in (proposer(run, moteurs=["gemini"]), proposer(run, moteurs=["gemini", "claude"], deja=["autre_moteur"])):
        assert codes(trouvees) == ["avec_pause", "a_l_ecran", "autre_modele"]
        assert trouvees[-1] == Solution("autre_modele", constat, "Choisir un autre modèle dans les réglages, puis relancer : "
                                        "celui-ci répète la même action.")
    # Une seule erreur (agent réglé pour s'arrêter à la première) : rien n'a été répété
    seule = proposer(bilan("1 erreurs de suite : l'agent s'arrête.", etapes=REPETEES[:1]), moteurs=["gemini", "claude"])
    assert seule[0].constat.startswith("1 actions de suite ont échoué.") and codes(seule) == ["avec_pause", "a_l_ecran", "autre_moteur"]
    # La même action, mais pas les mêmes arguments : ce n'est pas une répétition
    varie = [etape("Délai dépassé", numero=n, action=Action("select", {"ref": n, "value": "x"}, "Trier")) for n in (2, 3, 4)]
    assert proposer(bilan("3 erreurs de suite : l'agent s'arrête.", etapes=varie))[0].constat.startswith("3 actions de suite ont échoué.")


def test_actions_differentes_l_autre_moteur_en_dernier():
    run = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=ERREURS)
    pause, fenetre, autre = proposer(run, moteurs=["gemini", "claude"])
    assert (pause.code, fenetre.code, autre.code) == ("avec_pause", "a_l_ecran", "autre_moteur")
    assert autre.proposition == "Relancer avec Claude : un autre modèle peut s'y prendre autrement." and autre.constat == pause.constat
    assert codes(proposer(run, moteurs=["gemini", "claude"], deja=["autre_moteur"])) == ["avec_pause", "a_l_ecran"]
    assert codes(proposer(run, moteurs=["gemini"])) == ["avec_pause", "a_l_ecran"]  # rien de plus à la main : pas de répétition


def test_erreur_trop_longue_coupee_dans_le_constat():
    longue = [etape("x", numero=3), etape("y", numero=4, action=TRI), etape("Délai dépassé : " + "locator.click " * 40, numero=5)]
    constat = proposer(bilan("3 erreurs de suite : l'agent s'arrête.", etapes=longue))[0].constat
    assert len(constat) <= 220 and constat.endswith("…")


def test_reponses_illisibles_changer_de_modele():
    illisibles = [etape("Réponse illisible : JSON attendu", numero=numero, action=None) for numero in (3, 4, 5)]
    run = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=illisibles)
    (seul,) = proposer(run)
    assert seul == Solution("autre_modele", "Le modèle a répondu 3 fois de suite dans une forme illisible.",
                            "Choisir un autre modèle dans les réglages, puis relancer.")
    assert codes(proposer(run, moteurs=["gemini", "claude"])) == ["autre_moteur"]
    # Une action ratée plus tôt dans le test ne compte pas : ce sont les trois dernières erreurs qui disent le pépin
    avant = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=[etape("Élément 12 introuvable", numero=2)] + illisibles)
    assert codes(proposer(avant)) == ["autre_modele"]
    # Deux réponses illisibles et un clic raté : ce n'est pas le modèle seul qui est en cause
    melange = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=illisibles[:2] + [etape("Élément 12 introuvable", numero=5)])
    assert codes(proposer(melange)) == ["avec_pause", "a_l_ecran"]


# --- Oracle ---------------------------------------------------------------------------------------


def test_oracle_interdit_relancer_avec_oracle():
    run = bilan("Je ne peux pas vérifier les images.", etapes=[etape(oracle.INTERDIT)], oracle=False)
    (solution,) = proposer(run)
    assert solution == Solution(
        "avec_oracle", "Un résultat de ce cas se vérifie à l'œil, et Oracle était interdit pour ce test.",
        "Relancer avec Oracle : une capture d'écran partira à l'IA à chaque vérification visuelle, données personnelles cachées.",
        {"oracle": True})
    assert proposer(run, deja=["avec_oracle"]) == []


def test_oracle_a_trop_regarde_decouper_le_cas():
    (solution,) = proposer(bilan("Je ne peux plus vérifier.", etapes=[etape(oracle.LIMITE)]))
    assert solution == Solution("oracle_limite", f"Oracle a regardé l'écran {oracle.MAX_REGARDS} fois, la limite pour un test.",
                                f"Découper le cas : au plus {oracle.MAX_REGARDS} vérifications visuelles par test.")


# --- Hors du terrain du cas -----------------------------------------------------------------------


def refus(action, lieu, sites=("boutique.test",)):
    """Le vrai message de refus du programme (bornes.py), pour suivre sa formulation."""
    return Bornes(set(sites)).refus(action, lieu)


def test_saisie_refusee_la_ligne_a_ajouter_au_cas():
    detail = refus(Action("fill", {"ref": 3, "value": "4242"}, "Saisir la carte"), "https://payer.banque.test/carte?id=7")
    (solution,) = proposer(bilan("Je ne peux pas saisir la carte.", etapes=[etape(detail)]))
    assert solution == Solution(
        "ajouter_site", "L'agent s'est arrêté à la porte de payer.banque.test : ce site n'est pas écrit dans le cas.",
        "Si le test passe bien par ce site (connexion d'entreprise, paiement), ajouter cette ligne au cas, puis relancer. "
        "Sinon, ne rien ajouter : c'est la page qui l'y envoyait.",
        None, "Le test passe aussi par https://payer.banque.test")
    assert not solution.applicable  # élargir le terrain reste un geste du testeur : pas de bouton
    # La ligne proposée fait bien entrer le site dans le terrain du cas, et lui seul
    avant, apres = Bornes.du_cas(parse_test_case(CAS)), Bornes.du_cas(parse_test_case(CAS + "\n" + solution.a_copier + "\n"))
    assert apres.sites - avant.sites == {"payer.banque.test"}


def test_adresse_refusee_et_site_local():
    ailleurs = refus(Action("goto", {"url": "https://www.ailleurs.test/promo?x=1"}, "Ouvrir"), "https://boutique.test/")
    local = refus(Action("press", {"key": "Enter"}, "Valider"), "http://127.0.0.1:8123/login")
    premier, second = proposer(bilan("Bloqué.", etapes=[etape(ailleurs, numero=2), etape(local, numero=3), etape(local, numero=4)]))
    assert premier.a_copier == "Le test passe aussi par https://ailleurs.test"
    assert second.a_copier == "Le test passe aussi par http://127.0.0.1:8123"  # un port : une adresse locale, en http
    assert "127.0.0.1:8123" in second.constat
    for solution in (premier, second):
        site = solution.a_copier.rsplit(" ", 1)[1]
        assert Bornes.du_cas(parse_test_case(CAS + "\n" + solution.a_copier)).refus(
            Action("fill", {"ref": 1, "value": "x"}, "Saisir"), site + "/page") is None


def test_sites_refuses_trois_au_plus_et_jamais_un_fichier():
    portes = [etape(refus(Action("goto", {"url": f"https://site{n}.test/"}, "Ouvrir"), "https://boutique.test/"), numero=n)
              for n in (2, 3, 4, 5)]
    assert [s.a_copier for s in proposer(bilan("Bloqué.", etapes=portes))] == [
        f"Le test passe aussi par https://site{n}.test" for n in (2, 3, 4)]
    # Un fichier de l'ordinateur ou un script n'est pas un site : aucune ligne à ajouter au cas ne l'ouvrirait
    for adresse in ("file:///C:/Users/x/secrets.txt", "javascript:alert(1)", "chrome://settings"):
        detail = refus(Action("goto", {"url": adresse}, "Ouvrir"), "https://boutique.test/")
        assert detail.startswith("Adresse refusée : ") and bornes.site_refuse(detail) is None
        assert codes(proposer(bilan("Bloqué.", etapes=[etape(detail)], headed=True))) == []
    assert bornes.site_refuse("Texte « Adresse refusée » absent de la page") is None and bornes.site_refuse("") is None


def test_un_refus_explique_aussi_un_echec():
    detail = refus(Action("fill", {"ref": 3, "value": "4242"}, "Saisir la carte"), "https://payer.banque.test/carte")
    run = bilan("Au moins une vérification a échoué.", statut="FAIL",
                etapes=[etape(detail), etape("Texte « Commande confirmée » absent", ok=True, check=False, numero=3)])
    assert codes(proposer(run)) == ["ajouter_site"]


# --- Conclure sans rien vérifier ------------------------------------------------------------------


SANS_VERIFICATION = "Le modèle a conclu PASS sans aucune vérification : test non concluant."


def test_pass_sans_verification():
    (solution,) = proposer(bilan(SANS_VERIFICATION))
    assert solution == Solution("relancer", "Le modèle a conclu sans faire aucune vérification.", "Relancer.", {})
    (ensuite,) = proposer(bilan(SANS_VERIFICATION), deja=["relancer"])
    assert ensuite.code == "autre_modele" and ensuite.proposition == "Choisir un modèle plus fort dans les réglages, puis relancer."
    sans_attendu = "# CT-08 Visite\nURL : https://boutique.test/\n\n## Étapes\n1. Ouvrir la page\n"
    (ecrire,) = proposer(bilan(SANS_VERIFICATION, texte=sans_attendu))
    assert ecrire == Solution("resultat_attendu", "Le modèle a conclu sans rien vérifier : le cas n'a aucun résultat attendu.",
                              "Ajouter au cas un résultat attendu vérifiable (un texte affiché, une adresse, un nombre), puis relancer.")


# --- Conclure sans prouver chaque résultat attendu -------------------------------------------------


DEUX_RESULTATS = CAS + "- Le panier est vide\n"
NON_VERIFIES = ("Résultats attendus non vérifiés : 1 (Le message « Commande confirmée » s'affiche) ; 2 (Le panier est vide). "
                "Le modèle a conclu PASS sans les prouver : test non concluant.")
UN_NON_VERIFIE = ("Résultat attendu non vérifié : 1 (Le message « Commande confirmée » s'affiche). "
                  "Le modèle a conclu PASS sans le prouver : test non concluant.")
HORS_SUJET = Action("check_url", {"contains": "panier"}, "Vérifier l'adresse")


def test_pass_sans_prouver_chaque_resultat():
    """Depuis la 0.19, un « Réussi » demande une preuve par résultat attendu. Quand le modèle conclut sans, le programme
    reconnaît ce blocage : il ne dit plus « sans cause que le programme reconnaisse »."""
    run = bilan(NON_VERIFIES, texte=DEUX_RESULTATS, etapes=[etape("L'URL contient « panier »", ok=True, check=True, action=HORS_SUJET)])
    constat = "Le modèle a conclu sans prouver 2 résultats attendus du cas."
    assert proposer(run) == [
        Solution("relancer", constat, "Relancer.", {}),
        # « Le panier est vide » n'a pas de guillemets : rien à recouper, c'est la parole du modèle
        Solution("citer_le_texte", constat, "Si un de ces résultats se lit dans un texte de la page, l'écrire entre guillemets "
                 "dans le cas : le programme le recoupera lui-même."),
    ]
    assert codes(proposer(run, moteurs=["gemini", "claude"])) == ["relancer", "autre_moteur", "citer_le_texte"]
    # Déjà relancé, pas d'autre moteur : un modèle plus fort, à choisir soi-même
    apres = proposer(run, deja=["relancer"])
    assert codes(apres) == ["autre_modele", "citer_le_texte"]
    assert apres[0].proposition == "Choisir un modèle plus fort dans les réglages, puis relancer." and not apres[0].applicable
    assert codes(proposer(run, deja=["relancer"], moteurs=["gemini", "claude"])) == ["autre_moteur", "citer_le_texte"]


def test_pass_sans_prouver_un_resultat_qui_cite_son_texte():
    """Le résultat manquant a déjà son texte entre guillemets : rien à réécrire dans le cas, c'est le modèle qui n'a pas vérifié."""
    run = bilan(UN_NON_VERIFIE, etapes=[etape("L'URL contient « panier »", ok=True, check=True, action=HORS_SUJET)])
    assert proposer(run) == [Solution("relancer", "Le modèle a conclu sans prouver un résultat attendu du cas.", "Relancer.", {})]
    assert codes(proposer(run, deja=["relancer"])) == ["autre_modele"]


def test_les_resultats_lus_par_l_agent_font_foi():
    """Le bilan porte les résultats tels que l'agent les a lus (run.attendus) : c'est sur eux que le programme compte."""
    from agent.testcase import resultats_attendus

    run = bilan(NON_VERIFIES, texte=DEUX_RESULTATS, etapes=[etape("L'URL contient « panier »", ok=True, check=True, action=HORS_SUJET)])
    assert proposer(run)[0].constat == "Le modèle a conclu sans prouver 2 résultats attendus du cas."  # relus dans le cas
    run.attendus = resultats_attendus(DEUX_RESULTATS)[:1]  # l'agent n'en avait lu qu'un : c'est son compte qui est repris
    assert [solution.constat for solution in proposer(run)] == ["Le modèle a conclu sans prouver un résultat attendu du cas."]


# --- La session, le conseil de l'IA, et le reste --------------------------------------------------


def test_session_manquante():
    cas = CAS.replace("URL :", "Session : demo\nURL :")
    (solution,) = proposer(bilan("Session « demo » introuvable.", interruption="session", texte=cas))
    assert solution == Solution("session", "La session « demo » n'est pas enregistrée.",
                                "Lancer d'abord le cas qui contient la ligne « Enregistrer la session : demo », puis relancer celui-ci.")


DIAGNOSTIC = {"nature": "test", "gravite": "mineure", "titre": "Le bouton « Payer » a changé de libellé",
              "explication": "La page affiche « Régler » à la place.", "suggestion": "Mettre à jour l'étape 1 du cas avec le libellé « Régler »."}


def test_le_conseil_de_l_ia_monte_dans_les_solutions():
    run = bilan("Je ne trouve pas le bouton « Payer ».", diagnostic=DIAGNOSTIC)
    (conseil,) = proposer(run)
    assert conseil == Solution("conseil", "Le bouton « Payer » a changé de libellé",
                               "Mettre à jour l'étape 1 du cas avec le libellé « Régler ».", None, "", "ia")
    assert not conseil.applicable
    # Après ce que le programme a reconnu, jamais avant
    assert codes(proposer(bilan("Nombre maximal d'actions atteint (20).", diagnostic=DIAGNOSTIC))) == ["plus_d_actions", "conseil"]
    # Un échec : le conseil aussi
    echec = bilan("Le message manque.", statut="FAIL", diagnostic=DIAGNOSTIC, etapes=[etape("Texte absent", ok=True, check=False)])
    assert codes(proposer(echec)) == ["conseil"]
    assert proposer(bilan("Bloqué.", diagnostic={**DIAGNOSTIC, "suggestion": "  "}, headed=True)) == []


def test_blocage_sans_cause_reconnue_regarder():
    (solution,) = proposer(bilan("Je ne trouve pas le bouton « Payer »."))
    assert solution == Solution("a_l_ecran", "Le test n'a pas pu conclure, sans cause que le programme reconnaisse.",
                                "Relancer en montrant la fenêtre du navigateur, pour voir où l'agent bute.", {"headed": True})
    assert proposer(bilan("Je ne trouve pas le bouton « Payer ».", headed=True)) == []
    assert proposer(bilan("Je ne trouve pas le bouton « Payer »."), deja=["a_l_ecran"]) == []
    # L'IA a donné son conseil : le programme n'ajoute pas « regarder » par-dessus
    assert codes(proposer(bilan("Je ne trouve pas le bouton « Payer ».", diagnostic=DIAGNOSTIC))) == ["conseil"]


# --- Une panne avant même le test -----------------------------------------------------------------


def test_panne_navigateur_absent_la_commande_a_copier():
    message = ("Error : BrowserType.launch: Executable doesn't exist at C:\\Users\\x\\ms-playwright\\firefox-1466\\firefox.exe\n"
               "Looks like Playwright was just installed.\n    playwright install\n")
    (solution,) = solutions.pour_une_panne(message, "firefox")
    assert solution == Solution("navigateur_absent", "Le navigateur Firefox n'est pas installé pour Playwright.",
                                "Lancer cette commande dans le terminal, puis relancer la mission.", None,
                                "python -m playwright install firefox")
    (chromium,) = solutions.pour_une_panne("Please run: python -m playwright install webkit", "chromium")
    assert chromium.a_copier == "python -m playwright install webkit" and "WebKit" in chromium.constat  # le message fait foi


def test_panne_inattendue_relancer_une_fois():
    (solution,) = solutions.pour_une_panne("RuntimeError : disque plein")
    assert solution == Solution("relancer", "Une erreur inattendue a interrompu la mission.",
                                "Relancer. Si l'erreur revient, le détail affiché dit où chercher.", {})
    assert solutions.pour_une_panne("RuntimeError : disque plein", deja=["relancer"]) == []


# --- Pour la page, le rapport et la ligne de commande ---------------------------------------------


def test_phrase_sur_une_ligne_avec_son_point():
    assert solutions.phrase("Le libellé a changé") == "Le libellé a changé."
    assert solutions.phrase("  Vérifier le *compte*\n de test. ") == "Vérifier le *compte* de test."
    for finie in ("Pourquoi ?", "Attention !", "À suivre…", "Ligne à ajouter :"):
        assert solutions.phrase(finie) == finie
    assert solutions.phrase("") == "" and solutions.phrase(None) == ""


def test_solution_en_donnees():
    (solution,) = proposer(bilan("Nombre maximal d'actions atteint (20)."))
    assert solution.to_dict() == {"code": "plus_d_actions", "constat": "Le test s'est arrêté à la limite de 20 actions, sans avoir conclu.",
                                  "proposition": "Relancer avec 40 actions.", "applicable": True, "a_copier": "", "source": "programme"}
    assert "relance" not in solution.to_dict()  # les réglages restent au serveur : la page ne les renvoie pas
    conseil = Solution("conseil", "Le libellé a changé", "Mettre à jour l'étape 1", None, "", "ia").to_dict()
    assert (conseil["constat"], conseil["proposition"], conseil["applicable"]) == ("Le libellé a changé.", "Mettre à jour l'étape 1.", False)


@pytest.mark.parametrize("arguments, relance, attendu", [
    (["cas/CT-01.md"], {"max_steps": 40}, "python -m agent cas/CT-01.md --max-steps 40"),
    (["cas/CT-01.md", "--max-steps", "20", "--headed"], {"max_steps": 40}, "python -m agent cas/CT-01.md --max-steps 40 --headed"),
    (["cas/CT-01.md", "--max-steps=20"], {"max_steps": 40}, "python -m agent cas/CT-01.md --max-steps 40"),
    (["cas/CT-01.md", "--provider", "gemini", "--model", "gemini-flash-latest"], {"provider": "claude"},
     "python -m agent cas/CT-01.md --provider claude"),
    (["cas/CT-01.md"], {"provider": "claude"}, "python -m agent cas/CT-01.md --provider claude"),
    (["cas/CT-01.md"], {"use_memory": False}, "python -m agent cas/CT-01.md --sans-memoire"),
    (["cas/CT-01.md", "--sans-memoire"], {"use_memory": False}, "python -m agent cas/CT-01.md --sans-memoire"),
    (["cas/CT-01.md", "--pause", "0.5"], {"pause_s": 2.0}, "python -m agent cas/CT-01.md --pause 2"),
    (["cas/CT-01.md"], {"headed": True}, "python -m agent cas/CT-01.md --headed"),
    (["cas/CT-01.md", "--sans-oracle", "--headed"], {"oracle": True}, "python -m agent cas/CT-01.md --headed"),
    (["cas/CT-01.md", "--headed"], {}, "python -m agent cas/CT-01.md --headed"),
    (["mes cas/CT-01 paiement.md"], {}, 'python -m agent "mes cas/CT-01 paiement.md"'),
])
def test_commande_pour_appliquer_une_solution(arguments, relance, attendu):
    assert solutions.commande(arguments, relance) == attendu


# --- La panne du modèle est reconnue à la source (providers.py) ------------------------------------


@pytest.mark.parametrize("code, corps, genre", [
    (401, '{"error": {"type": "authentication_error", "message": "invalid x-api-key"}}', "cle"),
    (403, '{"error": {"status": "PERMISSION_DENIED"}}', "cle"),
    (400, '{"error": {"message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}', "cle"),
    (400, '{"error": {"details": [{"reason": "API_KEY_INVALID"}]}}', "cle"),
    (400, '{"error": {"message": "Your credit balance is too low to access the Anthropic API."}}', "credit"),
    (402, "", "credit"),
    (404, '{"error": {"message": "models/gemini-x is not found for API version v1beta"}}', "modele_inconnu"),
    (400, '{"error": {"message": "max_tokens: 99999 > 64000"}}', "autre"),
    (500, "", "surcharge"),
    (529, '{"error": {"type": "overloaded_error"}}', "surcharge"),
])
def test_erreur_de_l_api_son_genre(monkeypatch, code, corps, genre):
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "Erreur", email.message.Message(), io.BytesIO(corps.encode()))

    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda secondes: None)
    with pytest.raises(ProviderError) as erreur:
        providers.post_json("https://api.test/v1", {}, {})
    assert erreur.value.genre == genre and str(erreur.value).startswith(f"Erreur API {code} : ")


@pytest.mark.parametrize("panne, genre", [
    (urllib.error.URLError("getaddrinfo failed"), "reseau"),
    (TimeoutError("timed out"), "delai"),
    (ConnectionAbortedError(10053, "Une connexion établie a été abandonnée"), "reseau"),
])
def test_reseau_et_delai_leur_genre(monkeypatch, panne, genre):
    def urlopen(request, timeout):
        raise panne

    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda secondes: None)
    with pytest.raises(ProviderError) as erreur:
        providers.post_json("https://api.test/v1", {}, {})
    assert erreur.value.genre == genre


def test_genre_par_defaut_et_moteurs_prets(monkeypatch):
    assert ProviderError("Réponse inattendue").genre == "autre"
    assert providers.RefusalError("cyber").genre == "autre" and providers.RateLimitError("quota").genre == "autre"
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert providers.moteurs_prets() == ["gemini"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    assert providers.moteurs_prets() == ["gemini", "claude"]


# --- Pendant un vrai test : le bilan, les rapports, la ligne de commande ---------------------------


class Bavard(Pilote):
    """Un faux modèle qui vérifie sans jamais conclure. Son diagnostic est prêt."""

    def next_action(self, system, user, observation):
        self.tours.append((system, user))
        return json.dumps({"action": "check_text", "args": {"text": "Produits"}, "reason": "Vérifier encore"}, ensure_ascii=False)

    def complete(self, system, user, images=(), max_tokens=None):
        self.regards.append((system, user, list(images)))
        return DIAGNOSTIC_IMAGES["raw"]


class Coupe(Bavard):
    """La connexion au modèle se coupe au deuxième tour, et ne revient pas pour le diagnostic."""

    def next_action(self, system, user, observation):
        if self.tours:
            raise ProviderError("Connexion impossible à l'API : [Errno 11001] getaddrinfo failed", genre="reseau")
        return super().next_action(system, user, observation)

    def complete(self, system, user, images=(), max_tokens=None):
        raise ProviderError("Connexion impossible à l'API : [Errno 11001] getaddrinfo failed", genre="reseau")


def jouer(demo_url, tmp_path, pilote, **options):
    return in_thread(lambda: run_case(boutique(demo_url), pilote, tmp_path / "rapports" / "20261225-130000_ct_16",
                                      env_path=tmp_path / ".env", **options))


def test_limite_atteinte_pendant_un_test_le_bilan_et_les_rapports(demo_url, tmp_path):
    run = jouer(demo_url, tmp_path, Bavard([]), max_steps=3, pause_s=0.0, moteurs=["gemini", "claude"])
    assert run.status == "BLOQUE" and run.summary == "Nombre maximal d'actions atteint (3)."
    assert run.reglages == {"max_steps": 3, "pause_s": 0.0, "headed": False, "use_memory": False, "oracle": True}
    limite, conseil = run.proposees
    assert limite == Solution("plus_d_actions", "Le test s'est arrêté à la limite de 3 actions, sans avoir conclu.",
                              "Relancer avec 6 actions.", {"max_steps": 6})
    assert conseil == Solution("conseil", "Les images des produits manquent", "Signaler le défaut.", None, "", "ia")

    rapport = run.report_path.read_text(encoding="utf-8")
    # Sous la conclusion : où en est chaque résultat attendu, puis ce qu'Alfred propose
    assert ("**Conclusion :** Nombre maximal d'actions atteint (3).\n\n## Résultats attendus\n\n"
            "| N° | Résultat attendu | État | Preuve |\n|---|---|---|---|\n"
            "| 1 | Chaque produit a sa propre image | ⚠️ Non vérifié | Aucune vérification ne le prouve |\n\n"
            "## Solutions proposées\n\n"
            "- Le test s'est arrêté à la limite de 3 actions, sans avoir conclu. **Relancer avec 6 actions.**\n"
            "- Avis de l'IA : Les images des produits manquent. **Signaler le défaut.**\n\n## Étapes\n") in rapport
    page = run.html_path.read_text(encoding="utf-8")
    assert '<h3>Solutions proposées</h3><ul class="solutions"><li>Le test s&#x27;est arrêté' in page
    assert "<li>Le test s&#x27;est arrêté à la limite de 3 actions, sans avoir conclu. <b>Relancer avec 6 actions.</b></li>" in page
    assert "<li><i>Avis de l'IA.</i> Les images des produits manquent. <b>Signaler le défaut.</b></li></ul>" in page
    assert (page.index("<h3>Résultats attendus</h3>") < page.index("<h3>Solutions proposées</h3>")
            < page.index("<h3>Analyse de l'échec</h3>") < page.index("<h2>2. En chiffres</h2>"))
    donnees = json.loads((run.out_dir / "resultat.json").read_text(encoding="utf-8"))
    assert donnees["solutions_proposees"] == [limite.to_dict(), conseil.to_dict()]
    assert donnees["solutions"] == []  # rien n'a été appliqué avant ce test


def test_suite_de_relances_la_solution_deja_appliquee_n_est_pas_reproposee(demo_url, tmp_path):
    run = jouer(demo_url, tmp_path, Bavard([]), max_steps=3, deja=["plus_d_actions"],
                solutions=["Solution appliquée après « … » : relancer avec 3 actions."])
    assert codes(run.proposees) == ["cas_trop_long", "conseil"]
    assert run.proposees[0].constat == "Même avec 3 actions, le test ne conclut pas."
    assert "| Solution appliquée | Solution appliquée après « … » : relancer avec 3 actions. |" in run.report_path.read_text(encoding="utf-8")


def test_reseau_coupe_pendant_un_test(demo_url, tmp_path):
    run = jouer(demo_url, tmp_path, Coupe([]), moteurs=["gemini", "claude"])
    assert run.status == "BLOQUE" and run.interruption == "modele" and run.panne == "reseau"
    assert run.summary.startswith("Le modèle n'a pas pu répondre : Connexion impossible à l'API")
    assert run.proposees == [Solution("relancer", "La connexion avec Gemini a été coupée.", "Relancer.", {})]
    rapport = run.report_path.read_text(encoding="utf-8")
    assert "## Solutions proposées\n\n- La connexion avec Gemini a été coupée. **Relancer.**\n" in rapport


def test_quota_et_refus_n_ont_pas_de_panne(demo_url, tmp_path):
    quota = jouer(demo_url, tmp_path / "a", Pilote([{"error": "rate_limit", "daily": True}]))
    assert quota.interruption == "quota_jour" and quota.panne is None
    assert codes(quota.proposees) == ["quota_jour"]
    avec_cle = jouer(demo_url, tmp_path / "b", Pilote([{"error": "rate_limit", "daily": True}]), moteurs=["gemini", "claude"])
    assert codes(avec_cle.proposees) == ["autre_moteur"] and avec_cle.proposees[0].relance == {"provider": "claude"}


def test_test_reussi_ni_section_ni_solution(demo_url, tmp_path):
    run = jouer(demo_url, tmp_path, Pilote([{"action": "check_text", "args": {"text": "Produits", "resultat": 1}}, fin("PASS", "Conforme.")]))
    assert run.status == "PASS" and run.proposees == []
    assert "Solutions proposées" not in run.report_path.read_text(encoding="utf-8")
    assert "Solutions proposées" not in run.html_path.read_text(encoding="utf-8")
    assert json.loads((run.out_dir / "resultat.json").read_text(encoding="utf-8"))["solutions_proposees"] == []


def test_un_mot_de_passe_ne_sort_pas_dans_une_solution():
    """Une erreur peut citer ce que l'agent tapait : le mot de passe du cas reste caché, comme partout ailleurs."""
    texte = CAS.replace("1. Payer la commande", "1. Se connecter avec le mot de passe « secret_sauce »\n2. Payer la commande")
    etapes = [etape("x", numero=3), etape("y", numero=4, action=TRI), etape("Impossible de saisir secret_sauce dans le champ 12", numero=5)]
    run = bilan("3 erreurs de suite : l'agent s'arrête.", etapes=etapes, texte=texte)
    run.coffre = Coffre.from_case(texte)
    assert "secret_sauce" in run.coffre.reveal(run.coffre.hide("secret_sauce"))  # le coffre connaît bien ce mot de passe
    run.diagnosis = {**DIAGNOSTIC, "suggestion": "Vérifier que le mot de passe secret_sauce est encore valide."}
    trouvees = proposer(run)
    assert codes(trouvees) == ["avec_pause", "a_l_ecran", "conseil"]
    for solution in trouvees:
        assert "secret_sauce" not in solution.constat + solution.proposition + solution.a_copier
    assert "Impossible de saisir" in trouvees[0].constat and trouvees[-1].proposition.startswith("Vérifier que le mot de passe ")


def test_rapport_ligne_a_copier_et_texte_de_page_inoffensif(demo_url, tmp_path):
    """La ligne à copier est montrée telle quelle ; un texte venu d'ailleurs ne devient ni mise en forme ni balise."""
    run = jouer(demo_url, tmp_path, Pilote([{"action": "check_text", "args": {"text": "Produits"}}, fin("PASS", "ok")]))
    run.status, run.summary = "BLOQUE", "Bloqué."
    run.proposees = [Solution("ajouter_site", "L'agent s'est arrêté à la porte de payer.banque.test : ce site n'est pas écrit dans le cas.",
                              solutions.AJOUTER_SITE, None, "Le test passe aussi par https://payer.banque.test"),
                     Solution("relancer", "x", "Relancer <img src=x onerror=alert(1)>.", {}, "ligne <script>alert(2)</script>"),
                     Solution("conseil", "Le champ <b>carte</b> | est grisé", "Vérifier le *compte*\n de test.", None, "", "ia"),
                     Solution("conseil", "", "Relire le cas.", None, "", "ia")]  # un diagnostic sans titre : le conseil seul
    rapport, page = report.build_report(run), report_html.build_report_html(run)
    assert ("- L'agent s'est arrêté à la porte de payer.banque.test : ce site n'est pas écrit dans le cas. "
            f"**{solutions.AJOUTER_SITE}** À copier : `Le test passe aussi par https://payer.banque.test`\n") in rapport
    # Dans le Markdown, comme pour l'analyse de l'échec : le texte tel quel, sur une seule ligne
    assert "- Avis de l'IA : Le champ <b>carte</b> | est grisé. **Vérifier le *compte* de test.**\n- Avis de l'IA : **Relire le cas.**\n" in rapport
    assert " À copier : <code>Le test passe aussi par https://payer.banque.test</code></li>" in page
    assert ("<li>x. <b>Relancer &lt;img src=x onerror=alert(1)&gt;.</b> À copier : "
            "<code>ligne &lt;script&gt;alert(2)&lt;/script&gt;</code></li>") in page
    assert "<img" not in page.split("<h3>Solutions proposées</h3>", 1)[1].split("</ul>", 1)[0]
    assert "<li><i>Avis de l'IA.</i> <b>Relire le cas.</b></li></ul>" in page
    assert "<li><i>Avis de l'IA.</i> Le champ &lt;b&gt;carte&lt;/b&gt; | est grisé. <b>Vérifier le *compte* de test.</b></li>" in page


def test_ligne_de_commande_la_solution_et_sa_commande(demo_url, tmp_path, capsys):
    code = commande(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Produits"}}] * 6, "--max-steps", "3")
    sortie = capsys.readouterr().out
    assert code == 2 and "Conclusion  : Nombre maximal d'actions atteint (3)." in sortie
    lignes = sortie.splitlines()
    position = lignes.index("Solution    : Le test s'est arrêté à la limite de 3 actions, sans avoir conclu. Relancer avec 6 actions.")
    relance = lignes[position + 1]
    assert relance.startswith("              python -m agent ") and relance.endswith(" --sans-memoire --max-steps 6")
    assert "--provider scripted --scenario " in relance and relance.count("--max-steps") == 1
    assert position > next(i for i, ligne in enumerate(lignes) if ligne.startswith("Anomalie    : "))  # tout à la fin


def test_ligne_de_commande_solution_a_faire_a_la_main(demo_url, tmp_path, capsys):
    """Rien à appliquer : la phrase, et la ligne à copier quand il y en a une. Pas de commande."""
    code = commande(demo_url, tmp_path, [regard(), fin("BLOQUE", "Je ne peux pas vérifier les images.")], "--sans-oracle")
    sortie = capsys.readouterr().out
    assert code == 2
    assert ("Solution    : Un résultat de ce cas se vérifie à l'œil, et Oracle était interdit pour ce test. Relancer avec Oracle : "
            "une capture d'écran partira à l'IA à chaque vérification visuelle, données personnelles cachées.\n"
            "              python -m agent ") in sortie
    relance = sortie.split("données personnelles cachées.\n", 1)[1].splitlines()[0]
    assert "--sans-oracle" not in relance and relance.endswith("--sans-memoire")


def test_ligne_de_commande_quota_du_jour_l_autre_moteur(demo_url, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code = commande(demo_url, tmp_path, [{"error": "rate_limit", "daily": True}], "--model", "modele-du-faux")
    sortie = capsys.readouterr().out
    assert code == 2 and "Solution    : Le quota du modèle est épuisé : attendre quelques minutes ne suffira pas. Relancer avec Gemini.\n" in sortie
    relance = sortie.split("Relancer avec Gemini.\n", 1)[1].splitlines()[0]
    assert "--provider gemini" in relance and "--provider scripted" not in relance and "--model" not in relance


def test_ligne_de_commande_la_ligne_a_copier_et_l_avis_de_l_ia(demo_url, tmp_path, capsys):
    code = commande(demo_url, tmp_path, [{"action": "goto", "args": {"url": "https://ailleurs.test/promo"}},
                                         fin("BLOQUE", "Je ne peux pas ouvrir la page.")])
    sortie = capsys.readouterr().out
    assert code == 2
    assert (f"Solution    : L'agent s'est arrêté à la porte de ailleurs.test : ce site n'est pas écrit dans le cas. {solutions.AJOUTER_SITE}\n"
            "              Le test passe aussi par https://ailleurs.test\n") in sortie
    assert "python -m agent" not in sortie  # rien à appliquer : pas de commande


def test_ligne_de_commande_avis_de_l_ia(capsys):
    """Le conseil du diagnostic est annoncé comme un avis, sans commande."""
    from agent import __main__ as ligne

    run = bilan("Je ne trouve pas le bouton.", diagnostic=DIAGNOSTIC)
    run.proposees = proposer(run)
    ligne.afficher_solutions(run, ["cas.md"])
    assert capsys.readouterr().out == ("Solution    : (avis de l'IA) Le bouton « Payer » a changé de libellé. "
                                       "Mettre à jour l'étape 1 du cas avec le libellé « Régler ».\n")


def test_ligne_de_commande_fichier_gherkin_la_commande_relance_le_bon_scenario(demo_url, tmp_path, capsys):
    from agent.__main__ import main

    feature = tmp_path / "boutique.feature"
    feature.write_text(f"# language: fr\n# URL : {demo_url}/index.html\n@CT-70\nFonctionnalité: Boutique\n\n"
                       "  Scénario: Accueil\n    Quand j'ouvre la page\n    Alors la page s'affiche\n\n"
                       "  Scénario: Catalogue\n    Quand j'ouvre le catalogue\n    Alors les produits s'affichent\n", encoding="utf-8")
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps([{"action": "check_url", "args": {"contains": "index"}}] * 6), encoding="utf-8")
    debut = [str(feature), "--provider", "scripted", "--scenario", str(scenario), "--out", str(tmp_path / "rapports"), "--sans-memoire"]
    assert in_thread(lambda: main([*debut, "--max-steps", "2"])) == 2
    commandes = [ligne.strip() for ligne in capsys.readouterr().out.splitlines() if ligne.startswith("              python -m agent ")]
    assert len(commandes) == 2  # un scénario, une commande : relancer le fichier entier rejouerait aussi l'autre
    assert commandes[0].endswith(" --sans-memoire --max-steps 4 --numero 1") and commandes[1].endswith(" --max-steps 4 --numero 2")
    # Lancé avec --numero : la commande le garde, sans le doubler
    assert in_thread(lambda: main([*debut, "--numero", "2", "--max-steps", "2"])) == 2
    (seule,) = [ligne for ligne in capsys.readouterr().out.splitlines() if ligne.startswith("              python -m agent ")]
    assert seule.endswith(" --sans-memoire --numero 2 --max-steps 4") and seule.count("--numero") == 1


def test_ligne_de_commande_test_reussi_aucune_solution(demo_url, tmp_path, capsys):
    code = commande(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Produits", "resultat": 1}}, fin("PASS", "ok")])
    assert code == 0 and "Solution" not in capsys.readouterr().out


# --- Dans Alfred : l'encadré « Ce que je propose », et « Appliquer » -------------------------------


CORPS = "\n\n## Étapes\n1. Vérifier la page\n\n## Résultats attendus\n- La page est ouverte : l'URL contient « index »\n"
VERIFIER = {"action": "check_url", "args": {"contains": "index"}}
LONG, SANS_FIN, QUOTA, IMAGES, AILLEURS, CLICS = ("CT-60_long.md", "CT-61_sans_fin.md", "CT-62_quota.md", "CT-63_images.md",
                                                  "CT-64_ailleurs.md", "CT-65_clics.md")
DEMO = Path(__file__).resolve().parent.parent / "cas_de_test" / "demo"
PLUS_D_ACTIONS = {"code": "plus_d_actions", "constat": "Le test s'est arrêté à la limite de 3 actions, sans avoir conclu.",
                  "proposition": "Relancer avec 6 actions.", "applicable": True, "a_copier": "", "source": "programme"}


@pytest.fixture
def pepins(alfred, demo_url, monkeypatch):
    """Alfred réglé sur 3 actions au plus, avec des cas de démo sans IA qui butent chacun sur un pépin."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    alfred.missions.max_steps = 3
    cas = {
        "CT-60 Parcours long": [VERIFIER] * 4 + [fin("PASS", "La page est ouverte.")],  # conclut avec 6 actions, pas avec 3
        "CT-61 Parcours sans fin": [VERIFIER] * 12,
        "CT-62 Quota du jour": [{"error": "rate_limit", "daily": True}],
        "CT-63 Images à vérifier": [regard("Le logo s'affiche"), {"raw": json.dumps({"conforme": True, "constat": "Le logo est là."})},
                                    fin("BLOQUE", "Je ne peux pas conclure.")],
        "CT-64 Vers un autre site": [{"action": "goto", "args": {"url": "https://ailleurs.test/promo"}},
                                     fin("BLOQUE", "Je ne peux pas ouvrir la page des promotions.")],
        "CT-65 Bouton introuvable": [{"action": "click", "args": {"ref": 999}}] * 3,
    }
    for (titre, scenario), fichier in zip(cas.items(), (LONG, SANS_FIN, QUOTA, IMAGES, AILLEURS, CLICS)):
        (alfred.cases_dir / fichier).write_text(f"# {titre}\nURL : {demo_url}/index.html{CORPS}", encoding="utf-8")
        (alfred.cases_dir / f"scenario_{titre.split()[0]}.json").write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    return alfred


def lancer(serveur, cas, **plus):
    status, data = request(serveur, "POST", "/api/missions", {"case": cas, "provider": "scripted", "pause": 0, **plus})
    assert status == 201, data
    return data, read_events(serveur, data["id"])


def test_alfred_propose_puis_applique_plus_d_actions(pepins):
    depart, events = lancer(pepins, LONG)
    fin_ = events[-1]
    assert fin_["status"] == "BLOQUE" and fin_["summary"] == "Nombre maximal d'actions atteint (3)."
    assert fin_["solutions"] == [PLUS_D_ACTIONS]  # ni les réglages de la relance, ni rien que la page puisse renvoyer changé
    assert fin_["say"] == ("Je n'ai pas pu aller au bout. Nombre maximal d'actions atteint (3). L'analyse du blocage est prête. "
                           "Je propose : relancer avec 6 actions.")

    applique, suite = lancer(pepins, LONG, solution={"mission": depart["id"], "code": "plus_d_actions"})
    assert applique["say"] == "J'applique la solution : relancer avec 6 actions."
    assert applique["appliquee"] == PLUS_D_ACTIONS
    debut, verdict = suite[0], suite[-1]
    assert debut["type"] == "start" and debut["max_steps"] == 6
    assert debut["note"] == "Solution appliquée : relancer avec 6 actions."
    assert verdict["status"] == "PASS" and verdict["solutions"] == []
    assert verdict["say"] == "Mission accomplie : le test est réussi. Les tests pytest, Robot Framework et Gherkin sont prêts."
    # Le rapport de la relance garde la trace : ce qui a été appliqué, et le pépin d'avant
    trace = "Relancer avec 6 actions. Pépin d'avant : Le test s'est arrêté à la limite de 3 actions, sans avoir conclu."
    assert f"| Solution appliquée | {trace} |" in request(pepins, "GET", verdict["files"]["rapport"])[1].decode()
    # Une mission ordinaire, ensuite, repart avec le réglage d'Alfred
    assert lancer(pepins, LONG)[1][0]["max_steps"] == 3 and "note" not in lancer(pepins, LONG)[1][0]


def test_alfred_une_solution_ne_joue_qu_une_fois(pepins):
    depart, events = lancer(pepins, SANS_FIN)
    assert [s["code"] for s in events[-1]["solutions"]] == ["plus_d_actions"]
    choix = {"mission": depart["id"], "code": "plus_d_actions"}
    applique, suite = lancer(pepins, SANS_FIN, solution=choix)
    # Encore bloqué à 6 actions : Alfred ne double pas une seconde fois, il dit de revoir le cas
    (ensuite,) = suite[-1]["solutions"]
    assert suite[-1]["summary"] == "Nombre maximal d'actions atteint (6)."
    assert ensuite["code"] == "cas_trop_long" and ensuite["applicable"] is False
    assert ensuite["constat"] == "Même avec 6 actions, le test ne conclut pas."
    assert suite[-1]["say"].endswith("Ma proposition est à l'écran.")  # rien à appliquer : pas de « Je propose : relancer… »
    # La même solution de la même mission ne s'applique pas deux fois
    status, refus_ = request(pepins, "POST", "/api/missions", {"case": SANS_FIN, "provider": "scripted", "solution": choix})
    assert (status, refus_) == (400, {"error": "Cette solution a déjà été appliquée."})
    # Ni une solution qui n'est pas applicable, ni une solution inventée
    for code in ("cas_trop_long", "avec_oracle", None, ["plus_d_actions"], {"code": "plus_d_actions"}, 6):
        status, refus_ = request(pepins, "POST", "/api/missions", {"case": SANS_FIN, "provider": "scripted",
                                                                 "solution": {"mission": applique["id"], "code": code}})
        assert (status, refus_) == (400, {"error": "Cette solution n'est pas proposée pour cette mission."}), code
    assert pepins.missions.current.id == applique["id"]  # aucun de ces refus n'a lancé de mission


def test_alfred_solution_refusee_si_elle_ne_correspond_pas(pepins):
    depart, _ = lancer(pepins, LONG)
    choix = {"mission": depart["id"], "code": "plus_d_actions"}
    status, autre_cas = request(pepins, "POST", "/api/missions", {"case": SANS_FIN, "provider": "scripted", "solution": choix})
    assert status == 400
    assert autre_cas == {"error": "Cette solution vaut pour CT-60 Parcours long : choisissez ce cas pour l'appliquer."}
    for inconnue in ({"mission": "inconnue", "code": "plus_d_actions"}, {"code": "plus_d_actions"}, "plus_d_actions", ["x"]):
        status, perdue = request(pepins, "POST", "/api/missions", {"case": LONG, "provider": "scripted", "solution": inconnue})
        assert (status, perdue) == (400, {"error": "Cette solution n'est plus disponible : relancez la mission pour en avoir de "
                                                    "nouvelles."}), inconnue
    assert pepins.missions.current.id == depart["id"]
    # Après ces refus, la solution est toujours là, et s'applique
    assert lancer(pepins, LONG, solution=choix)[1][-1]["status"] == "PASS"


def test_alfred_la_page_ne_choisit_pas_les_reglages_d_une_solution(pepins):
    """La page ne renvoie que le code de la solution : un nombre d'actions glissé dans la demande n'est pas lu."""
    depart, _ = lancer(pepins, SANS_FIN)
    _, suite = lancer(pepins, SANS_FIN, solution={"mission": depart["id"], "code": "plus_d_actions", "relance": {"max_steps": 500}},
                      max_steps=500)
    assert suite[0]["max_steps"] == 6 and suite[-1]["summary"] == "Nombre maximal d'actions atteint (6)."
    assert lancer(pepins, SANS_FIN, max_steps=500)[1][0]["max_steps"] == 3  # sans solution : le réglage d'Alfred


def test_alfred_quota_du_jour_relancer_avec_l_autre_moteur(pepins, monkeypatch):
    depart, events = lancer(pepins, QUOTA)
    (seule,) = events[-1]["solutions"]
    assert seule["code"] == "quota_jour" and seule["applicable"] is False  # aucun autre moteur n'a de clé

    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setattr(alfred_server, "make_provider", lambda nom: FauxGemini([VERIFIER, fin("PASS", "La page est ouverte.")]))
    depart, events = lancer(pepins, QUOTA)
    (autre,) = events[-1]["solutions"]
    assert autre["code"] == "autre_moteur" and autre["proposition"] == "Relancer avec Gemini." and autre["applicable"] is True
    assert autre["constat"] == "Le quota du modèle est épuisé : attendre quelques minutes ne suffira pas."
    applique, suite = lancer(pepins, QUOTA, solution={"mission": depart["id"], "code": "autre_moteur"})
    assert applique["say"] == "J'applique la solution : relancer avec Gemini."
    assert suite[0]["provider"] == "gemini" and suite[-1]["status"] == "PASS"  # la demande disait « scripted » : la solution prime


class FauxClaude(FauxGemini):
    name = "claude"


def test_alfred_le_modele_tourne_en_rond_l_autre_moteur_reussit(pepins, monkeypatch):
    """Le cas du 25/12/2026 : un modèle demande trois fois la même action qui échoue, l'autre réussit le cas à la relance."""
    pepins.missions.max_steps = 10
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    tri = {"action": "select", "args": {"ref": 999, "value": "Price (Low - High)"}}
    diagnostic = {"raw": json.dumps(DIAGNOSTIC, ensure_ascii=False)}
    faux = {"gemini": lambda: FauxGemini([tri, tri, tri, diagnostic]), "claude": lambda: FauxClaude([VERIFIER, fin("PASS", "Trié.")])}
    monkeypatch.setattr(alfred_server, "make_provider", lambda nom: faux[nom]())

    depart, events = lancer(pepins, LONG, provider="gemini")
    fin_ = events[-1]
    assert fin_["status"] == "BLOQUE" and fin_["summary"] == "3 erreurs de suite : l'agent s'arrête."
    assert [s["code"] for s in fin_["solutions"]] == ["autre_moteur", "avec_pause", "a_l_ecran", "conseil"]
    premiere = fin_["solutions"][0]
    assert premiere["constat"].startswith("L'agent a répété 3 fois la même action, qui échoue. Dernière erreur : ")
    assert premiere["proposition"] == "Relancer avec Claude : un autre modèle peut s'y prendre autrement."
    assert fin_["say"].endswith("Je propose : relancer avec Claude.")

    applique, suite = lancer(pepins, LONG, provider="gemini", solution={"mission": depart["id"], "code": "autre_moteur"})
    assert applique["say"] == "J'applique la solution : relancer avec Claude."
    assert suite[0]["provider"] == "claude" and suite[0]["note"] == "Solution appliquée : relancer avec Claude."
    assert suite[-1]["status"] == "PASS" and suite[-1]["solutions"] == []


def test_alfred_oracle_interdit_relancer_avec_oracle(pepins):
    pepins.missions.max_steps = 6  # assez pour que le faux modèle conclue : le seul pépin est Oracle interdit
    depart, events = lancer(pepins, IMAGES, oracle=False)
    assert events[-1]["summary"] == "Je ne peux pas conclure."
    (solution,) = events[-1]["solutions"]
    assert solution["code"] == "avec_oracle" and solution["applicable"] is True
    assert not any(e["type"] == "oracle" for e in events)
    _, suite = lancer(pepins, IMAGES, oracle=False, solution={"mission": depart["id"], "code": "avec_oracle"})
    assert any(e["type"] == "oracle" for e in suite)  # cette fois Oracle a regardé, bien que la case soit restée décochée
    assert [s["code"] for s in suite[-1]["solutions"]] == ["a_l_ecran"]  # Oracle a vu ; reste un blocage sans cause reconnue
    assert suite[0]["note"] == "Solution appliquée : relancer avec Oracle."  # la suite de la proposition reste à l'écran


def test_alfred_deux_pepins_deux_solutions(pepins):
    """Trois actions au plus, et Oracle interdit : le faux modèle bute sur les deux. Chacun a sa solution."""
    _, events = lancer(pepins, IMAGES, oracle=False)
    assert events[-1]["summary"] == "Nombre maximal d'actions atteint (3)."
    assert [s["code"] for s in events[-1]["solutions"]] == ["plus_d_actions", "avec_oracle"]
    assert events[-1]["say"].endswith("Je propose : relancer avec 6 actions.")


def test_alfred_site_hors_du_terrain_la_ligne_a_copier(pepins):
    _, events = lancer(pepins, AILLEURS)
    (solution,) = events[-1]["solutions"]
    assert solution == {"code": "ajouter_site", "applicable": False, "source": "programme",
                        "constat": "L'agent s'est arrêté à la porte de ailleurs.test : ce site n'est pas écrit dans le cas.",
                        "proposition": solutions.AJOUTER_SITE, "a_copier": "Le test passe aussi par https://ailleurs.test"}
    assert events[-1]["say"].endswith("Ma proposition est à l'écran.")


def test_alfred_navigateur_absent_la_commande(pepins, monkeypatch):
    def panne(*args, **kwargs):
        raise RuntimeError("Firefox n'est pas installé pour Playwright. Installe-le une fois avec : python -m playwright install firefox")

    monkeypatch.setattr(alfred_missions, "run_case", panne)
    depart, events = lancer(pepins, LONG)
    fin_ = events[-1]
    assert fin_["type"] == "fault" and fin_["solutions"] == [
        {"code": "navigateur_absent", "constat": "Le navigateur Firefox n'est pas installé pour Playwright.",
         "proposition": "Lancer cette commande dans le terminal, puis relancer la mission.", "applicable": False,
         "a_copier": "python -m playwright install firefox", "source": "programme"}]


def test_alfred_navigateur_absent_celui_de_la_mission(pepins, monkeypatch):
    """Le message de Playwright ne nomme pas toujours le navigateur : c'est celui de la mission qu'il faut installer."""
    def panne(*args, **kwargs):
        raise RuntimeError("BrowserType.launch: Executable doesn't exist at C:\\ms-playwright\\webkit-2105\\Playwright.exe")

    monkeypatch.setattr(alfred_missions, "run_case", panne)
    _, events = lancer(pepins, LONG, navigateur="webkit")
    (solution,) = events[-1]["solutions"]
    assert solution["a_copier"] == "python -m playwright install webkit" and "WebKit" in solution["constat"]


def test_alfred_erreur_inattendue_relancer_une_fois(pepins, monkeypatch):
    def panne(*args, **kwargs):
        raise RuntimeError("disque plein")

    vrai = alfred_missions.run_case
    monkeypatch.setattr(alfred_missions, "run_case", panne)
    depart, events = lancer(pepins, LONG)
    (solution,) = events[-1]["solutions"]
    assert events[-1]["type"] == "fault" and solution["code"] == "relancer" and solution["applicable"] is True
    applique, suite = lancer(pepins, LONG, solution={"mission": depart["id"], "code": "relancer"})
    assert applique["say"] == "J'applique la solution : relancer."
    assert suite[-1]["type"] == "fault" and suite[-1]["solutions"] == []  # l'erreur est revenue : Alfred ne relance pas en boucle
    monkeypatch.setattr(alfred_missions, "run_case", vrai)
    assert lancer(pepins, LONG)[1][-1]["status"] == "BLOQUE"


def test_alfred_suite_de_relances_chaque_solution_une_seule_fois(pepins, monkeypatch):
    """Panne, puis relance, puis limite d'actions, puis panne encore : « relancer » a déjà servi dans cette suite."""
    def panne(*args, **kwargs):
        raise RuntimeError("disque plein")

    vrai = alfred_missions.run_case
    monkeypatch.setattr(alfred_missions, "run_case", panne)
    premiere, _ = lancer(pepins, SANS_FIN)
    monkeypatch.setattr(alfred_missions, "run_case", vrai)
    deuxieme, events = lancer(pepins, SANS_FIN, solution={"mission": premiere["id"], "code": "relancer"})
    assert [s["code"] for s in events[-1]["solutions"]] == ["plus_d_actions"]
    assert ("| Solution appliquée | Relancer. Si l'erreur revient, le détail affiché dit où chercher. Pépin d'avant : Une erreur "
            "inattendue a interrompu la mission. |") in request(pepins, "GET", events[-1]["files"]["rapport"])[1].decode()
    monkeypatch.setattr(alfred_missions, "run_case", panne)
    _, events = lancer(pepins, SANS_FIN, solution={"mission": deuxieme["id"], "code": "plus_d_actions"})
    assert events[0]["note"] == "Solution appliquée : relancer avec 6 actions." and events[0]["max_steps"] == 6
    assert events[-1]["type"] == "fault" and events[-1]["solutions"] == []


def test_alfred_session_manquante_les_solutions_sont_pour_le_cas_demande(pepins, demo_url):
    """Alfred joue d'abord le cas qui enregistre la session. Les solutions, elles, valent pour le cas que le testeur a demandé."""
    pepins.missions.max_steps = 20
    for code in ("CT-95", "CT-96"):
        source = next(DEMO.glob(f"{code}_*.md"))
        (pepins.cases_dir / "demo" / source.name).write_text(
            source.read_text(encoding="utf-8").replace("http://localhost:8000", demo_url), encoding="utf-8")
    scenario_95 = (DEMO / "scenario_CT-95.json").read_text(encoding="utf-8")
    (pepins.cases_dir / "demo" / "scenario_CT-95.json").write_text(scenario_95, encoding="utf-8")
    (pepins.cases_dir / "demo" / "scenario_CT-96.json").write_text(json.dumps([fin("BLOQUE", "Je ne trouve pas l'espace client.")]),
                                                                  encoding="utf-8")
    ct96 = "demo/CT-96_demo_espace_client_sans_connexion.md"
    depart, prealable = lancer(pepins, ct96)
    assert prealable[-1]["status"] == "PASS" and prealable[-1]["solutions"] == []
    demande = read_events(pepins, prealable[-1]["serie"]["suivante"])
    assert demande[-1]["status"] == "BLOQUE" and [s["code"] for s in demande[-1]["solutions"]] == ["a_l_ecran"]
    assert "Je propose : relancer en montrant la fenêtre du navigateur, pour voir où l'agent bute." in demande[-1]["say"]

    # Le cas joué d'abord se bloque : la série s'arrête, et Alfred ne propose pas de relancer un cas que le testeur n'a pas choisi
    for fichier in (pepins.cases_dir.parent / "sessions").glob("*"):
        fichier.unlink()
    (pepins.cases_dir / "demo" / "scenario_CT-95.json").write_text(json.dumps([fin("BLOQUE", "Je ne trouve pas le formulaire.")]),
                                                                  encoding="utf-8")
    _, prealable = lancer(pepins, ct96)
    assert prealable[-1]["status"] == "BLOQUE" and prealable[-1]["solutions"] == []
    assert prealable[-1]["serie"]["suivante"] is None and "Je propose" not in prealable[-1]["say"]


def test_alfred_dans_une_serie_pas_de_solution_a_chaque_passage(pepins):
    """Stabilité : les passages s'enchaînent tout seuls. Proposer de relancer entre deux passages n'aurait pas de sens."""
    status, data = request(pepins, "POST", "/api/stabilite", {"case": LONG, "provider": "scripted", "fois": 3, "pause": 0})
    assert status == 201, data
    suivante, passages = data["id"], []
    while suivante:
        passages.append(read_events(pepins, suivante)[-1])
        suivante = passages[-1]["serie"]["suivante"]
    assert len(passages) == 3
    for passage in passages:
        assert passage["status"] == "BLOQUE" and passage["solutions"] == []
        assert "Je propose" not in passage["say"] and "Ma proposition" not in passage["say"]


def test_phrases_des_solutions():
    plus = Solution("plus_d_actions", "Le test s'est arrêté à la limite de 20 actions, sans avoir conclu.", "Relancer avec 40 actions.",
                    {"max_steps": 40})
    conseil = Solution("conseil", "Le libellé a changé", "Mettre à jour l'étape 1", None, "", "ia")
    assert narration.solution_speech(plus) == "J'applique la solution : relancer avec 40 actions."
    panne = solutions.pour_une_panne("RuntimeError : disque plein")[0]  # « Relancer. Si l'erreur revient... » : le geste seul
    assert narration.solution_speech(panne) == "J'applique la solution : relancer."
    assert narration.solution_note(panne) == "Solution appliquée : relancer."
    assert narration.proposal_speech([panne]) == "Je propose : relancer."
    assert narration.solution_note(plus) == "Solution appliquée : relancer avec 40 actions."
    assert narration.solution_trace(plus) == ("Relancer avec 40 actions. Pépin d'avant : Le test s'est arrêté à la limite de "
                                              "20 actions, sans avoir conclu.")
    assert narration.proposal_speech([plus, conseil]) == "Je propose : relancer avec 40 actions."
    assert narration.proposal_speech([conseil, plus]) == "Je propose : relancer avec 40 actions."  # la première qui s'applique
    assert narration.proposal_speech([conseil]) == ""  # l'avis de l'IA seul : le verdict le dit déjà, rien de plus à annoncer
    manuelle = Solution("cas_trop_long", "Même avec 40 actions, le test ne conclut pas.", solutions.REVOIR)
    assert narration.proposal_speech([manuelle]) == "Ma proposition est à l'écran."
    assert narration.proposal_speech([conseil, manuelle]) == "Ma proposition est à l'écran."
    assert narration.proposal_speech([manuelle, plus]) == "Je propose : relancer avec 40 actions."  # celle qui s'applique d'un clic
    assert narration.proposal_speech([]) == ""
    # Dit à voix haute : le geste, sans l'explication qui suit les deux-points (elle est à l'écran)
    pause = Solution("avec_pause", "x", "Relancer avec une pause de 2 secondes entre les actions : la page a peut-être besoin de temps.",
                     {"pause_s": 2.0})
    assert narration.proposal_speech([pause]) == "Je propose : relancer avec une pause de 2 secondes entre les actions."
    assert narration.solution_note(pause) == "Solution appliquée : relancer avec une pause de 2 secondes entre les actions."
    assert narration.solution_trace(pause).startswith("Relancer avec une pause de 2 secondes entre les actions : la page a peut-être")
    longue = Solution("relancer", "x", "Relancer " + "encore et " * 12 + "encore.", {})
    assert narration.proposal_speech([longue]) == "Ma proposition est à l'écran."  # trop longue pour être dite


# --- Dans la page ----------------------------------------------------------------------------------


def test_interface_ce_que_je_propose_puis_appliquer(pepins, pw_page):
    pw_page.goto(pepins.url)
    pw_page.click("text=Parcours long")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    bloc = pw_page.locator("#verdict .solutions")
    expect(bloc.locator(".solutions-titre")).to_have_text("Ce que je propose", timeout=40_000)
    expect(pw_page.locator(".verdict-mot")).to_have_text("Bloqué")
    expect(bloc.locator(".solution")).to_have_count(1)
    expect(bloc.locator(".solution-constat")).to_have_text("Le test s'est arrêté à la limite de 3 actions, sans avoir conclu.")
    expect(bloc.locator(".solution-proposition")).to_have_text("Relancer avec 6 actions.")
    expect(bloc.locator(".solution-source")).to_have_count(0)  # reconnu par le programme : pas d'étiquette « Avis de l'IA »
    expect(bloc.locator(".solution-copie")).to_have_count(0)
    bloc.get_by_role("button", name="Appliquer").click()
    expect(pw_page.locator(".note-journal").first).to_have_text("Solution appliquée : relancer avec 6 actions.", timeout=15_000)
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=40_000)
    expect(pw_page.locator("#verdict .solutions")).to_have_count(0)  # test réussi : plus rien à proposer


def test_interface_deux_solutions_le_bon_bouton_applique_la_bonne(pepins, pw_page):
    """Limite d'actions et Oracle interdit : deux solutions. Le second bouton applique la seconde."""
    pw_page.goto(pepins.url)
    pw_page.click("text=Images à vérifier")
    pw_page.fill("#option-pause", "0")
    pw_page.uncheck("#option-oracle")
    pw_page.click("#bouton-lancer")
    cartes = pw_page.locator("#verdict .solution")
    expect(cartes).to_have_count(2, timeout=40_000)
    assert [carte.get_attribute("data-code") for carte in cartes.all()] == ["plus_d_actions", "avec_oracle"]
    expect(cartes.locator(".solution-constat")).to_have_count(2)  # deux pépins différents : chacun son constat
    cartes.nth(1).get_by_role("button", name="Appliquer").click()
    expect(pw_page.locator(".note-journal").first).to_have_text("Solution appliquée : relancer avec Oracle.", timeout=15_000)
    expect(pw_page.locator("#option-oracle")).not_to_be_checked()  # le réglage du testeur n'a pas bougé : la solution vaut pour cette relance


def test_interface_un_pepin_deux_solutions_le_constat_une_seule_fois(pepins, pw_page):
    pepins.missions.max_steps = 10
    pw_page.goto(pepins.url)
    pw_page.click("text=Bouton introuvable")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    cartes = pw_page.locator("#verdict .solution")
    expect(cartes).to_have_count(3, timeout=40_000)
    assert [carte.get_attribute("data-code") for carte in cartes.all()] == ["avec_pause", "a_l_ecran", "autre_modele"]
    expect(cartes.locator(".solution-constat")).to_have_count(1)  # trois façons d'en sortir, un seul pépin
    expect(cartes.nth(0).locator(".solution-constat")).to_contain_text("L'agent a répété 3 fois la même action, qui échoue. Dernière erreur : ")
    expect(cartes.get_by_role("button", name="Appliquer")).to_have_count(2)  # changer de modèle se fait dans les réglages
    expect(cartes.nth(2).get_by_role("button")).to_have_count(0)


def test_interface_ligne_a_copier_sans_bouton_appliquer(pepins, pw_page):
    pw_page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    pw_page.goto(pepins.url)
    pw_page.click("text=Vers un autre site")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    solution = pw_page.locator("#verdict .solution")
    expect(solution.locator(".solution-copie")).to_have_text("Le test passe aussi par https://ailleurs.test", timeout=40_000)
    expect(solution.get_by_role("button", name="Appliquer")).to_have_count(0)  # élargir le terrain : un geste du testeur
    solution.get_by_role("button", name="Copier").click()
    expect(solution.get_by_role("button", name="Copié")).to_be_visible()
    assert pw_page.evaluate("navigator.clipboard.readText()") == "Le test passe aussi par https://ailleurs.test"


def test_interface_conseil_de_l_ia_et_texte_inoffensif(pepins, pw_page, monkeypatch):
    """Le conseil du diagnostic est étiqueté ; un texte écrit par un modèle reste du texte dans la page."""
    diagnostic = {"raw": json.dumps({"nature": "test", "gravite": "mineure", "titre": "Le bouton <img src=x onerror=alert(1)> manque",
                                     "explication": "La page a changé.", "suggestion": "Mettre à jour <b>l'étape 1</b> du cas."})}
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    monkeypatch.setattr(alfred_server, "make_provider",
                        lambda nom: FauxGemini([fin("BLOQUE", "Je ne trouve pas le bouton."), diagnostic]))
    alertes = []
    pw_page.on("dialog", lambda fenetre: (alertes.append(fenetre.message), fenetre.dismiss()))
    pw_page.goto(pepins.url)
    pw_page.click("text=Parcours long")
    pw_page.click("label:has-text('Gemini')")
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    solution = pw_page.locator("#verdict .solution")
    expect(solution.locator(".solution-source")).to_have_text("Avis de l'IA", timeout=40_000)
    expect(solution.locator(".solution-proposition")).to_have_text("Mettre à jour <b>l'étape 1</b> du cas.")
    # Le titre du diagnostic est déjà écrit juste au-dessus, dans le verdict : l'encadré ne le répète pas
    expect(pw_page.locator("#verdict .verdict-diagnostic")).to_contain_text("Le bouton <img src=x onerror=alert(1)> manque")
    expect(solution.locator(".solution-constat")).to_have_count(0)
    expect(pw_page.locator("#verdict img, #verdict b")).to_have_count(0)
    expect(solution.get_by_role("button")).to_have_count(0)  # un conseil : rien à appliquer, rien à copier
    assert alertes == []


def test_interface_les_textes_d_une_solution_restent_du_texte(pepins, pw_page, monkeypatch):
    """Un constat peut citer une erreur venue de la page testée : ni balise, ni script ne passent dans l'encadré."""
    def panne(*args, **kwargs):
        raise RuntimeError("panne")

    piege = Solution("relancer", "<img src=x onerror=alert(1)> a coincé.", "Relancer <b>vite</b>.", {}, "<i>ligne</i> à copier")
    monkeypatch.setattr(alfred_missions, "run_case", panne)
    monkeypatch.setattr(alfred_missions, "pour_une_panne", lambda *args, **kwargs: [piege])
    alertes = []
    pw_page.on("dialog", lambda fenetre: (alertes.append(fenetre.message), fenetre.dismiss()))
    pw_page.goto(pepins.url)
    pw_page.click("text=Parcours long")
    pw_page.click("#bouton-lancer")
    solution = pw_page.locator("#verdict .solution")
    expect(solution.locator(".solution-constat")).to_have_text("<img src=x onerror=alert(1)> a coincé.", timeout=40_000)
    expect(solution.locator(".solution-proposition")).to_have_text("Relancer <b>vite</b>.")
    expect(solution.locator(".solution-copie")).to_have_text("<i>ligne</i> à copier")
    expect(solution.locator("img, b, i")).to_have_count(0)
    expect(solution.get_by_role("button", name="Appliquer")).to_be_visible()
    assert solution.get_attribute("data-code") == "relancer" and alertes == []


def test_interface_navigateur_absent_la_commande_a_copier(pepins, pw_page, monkeypatch):
    def panne(*args, **kwargs):
        raise RuntimeError("Chromium n'est pas installé pour Playwright. Installe-le une fois avec : python -m playwright install chromium")

    monkeypatch.setattr(alfred_missions, "run_case", panne)
    pw_page.goto(pepins.url)
    pw_page.click("text=Parcours long")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Erreur", timeout=40_000)
    solution = pw_page.locator("#verdict .solution")
    expect(solution.locator(".solution-constat")).to_have_text("Le navigateur Chromium n'est pas installé pour Playwright.")
    expect(solution.locator(".solution-copie")).to_have_text("python -m playwright install chromium")
    expect(solution.get_by_role("button", name="Copier")).to_be_visible()
