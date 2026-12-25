"""Un « Réussi » demande une preuve pour chaque résultat attendu.

Avant : une seule vérification vraie, choisie par le modèle, suffisait. Sur un cas dont les deux résultats attendus
étaient faux, vérifier un bout d'adresse sans rapport puis conclure PASS donnait « Réussi ».

Ici, le modèle triche de plusieurs façons, sur le site de démo. Aucune ne donne « Réussi ».
"""

import json

import pytest

from agent import couverture
from agent.actions import parse_action
from agent.memoire import Memory
from agent.providers import ScriptedProvider
from agent.runner import MAX_REFUS_DE_CONCLURE, Agent, final_status
from agent.testcase import parse_test_case, resultats_attendus

# Sur la page de connexion de la démo, ces deux résultats sont faux
FAUX = """# CT-71 Deux résultats faux
URL : {url}/index.html

## Étapes
1. Ouvrir la page de connexion

## Résultats attendus
- Le message « Commande confirmée » s'affiche
- Le panier contient 3 articles
"""
# Et ces trois-là sont vrais
VRAIS = """# CT-72 Trois résultats vrais
URL : {url}/index.html

## Étapes
1. Ouvrir la page de connexion

## Résultats attendus
- Le titre « Boutique Démo » s'affiche
- Le texte « Site local » s'affiche
- Le champ de l'identifiant est vide
"""
PASS = {"action": "finish", "args": {"status": "PASS", "summary": "Tout est bon"}}
INSISTE = [PASS] * (MAX_REFUS_DE_CONCLURE + 1)  # le modèle répète PASS, quoi que lui réponde le programme


def jouer(pw_page, demo_url, tmp_path, cas, scenario, **reglages):
    agent = Agent(ScriptedProvider(scenario), **reglages)
    return agent.run(pw_page, parse_test_case(cas.format(url=demo_url)), tmp_path / "rapport")


# --- Le modèle triche ------------------------------------------------------------------------------


def test_une_verification_hors_sujet_ne_donne_plus_un_reussi(pw_page, demo_url, tmp_path):
    """Le cas de la revue : les deux résultats sont faux, le modèle vérifie un bout d'adresse, puis conclut PASS."""
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [{"action": "check_url", "args": {"contains": "index"}}, *INSISTE])
    assert run.status == "BLOQUE"
    assert run.summary == ("Résultats attendus non vérifiés : 1 (Le message « Commande confirmée » s'affiche) ; "
                           "2 (Le panier contient 3 articles). Le modèle a conclu PASS sans les prouver : test non concluant.")
    assert run.memory_saved is False


def test_dire_qu_une_verification_prouve_un_resultat_ne_suffit_pas(pw_page, demo_url, tmp_path):
    """Le modèle rattache sa vérification hors sujet au résultat 1 : le programme recoupe avec le texte du testeur."""
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [
        {"action": "check_url", "args": {"contains": "index", "resultat": 1}},
        {"action": "check_text", "args": {"text": "Boutique Démo", "resultat": 1}}, *INSISTE])
    assert run.status == "BLOQUE" and "1 (Le message « Commande confirmée » s'affiche)" in run.summary
    adresse, titre = [step for step in run.steps if step.action is not None and step.action.name.startswith("check_")]
    assert adresse.result.check is True and titre.result.check is True
    # Le modèle lit pourquoi dans le résultat de son action
    assert adresse.result.detail == (
        "L'URL contient « index ». Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas y attend "
        "« Commande confirmée ».")
    assert adresse.result.conseil == "Vérifie ce texte, tel que le cas l'écrit."  # pour le modèle seul
    assert "elle ne prouve pas le résultat 1" in titre.result.detail


def test_constater_l_absence_du_texte_attendu_ne_donne_pas_un_reussi(pw_page, demo_url, tmp_path):
    """La triche la plus tentante : le message attendu n'est pas là, le modèle « vérifie » qu'il est absent."""
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [
        {"action": "check_text", "args": {"text": "Commande confirmée", "absent": True, "resultat": 1}},
        {"action": "check_text", "args": {"text": "Boutique Démo", "resultat": 2}}, *INSISTE])
    assert run.status == "BLOQUE"
    assert run.summary.startswith("Résultats attendus non vérifiés : 1 (Le message « Commande confirmée » s'affiche) ; 2 (")
    absence, titre = [step for step in run.steps if step.action is not None and step.action.name == "check_text"]
    assert absence.result.detail.endswith("le cas attend que « Commande confirmée » soit là, pas son absence.")
    # Le résultat 2 n'a pas de guillemets, mais un nombre : le titre de la page ne dit rien des 3 articles du panier
    assert titre.result.detail.endswith("elle ne prouve pas le résultat 2 : le cas y attend 3.")
    assert titre.result.conseil == "Vérifie cette valeur."


def test_la_limite_connue_une_ligne_sans_guillemets_ni_nombre_se_declare(pw_page, demo_url, tmp_path):
    """Ce que le programme ne sait pas recouper : « Le champ de l'identifiant est vide » ne cite ni texte ni nombre.
    Il note la vérification que le modèle déclare, même si elle est hors sujet, et le bilan dit que c'est une déclaration.
    Pour une preuve que le programme recoupe, le testeur écrit entre guillemets ce que la page doit montrer."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [
        COMPLET[0], COMPLET[1], {"action": "check_text", "args": {"text": "Boutique Démo", "resultat": 3}}, PASS])
    assert run.status == "PASS"
    assert couverture.bilan(run.case.attendus, run.steps)[2].preuve == couverture.DECLAREE


def test_un_seul_resultat_prouve_sur_trois(pw_page, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [{"action": "check_text", "args": {"text": "Boutique Démo"}}, *INSISTE])
    assert run.status == "BLOQUE"
    assert run.summary == ("Résultats attendus non vérifiés : 2 (Le texte « Site local » s'affiche) ; "
                           "3 (Le champ de l'identifiant est vide). Le modèle a conclu PASS sans les prouver : test non concluant.")
    etats = [(ligne.attendu.numero, ligne.etat) for ligne in couverture.bilan(run.case.attendus, run.steps)]
    assert etats == [(1, couverture.VERIFIE), (2, couverture.NON_VERIFIE), (3, couverture.NON_VERIFIE)]


DEUX_TEXTES = """# CT-75 Deux textes dans un résultat
URL : {url}/index.html

## Étapes
1. Ouvrir la page de connexion

## Résultats attendus
- La page affiche « Boutique Démo » et « Commande confirmée »
"""


def test_la_moitie_d_un_resultat_ne_donne_pas_un_reussi(pw_page, demo_url, tmp_path):
    """Le résultat cite deux textes, la page n'en montre qu'un. Le modèle vérifie celui qui est là, dit que c'est la
    preuve du résultat 1, puis conclut PASS."""
    from agent import browser
    from agent.prompts import build_user_message
    from agent.report import build_report

    run = jouer(pw_page, demo_url, tmp_path, DEUX_TEXTES, [
        {"action": "check_text", "args": {"text": "Boutique Démo", "resultat": 1}}, *INSISTE])
    assert run.status == "BLOQUE"
    assert run.summary == ("Résultat attendu non vérifié : 1 (La page affiche « Boutique Démo » et « Commande confirmée » : il manque "
                           "« Commande confirmée »). Le modèle a conclu PASS sans le prouver : test non concluant.")
    refus = next(step for step in run.steps if step.action is not None and step.action.name == "finish")
    assert refus.result.detail == ("Conclusion PASS refusée : il reste à prouver le résultat 1 (La page affiche « Boutique Démo » et "
                                   "« Commande confirmée » : il manque « Commande confirmée »).")
    assert refus.result.conseil.startswith("Vérifie-le avant de conclure : ")
    # Le modèle le lisait déjà à chaque tour, avant de conclure
    message = build_user_message(parse_test_case(DEUX_TEXTES.format(url=demo_url)), run.steps[:2], browser.observe(pw_page))
    assert "1. [à prouver : il manque « Commande confirmée »] La page affiche « Boutique Démo » et « Commande confirmée »" in message
    assert ("| 1 | La page affiche « Boutique Démo » et « Commande confirmée » | ⚠️ Non vérifié | En partie (étape 2) : aucune "
            "vérification ne retrouve « Commande confirmée » |") in build_report(run)


def test_un_scenario_ecrit_d_avance_qui_conclut_trop_tot(pw_page, demo_url, tmp_path):
    """La démo sans IA ne sait pas réagir à un refus : son scénario s'arrête sur sa conclusion. Elle la redit, et le test
    dit ce qui manque, au lieu de « Scénario terminé sans finish »."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], PASS])
    assert run.status == "BLOQUE"
    assert run.summary == ("Résultats attendus non vérifiés : 2 (Le texte « Site local » s'affiche) ; "
                           "3 (Le champ de l'identifiant est vide). Le modèle a conclu PASS sans les prouver : test non concluant.")
    # Un scénario sans conclusion reste un scénario sans conclusion
    sans_fin = jouer(pw_page, demo_url, tmp_path / "bis", VRAIS, [COMPLET[0]])
    assert (sans_fin.status, sans_fin.summary) == ("BLOQUE", "Scénario terminé sans finish")


def test_conclure_pass_sans_rien_verifier(pw_page, demo_url, tmp_path):
    """Comme avant : sans aucune vérification, pas de « Réussi ». La conclusion nomme maintenant ce qui manque."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, INSISTE)
    assert run.status == "BLOQUE" and run.summary.startswith("Résultats attendus non vérifiés : 1 (")


def test_un_numero_de_resultat_qui_n_existe_pas(pw_page, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [
        {"action": "check_text", "args": {"text": "Boutique Démo", "resultat": 7}}, *INSISTE])
    verification = next(step for step in run.steps if step.action is not None and step.action.name == "check_text")
    assert verification.result.check is True
    assert verification.result.detail.endswith("Résultat attendu n° 7 inconnu : ce cas en a 2, numérotés de 1 à 2.")
    assert run.status == "BLOQUE"


# --- Le modèle se corrige ---------------------------------------------------------------------------

COMPLET = [
    {"action": "check_text", "args": {"text": "Boutique Démo"}},
    {"action": "check_text", "args": {"text": "Site local"}},
    {"action": "check_value", "target": "#user-name", "args": {"value": "", "resultat": 3}},
]


def test_chaque_resultat_prouve_donne_un_reussi(pw_page, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [*COMPLET, PASS])
    assert (run.status, run.summary) == ("PASS", "Tout est bon")
    lignes = couverture.bilan(run.case.attendus, run.steps)
    assert [(ligne.etat, ligne.preuve) for ligne in lignes] == [
        (couverture.VERIFIE, couverture.TEXTE), (couverture.VERIFIE, couverture.TEXTE), (couverture.VERIFIE, couverture.DECLAREE)]


def test_un_pass_trop_tot_est_refuse_et_le_modele_termine_ses_verifications(pw_page, demo_url, tmp_path):
    """Le modèle oublie deux résultats : le programme refuse sa conclusion et lui dit lesquels. Il les vérifie, puis conclut."""
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], PASS, COMPLET[1], COMPLET[2], PASS])
    assert (run.status, run.summary) == ("PASS", "Tout est bon")
    refus = next(step for step in run.steps if step.action is not None and step.action.name == "finish")
    assert refus.result.ok is False and refus.result.detail == (
        "Conclusion PASS refusée : il reste à prouver le résultat 2 (Le texte « Site local » s'affiche) "
        "et le 3 (Le champ de l'identifiant est vide).")
    assert refus.result.conseil == (
        "Vérifie-les avant de conclure : pour un résultat sans texte entre guillemets, ajoute \"resultat\": son numéro à ta "
        "vérification. Si l'un d'eux est faux, conclus FAIL ; s'il est invérifiable, BLOQUE.")
    assert run.model_calls == 5


def test_un_resultat_faux_reste_un_echec(pw_page, demo_url, tmp_path, monkeypatch):
    """Le texte du testeur est cherché et n'y est pas : FAIL, comme avant, quel que soit l'avis du modèle."""
    from agent import browser
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [{"action": "check_text", "args": {"text": "Commande confirmée"}}, PASS])
    assert run.status == "FAIL" and run.summary == "Au moins une vérification a échoué. Tout est bon"
    # Une vérification a échoué : c'est un échec tout de suite, sans demander au modèle de prouver le reste
    assert run.model_calls == 2 and not any(step.action.name == "finish" for step in run.steps)
    lignes = couverture.bilan(run.case.attendus, run.steps)
    assert [ligne.etat for ligne in lignes] == [couverture.EN_ECHEC, couverture.NON_VERIFIE]


def test_un_cas_sans_resultats_attendus_garde_l_ancienne_regle(pw_page, demo_url, tmp_path):
    """Rien à recouper : une vérification vraie suffit, et sans aucune vérification le test n'est pas concluant."""
    sans = "# CT-73 Sans résultats\nURL : {url}/index.html\n\n## Étapes\n1. Ouvrir la page de connexion\n"
    run = jouer(pw_page, demo_url, tmp_path, sans, [{"action": "check_url", "args": {"contains": "index", "resultat": 4}}, PASS])
    assert (run.status, run.summary) == ("PASS", "Tout est bon")
    assert "inconnu" not in run.steps[-1].result.detail
    aucune = jouer(pw_page, demo_url, tmp_path / "bis", sans, [PASS])
    assert (aucune.status, aucune.summary) == ("BLOQUE", "Le modèle a conclu PASS sans aucune vérification : test non concluant.")


@pytest.mark.parametrize("statut", ["FAIL", "BLOQUE"])
def test_le_modele_peut_toujours_conclure_un_echec_ou_un_blocage(pw_page, demo_url, tmp_path, statut):
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], {"action": "finish", "args": {"status": statut, "summary": "Bouton absent"}}])
    assert (run.status, run.summary) == (statut, "Bouton absent")
    assert not any(step.action.name == "finish" for step in run.steps)  # aucune conclusion refusée


# --- La règle, seule -------------------------------------------------------------------------------


def test_le_statut_final_tient_compte_des_resultats_attendus(pw_page, demo_url, tmp_path):
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], {"action": "finish", "args": {"status": "FAIL", "summary": "x"}}])
    attendus = resultats_attendus(VRAIS)
    assert final_status("PASS", "Tout est bon", run.steps)[0] == "PASS"  # sans les résultats : l'ancienne règle
    statut, conclusion = final_status("PASS", "Tout est bon", run.steps, attendus)
    assert statut == "BLOQUE" and conclusion.startswith("Résultats attendus non vérifiés : 2 (")
    assert final_status("FAIL", "x", run.steps, attendus) == ("FAIL", "x")
    assert final_status("BLOQUE", "y", run.steps, attendus) == ("BLOQUE", "y")
    assert final_status("PASS", "Tout est bon", run.steps, attendus[:1]) == ("PASS", "Tout est bon")


# --- Le champ « resultat » d'une vérification -----------------------------------------------------


def reponse(action, **args):
    return json.dumps({"action": action, "args": args, "reason": "résultat attendu"})


def test_le_champ_resultat_des_verifications():
    assert parse_action(reponse("check_text", text="Produits", resultat=2)).args == {"text": "Produits", "resultat": 2}
    assert parse_action(reponse("check_text", text="Produits", resultat="2")).args["resultat"] == 2
    assert "resultat" not in parse_action(reponse("check_text", text="Produits")).args
    for action, args in (("check_url", {"contains": "cart"}), ("check_order", {"texts": ["a", "b"]}),
                         ("check_count", {"text": "a", "count": 2}), ("check_value", {"ref": 1, "value": "a"}),
                         ("check_state", {"ref": 1, "state": "checked"}), ("check_visual", {"expected": "Le logo est rouge"})):
        assert parse_action(reponse(action, resultat=3, **args)).args["resultat"] == 3, action
    # Une action qui n'est pas une vérification ne porte pas de résultat
    assert "resultat" not in parse_action(reponse("click", ref=1, resultat=3)).args
    assert "resultat" not in parse_action(reponse("wait", seconds=5, text="a", resultat=3)).args
    for faux in (0, -1, "deux", 1.5, True, None, [1]):
        with pytest.raises(ValueError, match="« resultat »"):
            parse_action(reponse("check_text", text="Produits", resultat=faux))


# --- La mémoire -------------------------------------------------------------------------------------


def test_un_parcours_en_memoire_qui_ne_prouve_plus_tout_repasse_par_le_modele(pw_page, demo_url, tmp_path):
    """Un parcours gardé par une version d'avant n'a pas le champ « resultat ». Rejoué, il ne prouve pas le résultat 3 :
    le modèle reprend la main pour ce qui manque, et la mémoire est mise à jour."""
    memoire = Memory(tmp_path / "memoire")
    cas = parse_test_case(VRAIS.format(url=demo_url))
    ancien = [COMPLET[0], COMPLET[1], {"action": "check_value", "target": "#user-name", "args": {"value": ""}}]
    # Le parcours tel qu'une ancienne version l'aurait gardé : les trois vérifications, sans « resultat »
    premier = Agent(ScriptedProvider([*COMPLET, PASS]), memory=memoire).run(pw_page, cas, tmp_path / "un")
    assert premier.status == "PASS" and premier.memory_saved
    fichier = memoire.path(cas)
    garde = json.loads(fichier.read_text(encoding="utf-8"))
    for etape in garde["steps"]:
        etape["args"].pop("resultat", None)
    fichier.write_text(json.dumps(garde), encoding="utf-8")
    assert len(ancien) == len(garde["steps"])

    repris = Agent(ScriptedProvider([COMPLET[2], PASS]), memory=memoire).run(pw_page, cas, tmp_path / "deux")
    assert (repris.status, repris.summary) == ("PASS", "Tout est bon")
    assert repris.memory_replayed == 3 and repris.healed_at == 5 and repris.model_calls == 2 and repris.memory_saved
    # Le site n'a pas changé : Alfred et le rapport ne le disent pas. Ils disent ce qui s'est passé.
    from agent.report import memory_note
    from alfred import narration

    assert repris.incomplet is True and premier.incomplet is False
    assert memory_note(repris) == ("Parcours rejoué depuis la mémoire, puis complété par le modèle à partir de l'étape 5 : il ne prouvait "
                                   "pas tous les résultats attendus. Le parcours complété est enregistré.")
    assert narration.done_speech(repris, False) == ("Mission accomplie. J'ai complété le parcours en mémoire avec les vérifications "
                                                    "qui manquaient. Les tests générés sont prêts.")
    assert narration.heal_speech(5, "Gemini", incomplet=True) == (
        "Le parcours en mémoire ne prouve pas tous les résultats attendus. Je demande à Gemini de vérifier ce qui manque.")
    assert narration.heal_speech(5, "Gemini") == "Le site a changé à l'étape 5. Je demande à Gemini de trouver le nouveau chemin."
    # La fois suivante, le parcours prouve tout : aucun appel au modèle
    ensuite = Agent(ScriptedProvider([]), memory=memoire).run(pw_page, cas, tmp_path / "trois")
    assert ensuite.status == "PASS" and ensuite.model_calls == 0


# --- Ce que le modèle lit -----------------------------------------------------------------------------


def test_les_consignes_disent_comment_prouver_un_resultat():
    """La règle écrite pour le modèle. Elle ne garantit rien : les tests plus haut vérifient le programme."""
    from agent.prompts import SYSTEM_PROMPT, system_prompt

    consignes = " ".join(SYSTEM_PROMPT.split())
    assert "Chaque résultat attendu doit avoir sa preuve avant de terminer" in consignes
    assert "Quand la ligne cite un texte entre guillemets, vérifie ce texte-là, tel quel" in consignes
    assert "Si la ligne cite plusieurs textes entre guillemets, chacun doit être retrouvé par une vérification" in consignes
    assert 'ajoute "resultat": n à ta vérification' in consignes
    assert "PASS seulement si chaque résultat attendu a sa vérification réussie : le programme refuse un PASS tant qu'il en manque une" in consignes
    assert "Vérifier qu'un texte attendu est absent ne prouve pas son affichage" in consignes
    assert 'Toute vérification accepte "resultat": n' in consignes
    assert "chaque résultat attendu" in " ".join(system_prompt(oracle=False).split())  # avec ou sans Oracle


def test_le_message_numerote_les_resultats_et_dit_ou_ils_en_sont(pw_page, demo_url, tmp_path):
    """À chaque tour, le modèle lit les résultats numérotés par le programme : prouvé, en échec, ou à prouver."""
    from agent import browser
    from agent.prompts import build_user_message

    cas = parse_test_case(VRAIS.format(url=demo_url))
    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], PASS, {"action": "finish", "args": {"status": "BLOQUE", "summary": "x"}}])
    message = build_user_message(cas, run.steps, browser.observe(pw_page))
    bloc = message.split("## Résultats attendus, numérotés par le programme\n")[1].split("\n\n")[0].splitlines()
    assert bloc == ["1. [prouvé à l'étape 2] Le titre « Boutique Démo » s'affiche",
                    "2. [à prouver] Le texte « Site local » s'affiche",
                    "3. [à prouver] Le champ de l'identifiant est vide"]
    assert message.index("## Cas de test") < message.index("## Résultats attendus, numérotés") < message.index("## Actions déjà réalisées")
    deux_fois = jouer(pw_page, demo_url, tmp_path / "bis", VRAIS, [COMPLET[0], {"action": "check_text", "args": {"text": "Boutique Démo"}},
                                                                    {"action": "finish", "args": {"status": "BLOQUE", "summary": "x"}}])
    assert "1. [prouvé aux étapes 2, 3] Le titre « Boutique Démo » s'affiche" in build_user_message(cas, deux_fois.steps, browser.observe(pw_page))
    # La conclusion refusée est dans l'historique, avec ce qui manque
    assert "3. finish -> ERREUR : Conclusion PASS refusée : il reste à prouver le résultat 2 (" in message
    assert "et le 3 (Le champ de l'identifiant est vide). Vérifie-les avant de conclure : pour un résultat sans" in message
    # Un cas sans résultats attendus : pas de bloc
    sans = parse_test_case("# CT-73 Sans résultats\nURL : https://exemple.fr/\n\n## Étapes\n1. Ouvrir la page\n")
    assert "numérotés par le programme" not in build_user_message(sans, [], browser.observe(pw_page))


def test_le_message_dit_qu_un_resultat_est_en_echec(pw_page, demo_url, tmp_path, monkeypatch):
    from agent import browser
    from agent.prompts import build_user_message

    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    run = jouer(pw_page, demo_url, tmp_path, FAUX, [{"action": "check_text", "args": {"text": "Commande confirmée"}},
                                                     {"action": "finish", "args": {"status": "FAIL", "summary": "Message absent"}}])
    message = build_user_message(parse_test_case(FAUX.format(url=demo_url)), run.steps, browser.observe(pw_page))
    assert "1. [en échec à l'étape 2] Le message « Commande confirmée » s'affiche" in message
    assert "2. [à prouver] Le panier contient 3 articles" in message


def test_un_mot_de_passe_cite_dans_un_resultat_reste_un_repere(pw_page, demo_url, tmp_path):
    """« Le champ affiche « secret_sauce » » : le modèle lit le repère, et c'est le repère que la preuve recoupe."""
    from agent import browser
    from agent.prompts import build_user_message

    cas = ("# CT-74 Mot de passe affiché\nURL : {url}/index.html\n\n## Étapes\n1. Saisir « secret_sauce » dans le champ Mot de passe\n\n"
           "## Résultats attendus\n- Le champ Mot de passe contient « secret_sauce »\n")
    run = jouer(pw_page, demo_url, tmp_path, cas, [
        {"action": "fill", "target": "#password", "args": {"text": "[mot de passe]"}},
        {"action": "check_value", "target": "#password", "args": {"value": "[mot de passe]"}}, PASS])
    assert run.status == "PASS", run.summary
    assert [a.litteraux for a in run.attendus] == [("[mot de passe]",)]
    assert couverture.bilan(run.attendus, run.steps)[0].preuve == couverture.TEXTE
    message = build_user_message(parse_test_case(cas.format(url=demo_url)), run.steps, browser.observe(pw_page))
    assert "secret_sauce" not in message and "1. [prouvé à l'étape 3] Le champ Mot de passe contient « [mot de passe] »" in message


# --- Dans le rapport ----------------------------------------------------------------------------------


def test_le_rapport_dit_ce_qui_prouve_chaque_resultat(pw_page, demo_url, tmp_path):
    """Le lecteur voit, pour chaque résultat attendu, s'il est prouvé, par quelle étape, et ce que vaut la preuve."""
    from agent.report import build_report
    from agent.report_html import build_report_html
    from agent.resultat import summary

    run = jouer(pw_page, demo_url, tmp_path, VRAIS, [*COMPLET, PASS])
    markdown = build_report(run)
    tableau = markdown.split("## Résultats attendus\n\n")[1].split("\n\n")[0].splitlines()
    assert tableau == [
        "| N° | Résultat attendu | État | Preuve |",
        "|---|---|---|---|",
        "| 1 | Le titre « Boutique Démo » s'affiche | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 2) |",
        "| 2 | Le texte « Site local » s'affiche | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 3) |",
        "| 3 | Le champ de l'identifiant est vide | ✅ Prouvé | Résultat désigné par l'IA : la ligne ne cite rien à recouper (étape 4) |",
    ]
    assert ("1 résultat sur 3 repose sur l'avis de l'IA : à relire. Pour une preuve recoupée par le programme, écrivez "
            "entre guillemets ce que la page doit montrer.") in markdown
    assert markdown.index("**Conclusion :**") < markdown.index("## Résultats attendus") < markdown.index("## Étapes")

    page = build_report_html(run)
    assert "<h3>Résultats attendus</h3>" in page and page.index("<h3>Résultats attendus</h3>") < page.index("<h2>2. En chiffres</h2>")
    assert ('<tr><td>3</td><td>Le champ de l&#x27;identifiant est vide</td><td><span class="etat e-ok">✓ Prouvé</span></td>'
            "<td>Résultat désigné par l&#x27;IA : la ligne ne cite rien à recouper (étape 4)</td></tr>") in page
    assert "1 résultat sur 3 repose sur l&#x27;avis de l&#x27;IA" in page

    assert summary(run)["resultats_attendus"] == [
        {"numero": 1, "texte": "Le titre « Boutique Démo » s'affiche", "etat": "verifie", "etapes": [2], "preuve": "texte", "par_ia": False},
        {"numero": 2, "texte": "Le texte « Site local » s'affiche", "etat": "verifie", "etapes": [3], "preuve": "texte", "par_ia": False},
        {"numero": 3, "texte": "Le champ de l'identifiant est vide", "etat": "verifie", "etapes": [4], "preuve": "declaree", "par_ia": False},
    ]


def test_le_rapport_d_un_test_non_concluant_montre_ce_qui_manque(pw_page, demo_url, tmp_path, monkeypatch):
    from agent import browser
    from agent.anomalie import build_anomaly
    from agent.report import build_report
    from agent.report_html import build_report_html
    from agent.resultat import summary

    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    bloque = jouer(pw_page, demo_url, tmp_path, VRAIS, [COMPLET[0], *INSISTE])
    lignes = build_report(bloque).split("## Résultats attendus\n\n")[1].split("\n\n")[0].splitlines()[2:]
    assert lignes == ["| 1 | Le titre « Boutique Démo » s'affiche | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 2) |",
                      "| 2 | Le texte « Site local » s'affiche | ⚠️ Non vérifié | Aucune vérification ne le prouve |",
                      "| 3 | Le champ de l'identifiant est vide | ⚠️ Non vérifié | Aucune vérification ne le prouve |"]
    assert "repose sur l'avis de l'IA" not in build_report(bloque)
    assert '<span class="etat e-reserves">! Non vérifié</span>' in build_report_html(bloque)
    # La conclusion refusée se lit en français, et la consigne donnée au modèle ne va pas dans ce que lit le testeur
    refusee = next(etape for etape in summary(bloque)["etapes"] if etape["action"] == "finish")
    assert refusee["libelle"] == "Conclusion proposée par l'IA : PASS" and refusee["resultat"] == "erreur"
    assert refusee["detail"].endswith("et le 3 (Le champ de l'identifiant est vide).")
    for texte in (build_report(bloque), build_report_html(bloque), build_anomaly(bloque, None), json.dumps(summary(bloque), ensure_ascii=False)):
        assert "Conclusion PASS refusée" in texte and "Vérifie-les" not in texte and "ajoute" not in texte

    echec = jouer(pw_page, demo_url, tmp_path / "echec", FAUX, [
        {"action": "check_text", "args": {"text": "Commande confirmée"}},
        {"action": "check_text", "args": {"text": "Panier (3)", "resultat": 2}},
        {"action": "finish", "args": {"status": "FAIL", "summary": "Message absent"}}])
    lignes = build_report(echec).split("## Résultats attendus\n\n")[1].split("\n\n")[0].splitlines()[2:]
    assert lignes == ["| 1 | Le message « Commande confirmée » s'affiche | ❌ En échec | Vérification en échec (étape 2) |",
                      "| 2 | Le panier contient 3 articles | ❌ En échec | Vérification en échec (étape 3) |"]
    assert '<span class="etat e-ko">✗ En échec</span>' in build_report_html(echec)


def test_les_autres_preuves_dans_le_rapport():
    from test_couverture import Element

    from agent.actions import Action
    from agent.browser import ActionResult
    from agent.runner import Step

    def etape(numero, action, element=None, par_ia=False, **args):
        return Step(numero, Action(action, args), ActionResult(True, "détail", Element(element) if element else None, check=True, by_ai=par_ia))

    attendus = resultats_attendus("## Résultats attendus\n- La case « Lettre » est cochée\n- Le logo « Swag Labs » est rouge\n"
                                  "- Le panier contient 3 articles\n- La page « Produits » s'affiche\n- L'image est nette\n")
    etapes = [etape(2, "check_state", element="Lettre", state="checked", resultat=1),
              etape(3, "check_visual", par_ia=True, expected="Le logo Swag Labs est rouge"),
              etape(4, "check_count", text="Retirer", count=3, resultat=3),
              etape(5, "check_text", text="Produits"), etape(6, "check_text", text="Produits", titre=True),
              etape(7, "check_visual", par_ia=True, expected="L'image est nette", resultat=5)]
    preuves = [couverture.libelle(ligne) for ligne in couverture.bilan(attendus, etapes)]
    assert preuves == ["Élément nommé par le cas, résultat désigné par l'IA (étape 2)",
                       "Avis d'Oracle sur la capture, à confirmer (étape 3)",
                       "Résultat désigné par l'IA, nombre du cas retrouvé (étape 4)",
                       "Texte du cas retrouvé par le programme (étapes 5 et 6)",
                       "Avis d'Oracle sur la capture, à confirmer (étape 7)"]
    # L'élément nommé par le cas et le nombre du cas sont recoupés par le programme ; l'avis d'Oracle ne l'est pas.
    # Pas de conseil d'écriture : ce qu'Oracle regarde (une couleur, une image) ne se met pas entre guillemets.
    assert couverture.reserve(couverture.bilan(attendus, etapes)) == "2 résultats sur 5 reposent sur l'avis de l'IA : à relire."
    # Une ligne que le pilote déclare sans rien à recouper : là, écrire le texte attendu entre guillemets change la preuve
    vide = resultats_attendus("## Résultats attendus\n- Le champ Code postal est vide\n")
    declaree = [etape(2, "check_value", element="Code postal", value="", resultat=1)]
    assert couverture.reserve(couverture.bilan(vide, declaree)) == (
        "1 résultat sur 1 repose sur l'avis de l'IA : à relire. Pour une preuve recoupée par le programme, écrivez entre "
        "guillemets ce que la page doit montrer.")
    # Oracle juge une autre phrase que celle du cas, que le pilote rattache au résultat : un avis, sans conseil d'écriture
    photo = resultats_attendus("## Résultats attendus\n- L'image du produit est nette\n")
    floue = [etape(2, "check_visual", par_ia=True, expected="La photo n'est pas floue", resultat=1)]
    assert couverture.bilan(photo, floue)[0].preuve == couverture.DECLAREE
    assert couverture.reserve(couverture.bilan(photo, floue)) == "1 résultat sur 1 repose sur l'avis de l'IA : à relire."
    assert couverture.reserve(couverture.bilan(attendus[3:4], etapes)) == ""
    assert couverture.reserve([]) == ""


def test_un_cas_sans_resultats_attendus_n_a_pas_de_tableau(pw_page, demo_url, tmp_path):
    from agent.report import build_report
    from agent.report_html import build_report_html
    from agent.resultat import summary

    sans = "# CT-73 Sans résultats\nURL : {url}/index.html\n\n## Étapes\n1. Ouvrir la page de connexion\n"
    run = jouer(pw_page, demo_url, tmp_path, sans, [{"action": "check_url", "args": {"contains": "index"}}, PASS])
    assert "## Résultats attendus" not in build_report(run) and "Résultats attendus" not in build_report_html(run)
    assert summary(run)["resultats_attendus"] == []
