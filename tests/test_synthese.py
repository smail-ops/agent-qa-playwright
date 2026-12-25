"""Synthèse d'une campagne pour le chef de projet : lecture des exécutions, règles du feu, page et commande."""

import json
import re
from datetime import date, datetime

import pytest

from agent.bilan import Execution, lire_executions


def ecrire(dossier, **resultat):
    """Un dossier de rapport avec son resultat.json, comme en écrit l'agent."""
    dossier.mkdir(parents=True)
    (dossier / "resultat.json").write_text(json.dumps({"statut": "PASS", **resultat}, ensure_ascii=False), encoding="utf-8")


def test_execution_sans_code_lue_pour_la_synthese(tmp_path):
    """Le bilan de campagne exige un code (CT-17) ; la synthèse prend aussi un cas qui n'a qu'un titre."""
    ecrire(tmp_path / "20261222-090000_connexion_valide", titre="Connexion valide", url="https://boutique.exemple.fr/connexion",
           priorite="haute", exigence="US-01 Connexion", fichiers={"rapport": "rapport.md", "anomalie": "anomalie.md"})
    assert lire_executions(tmp_path) == []
    (execution,) = lire_executions(tmp_path, code_obligatoire=False)
    assert (execution.titre, execution.code, execution.url) == ("Connexion valide", "", "https://boutique.exemple.fr/connexion")
    assert (execution.priorite, execution.exigence, execution.anomalie) == ("haute", "US-01 Connexion", "anomalie.md")
    assert execution.page == ""  # une exécution d'avant la page du rapport n'a que son Markdown
    assert execution.debut == datetime(2026, 12, 22, 9, 0)  # sans « debut », la date vient du nom du dossier


def test_le_point_de_recette_mene_a_la_page_du_rapport(tmp_path):
    """Un chef de projet qui clique sur « rapport » arrive sur la page mise en forme, pas sur du Markdown."""
    ecrire(tmp_path / "20261224-090000_ct-05", titre="CT-05 Aide", statut="FAIL",
           fichiers={"rapport": "rapport.md", "rapport_html": "rapport.html"})
    ecrire(tmp_path / "20261224-091000_ct-06", titre="CT-06 Contact", statut="FAIL", fichiers={"rapport": "rapport.md"})
    passages = lire_executions(tmp_path, code_obligatoire=False)
    assert [execution.page for execution in passages] == ["rapport.html", ""]
    page = synthese.rendu_html(synthese.blocs(synthetiser(passages)))
    assert '<a href="20261224-090000_ct-05/rapport.html">rapport</a>' in page
    assert '<a href="20261224-091000_ct-06/rapport.md">rapport</a>' in page


def test_le_point_de_recette_mene_a_la_page_de_la_fiche_d_anomalie(tmp_path):
    """Un PO qui clique sur « fiche d'anomalie » arrive sur la fiche mise en forme ; une exécution d'avant garde son Markdown."""
    ecrire(tmp_path / "20261225-090000_ct-05", titre="CT-05 Aide", statut="FAIL",
           fichiers={"rapport": "rapport.md", "rapport_html": "rapport.html", "anomalie": "anomalie.md", "anomalie_html": "anomalie.html"})
    ecrire(tmp_path / "20261225-091000_ct-06", titre="CT-06 Contact", statut="FAIL",
           fichiers={"rapport": "rapport.md", "rapport_html": "rapport.html", "anomalie": "anomalie.md"})
    passages = lire_executions(tmp_path, code_obligatoire=False)
    assert [execution.anomalie for execution in passages] == ["anomalie.html", "anomalie.md"]
    page = synthese.rendu_html(synthese.blocs(synthetiser(passages)))
    assert '<a href="20261225-090000_ct-05/anomalie.html">fiche d\'anomalie</a>' in page
    assert '<a href="20261225-091000_ct-06/anomalie.md">fiche d\'anomalie</a>' in page


# --- Les règles ----------------------------------------------------------------------------------

from agent import synthese  # noqa: E402
from agent.synthese import synthetiser  # noqa: E402


def execution(titre="CT-01 Connexion", statut="PASS", jour=22, heure=9, **champs) -> Execution:
    debut = datetime(2026, 12, jour, heure, 0)
    code = re.match(r"[A-Z]{2,}-\d+", titre)
    return Execution(dossier=f"{debut:%Y%m%d-%H%M%S}_{titre.split()[0].lower()}", code=code.group(0) if code else "",
                     statut=statut, titre=titre, debut=debut, **champs)


def avis(nature="bug", gravite="majeure", titre="Le total du panier est faux"):
    """Le diagnostic de l'IA sur un échec, tel qu'il est dans resultat.json."""
    return {"nature": nature, "gravite": gravite, "titre": titre, "explication": "Le total affiché ne suit pas le panier.",
            "suggestion": "Vérifier le calcul.", "sources": []}


def etats(bilan) -> dict:
    return {ligne.titre.split()[0]: ligne.etat for ligne in bilan.lignes}


def test_tous_les_cas_reussis_feu_vert():
    bilan = synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier", heure=10)])
    assert bilan.niveau == synthese.VERT
    assert bilan.phrase == "Les 2 cas joués sont réussis."
    assert bilan.reserves == []


def test_anomalie_majeure_feu_rouge():
    bilan = synthetiser([execution("CT-01 Connexion"),
                         execution("CT-02 Panier", "FAIL", diagnostic=avis("bug", "majeure"))])
    assert etats(bilan) == {"CT-01": synthese.REUSSI, "CT-02": synthese.BLOQUANT}
    assert bilan.niveau == synthese.ROUGE
    assert bilan.phrase == "1 point à traiter avant de livrer."
    assert bilan.reserves == ["1 anomalie majeure"]


def test_echec_sans_diagnostic_bloquant_par_prudence():
    """Sans avis sur la gravité (démo sans IA, diagnostic impossible), un échec bloque jusqu'à son analyse."""
    bilan = synthetiser([execution("CT-02 Panier", "FAIL")])
    assert bilan.niveau == synthese.ROUGE and bilan.reserves == ["1 échec pas encore analysé"]


def test_anomalie_mineure_feu_orange():
    bilan = synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier", "FAIL", diagnostic=avis("bug", "mineure"))])
    assert etats(bilan)["CT-02"] == synthese.MINEUR
    assert bilan.niveau == synthese.ORANGE
    assert bilan.phrase == "Pas de point bloquant connu, mais 1 cas sur 2 n'est pas validé."
    assert bilan.reserves == ["1 anomalie mineure"]


def test_echec_que_l_ia_attribue_au_test_a_verifier():
    bilan = synthetiser([execution("CT-02 Panier", "FAIL", diagnostic=avis("test", "mineure")),
                         execution("CT-03 Paiement", "FAIL", diagnostic=avis("environnement", "majeure"))])
    assert set(etats(bilan).values()) == {synthese.A_VERIFIER}
    assert bilan.niveau == synthese.ORANGE
    assert bilan.reserves == ["2 échecs à vérifier : le test ou l'environnement serait en cause, selon l'IA"]


def test_cas_bloque_non_teste_et_execution_interrompue():
    bilan = synthetiser([execution("CT-02 Panier", "BLOQUE", conclusion="Étape 1 impossible : bouton introuvable."),
                         execution("CT-03 Paiement", "BLOQUE", interruption="quota_jour", conclusion="Quota épuisé.")])
    assert etats(bilan) == {"CT-02": synthese.NON_TESTE, "CT-03": synthese.A_RELANCER}
    assert bilan.niveau == synthese.ORANGE
    assert bilan.reserves == ["1 cas non testé", "1 cas à relancer"]


def test_cas_de_priorite_haute_non_reussi_feu_rouge():
    """La priorité est donnée par le testeur dans le cas : elle compte plus que l'avis de l'IA."""
    bilan = synthetiser([execution("CT-02 Panier", "BLOQUE", priorite="haute"),
                         execution("CT-03 Paiement", "FAIL", priorite="haute", diagnostic=avis("bug", "mineure")),
                         execution("CT-04 Aide", "BLOQUE", priorite="basse")])
    assert etats(bilan) == {"CT-02": synthese.BLOQUANT, "CT-03": synthese.BLOQUANT, "CT-04": synthese.NON_TESTE}
    assert bilan.niveau == synthese.ROUGE
    assert bilan.phrase == "2 points à traiter avant de livrer."
    assert bilan.reserves == ["2 cas de priorité haute non réussis", "1 cas non testé"]


def test_derniere_execution_retenue():
    """Un cas rejoué après correction : c'est son dernier verdict qui compte."""
    bilan = synthetiser([execution("CT-02 Panier", "FAIL", heure=9), execution("CT-02 Panier", "PASS", heure=15)])
    assert etats(bilan) == {"CT-02": synthese.REUSSI} and bilan.niveau == synthese.VERT
    assert bilan.phrase == "Le cas joué est réussi."


def test_aucune_execution_pas_de_decision():
    bilan = synthetiser([])
    assert bilan.niveau == synthese.AUCUN and bilan.lignes == []
    assert bilan.phrase == "Aucun cas joué sur cette période."


# --- La période, le périmètre et l'évolution -------------------------------------------------------

from agent.testcase import parse_test_case  # noqa: E402


def titres(bilan) -> list[str]:
    return [ligne.titre for ligne in bilan.lignes]


def test_periode_par_defaut_le_dernier_jour_de_tests():
    bilan = synthetiser([execution("CT-01 Connexion", jour=18), execution("CT-02 Panier", jour=22)])
    assert titres(bilan) == ["CT-02 Panier"]
    assert (bilan.depuis, bilan.jusqua) == (date(2026, 12, 22), date(2026, 12, 22))


def test_periode_choisie():
    passages = [execution("CT-01 Connexion", jour=18), execution("CT-02 Panier", jour=20), execution("CT-03 Paiement", jour=22)]
    assert titres(synthetiser(passages, depuis=date(2026, 12, 19), jusqua=date(2026, 12, 21))) == ["CT-02 Panier"]
    depuis_le_19 = synthetiser(passages, depuis=date(2026, 12, 19))
    assert titres(depuis_le_19) == ["CT-02 Panier", "CT-03 Paiement"]
    assert (depuis_le_19.depuis, depuis_le_19.jusqua) == (date(2026, 12, 19), date(2026, 12, 22))
    jusqu_au_20 = synthetiser(passages, jusqua=date(2026, 12, 20))  # sans début : le dernier jour de tests avant cette date
    assert titres(jusqu_au_20) == ["CT-02 Panier"] and jusqu_au_20.depuis == date(2026, 12, 20)


def test_cas_tries_par_numero():
    bilan = synthetiser([execution("CT-10 Aide"), execution("CT-2 Panier"), execution("Accueil sans code")])
    assert titres(bilan) == ["CT-2 Panier", "CT-10 Aide", "Accueil sans code"]


def test_evolution_depuis_le_passage_precedent():
    avant = [execution("CT-01 Connexion", "PASS", jour=18),
             execution("CT-02 Panier", "PASS", jour=12), execution("CT-02 Panier", "FAIL", jour=15),
             execution("CT-02 Panier", "BLOQUE", jour=18),
             execution("CT-03 Paiement", "FAIL", jour=18), execution("CT-04 Aide", "PASS", jour=18)]
    maintenant = [execution("CT-01 Connexion", "FAIL", diagnostic=avis()), execution("CT-02 Panier", "FAIL", diagnostic=avis()),
                  execution("CT-03 Paiement", "PASS"), execution("CT-04 Aide", "PASS"), execution("CT-05 Recherche", "PASS")]
    lignes = {ligne.titre.split()[0]: ligne for ligne in synthetiser(avant + maintenant).lignes}
    assert {code: ligne.evolution for code, ligne in lignes.items()} == {
        "CT-01": synthese.REGRESSION, "CT-02": synthese.PERSISTE, "CT-03": synthese.CORRIGE, "CT-04": "",
        "CT-05": synthese.NOUVEAU}
    assert lignes["CT-01"].precedent.debut == datetime(2026, 12, 18, 9, 0)  # réussi le 18
    assert lignes["CT-01"].depuis == datetime(2026, 12, 22, 9, 0)
    assert lignes["CT-02"].depuis == datetime(2026, 12, 15, 9, 0)  # pas réussi depuis le 15, sans interruption
    assert lignes["CT-03"].depuis is None


def test_passage_interrompu_ne_compte_pas_comme_passage_precedent():
    bilan = synthetiser([execution("CT-01 Connexion", "BLOQUE", jour=18, interruption="arret"),
                         execution("CT-01 Connexion", "PASS")])
    assert bilan.lignes[0].evolution == synthese.NOUVEAU and bilan.lignes[0].precedent is None


def cas(titre, entete=""):
    return parse_test_case(f"# {titre}\nURL : https://boutique.exemple.fr/\n{entete}\n## Étapes\n1. Ouvrir la page\n")


def test_perimetre_les_cas_prevus():
    """Avec un dossier de cas : ceux qui n'ont pas été joués se voient, et les autres projets ne comptent pas."""
    prevus = [cas("CT-01 Connexion", "Priorité : basse\nExigence : US-01 Compte\n"), cas("CT-02 Panier")]
    bilan = synthetiser([execution("CT-01 Connexion", "BLOQUE", priorite="haute"), execution("CT-09 Autre projet", "FAIL")],
                        prevus=prevus)
    assert etats(bilan) == {"CT-01": synthese.NON_TESTE, "CT-02": synthese.PAS_JOUE}  # la priorité est celle du cas d'aujourd'hui
    assert bilan.niveau == synthese.ORANGE
    assert bilan.phrase == "Pas de point bloquant connu, mais 2 cas sur 2 ne sont pas validés."
    assert bilan.reserves == ["1 cas non testé", "1 cas pas encore joué"]
    assert (bilan.lignes[0].priorite, bilan.lignes[0].exigence) == ("basse", "US-01 Compte")
    assert bilan.lignes[1].url == "https://boutique.exemple.fr/"


def test_cas_de_priorite_haute_pas_encore_joue_feu_rouge():
    bilan = synthetiser([execution("CT-02 Panier")], prevus=[cas("CT-01 Connexion", "Priorité : haute\n"), cas("CT-02 Panier")])
    assert etats(bilan) == {"CT-01": synthese.BLOQUANT, "CT-02": synthese.REUSSI}
    assert bilan.niveau == synthese.ROUGE and bilan.reserves == ["1 cas de priorité haute non réussi"]


def test_aucun_cas_prevu_joue_pas_de_decision():
    bilan = synthetiser([execution("CT-09 Autre projet")], prevus=[cas("CT-01 Connexion")])
    assert bilan.niveau == synthese.AUCUN and etats(bilan) == {"CT-01": synthese.PAS_JOUE}
    assert bilan.depuis is None


def test_effort_de_la_periode():
    """Toutes les exécutions de la période comptent, même celles qu'un passage plus récent a remplacées."""
    haiku, opus = "claude (claude-haiku-5-5)", "claude (claude-opus-5-6)"
    bilan = synthetiser([execution("CT-01 Connexion", jour=18, duree_s=30.0, appels=8, modele=haiku),
                         execution("CT-01 Connexion", "FAIL", heure=9, duree_s=20.5, appels=6, modele=haiku),
                         execution("CT-01 Connexion", "PASS", heure=10, duree_s=25.0, appels=7, modele=opus)])
    assert (bilan.executions, bilan.duree_s, bilan.appels) == (2, 45.5, 13)
    assert bilan.modeles == [haiku, opus]


def test_etat_par_exigence():
    bilan = synthetiser([execution("CT-01 Connexion", exigence="US-01 Compte"),
                         execution("CT-02 Déconnexion", exigence="US-01 Compte", heure=10),
                         execution("CT-03 Panier", "FAIL", exigence="US-02 Panier", diagnostic=avis()),
                         execution("CT-04 Paiement", "BLOQUE", exigence="US-03 Paiement"),
                         execution("CT-05 Aide")])
    assert synthese.par_exigence(bilan.lignes) == [
        ("US-01 Compte", 2, 2, synthese.VALIDEE), ("US-02 Panier", 1, 0, synthese.EN_ECHEC),
        ("US-03 Paiement", 1, 0, synthese.A_CONFIRMER), ("Sans exigence", 1, 1, synthese.VALIDEE)]
    assert synthese.par_exigence(synthetiser([execution("CT-05 Aide")]).lignes) == []  # aucune exigence : pas de tableau


def test_etat_par_site_quand_il_y_en_a_plusieurs():
    bilan = synthetiser([execution("CT-01 Connexion", url="https://boutique.exemple.fr/connexion"),
                         execution("CT-02 Virement", "FAIL", url="https://banque.exemple.fr/", diagnostic=avis())])
    assert synthese.par_site(bilan.lignes) == [("banque.exemple.fr", 1, 0, synthese.EN_ECHEC),
                                               ("boutique.exemple.fr", 1, 1, synthese.VALIDEE)]
    assert synthese.par_site(bilan.lignes[:1]) == []  # un seul site : le tableau n'apprendrait rien


# --- La page ---------------------------------------------------------------------------------------


def campagne_d_exemple():
    """Une campagne de cinq cas le 22, après un premier passage de trois cas le 18."""
    return synthetiser([
        execution("CT-01 Connexion", "PASS", jour=18), execution("CT-02 Panier", "PASS", jour=18),
        execution("CT-03 Paiement", "FAIL", jour=18),
        execution("CT-01 Connexion", "PASS", exigence="US-01 Compte", duree_s=20, appels=6, modele="claude (claude-haiku-5-5)"),
        execution("CT-02 Panier", "FAIL", exigence="US-02 Panier", priorite="haute", anomalie="anomalie.md",
                  diagnostic=avis("bug", "majeure", "Le total du panier est faux | <b>NaN</b>"),
                  echecs=["Texte « 5,49 € » absent de la page"], duree_s=65, appels=11),
        execution("CT-03 Paiement", "PASS", exigence="US-02 Panier"),
        execution("CT-04 Aide", "BLOQUE", conclusion="Étape 1 impossible : le lien « Aide » est introuvable."),
        execution("CT-05 Recherche", "FAIL", diagnostic=avis("bug", "mineure", "Le compteur oublie un résultat")),
    ])


def test_page_en_markdown():
    page = synthese.rendu_markdown(synthese.blocs(campagne_d_exemple(), titre="Boutique v1.2"))
    assert page.startswith("# Point de recette : Boutique v1.2\n\nExécutions du 22/12/2026 · 5 cas · ")
    assert "**🔴 Feu rouge.** 1 point à traiter avant de livrer." in page
    assert "- 1 anomalie majeure\n- 1 anomalie mineure\n- 1 cas non testé\n" in page
    assert "| Réussis | À traiter avant de livrer | Sous réserve | Non testés |\n|---|---|---|---|\n| 2 | 1 | 1 | 1 |" in page
    assert ("| CT-02 Panier (priorité haute) | Le total du panier est faux \\| <b>NaN</b> | Anomalie majeure, selon l'IA | "
            "Régression : réussi le 18/12 | [fiche d'anomalie](20261222-090000_ct-02/anomalie.md) |") in page
    assert "## Anomalies mineures" in page and "[rapport](20261222-090000_ct-05/rapport.md)" in page
    assert "| CT-04 Aide | Étape 1 impossible : le lien « Aide » est introuvable. | Non testé | Premier passage |" in page
    assert "- 1 régression : CT-02\n- 1 cas corrigé : CT-03\n- 2 nouveaux cas : CT-04, CT-05\n" in page
    assert "| US-01 Compte | 1 | 1 | ✅ Validée |" in page and "| US-02 Panier | 2 | 1 | ❌ En échec |" in page
    assert "| Sans exigence | 2 | 0 | ❌ En échec |" in page
    assert "8 exécutions" not in page and "5 exécutions · 1 min 25 s de machine · 17 appels à l'IA · claude (claude-haiku-5-5)" in page
    assert "## Comment lire cette page" in page
    assert "Une personne doit regarder ces points avant de livrer." in page  # le feu orange n'est pas un feu vert
    assert "—" not in page  # pas de tiret cadratin dans un document


def test_page_sans_rien_a_signaler():
    page = synthese.rendu_markdown(synthese.blocs(synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier")])))
    assert page.startswith("# Point de recette\n")
    assert "**🟢 Feu vert.** Les 2 cas joués sont réussis." in page
    for absent in ("## À traiter avant de livrer", "## Anomalies mineures", "## À vérifier par le testeur", "## Par exigence"):
        assert absent not in page
    assert "Aucun passage plus ancien de ces cas : rien à comparer." in page


def test_page_cas_pas_encore_joues_et_echec_a_verifier():
    bilan = synthetiser([execution("CT-01 Connexion", "FAIL", diagnostic=avis("environnement", "majeure", "Le site répond 503")),
                         execution("CT-03 Paiement", "BLOQUE", interruption="quota_jour", conclusion="Quota du jour épuisé.")],
                        prevus=[cas("CT-01 Connexion"), cas("CT-02 Panier"), cas("CT-03 Paiement")])
    page = synthese.rendu_markdown(synthese.blocs(bilan))
    assert "| CT-01 Connexion | Le site répond 503 | Échec à vérifier : l'environnement, selon l'IA |" in page
    assert "| CT-03 Paiement | Exécution interrompue : Quota du jour épuisé. | À relancer |" in page
    assert "## Pas encore joués\n\n- CT-02 Panier\n" in page


def test_page_html_autonome_et_echappee():
    page = synthese.rendu_html(synthese.blocs(campagne_d_exemple(), titre="Boutique <v1.2>"))
    assert page.startswith("<!DOCTYPE html>") and "<title>Point de recette : Boutique &lt;v1.2&gt;</title>" in page
    assert '<span class="verdict KO">Feu rouge</span> 1 point à traiter avant de livrer.' in page
    assert "Le total du panier est faux | &lt;b&gt;NaN&lt;/b&gt;" in page and "<b>NaN</b>" not in page
    assert '<a href="20261222-090000_ct-02/anomalie.md">fiche d\'anomalie</a>' in page
    assert 'title="Réussis : 2"' in page and 'title="À traiter avant de livrer : 1"' in page
    assert 'aria-label="2 réussis, 1 à traiter avant de livrer, 1 sous réserve, 1 non testé"' in page
    # Rien à charger : la page s'envoie telle quelle. « http-equiv » est l'attribut de la balise qui interdit les scripts
    assert "<script" not in page and "<link" not in page and "http" not in page.replace(synthese.META_SECURITE, "")
    assert page.count(synthese.META_SECURITE) == 1
    assert '<div class="defile"><table>' in page  # sur un téléphone, un tableau large défile sans élargir la page


def test_page_par_site_et_scenarios_d_une_meme_user_story():
    """Deux scénarios d'une user story ont le même code : la page les distingue par leur titre. Un site est « validé »."""
    bilan = synthetiser([
        execution("US-03 Panier : Ajouter un article", "PASS", jour=18, url="https://boutique.exemple.fr/"),
        execution("US-03 Panier : Retirer un article", "PASS", jour=18, heure=10, url="https://boutique.exemple.fr/"),
        execution("US-03 Panier : Ajouter un article", "FAIL", diagnostic=avis(), url="https://boutique.exemple.fr/"),
        execution("US-03 Panier : Retirer un article", "PASS", heure=10, url="https://boutique.exemple.fr/"),
        execution("CT-07 Virement", "PASS", heure=11, url="https://banque.exemple.fr/"),
    ])
    page = synthese.rendu_markdown(synthese.blocs(bilan))
    assert "- 1 régression : US-03 Panier : Ajouter un article\n" in page
    assert "- 1 nouveau cas : CT-07\n" in page
    assert "| banque.exemple.fr | 1 | 1 | ✅ Validé |" in page and "| boutique.exemple.fr | 2 | 1 | ❌ En échec |" in page


def test_liens_vers_les_rapports_depuis_un_autre_dossier():
    page = synthese.rendu_markdown(synthese.blocs(campagne_d_exemple(), liens="../rapports/"))
    assert "[fiche d'anomalie](../rapports/20261222-090000_ct-02/anomalie.md)" in page


# --- Questions pour le PO ----------------------------------------------------------------------------


def test_questions_pour_le_po():
    """Ce que le PO doit trancher : une question par point ouvert, ce qui bloque la livraison d'abord."""
    assert synthese.questions(campagne_d_exemple().lignes) == [
        "CT-02 Panier : anomalie majeure « Le total du panier est faux | <b>NaN</b> ». Ce cas réussissait le 18/12. "
        "On corrige avant de livrer, ou on livre avec cette anomalie connue ?",
        "CT-05 Recherche : anomalie mineure « Le compteur oublie un résultat ». Acceptable pour cette livraison ?",
        "1 cas non testé : CT-04 Aide. On livre sans lui, ou on attend son passage ?",
    ]


def test_questions_pour_le_po_selon_ce_qui_bloque():
    bilan = synthetiser([
        execution("CT-01 Paiement", "FAIL", jour=20, diagnostic=avis("bug", "bloquante", "Le paiement est refusé.")),
        execution("CT-01 Paiement", "FAIL", diagnostic=avis("bug", "bloquante", "Le paiement est refusé.")),
        execution("CT-02 Panier", "FAIL", echecs=["Texte « 5,49 € » absent de la page"]),
        execution("CT-03 Connexion", "BLOQUE", conclusion="Étape 2 impossible."),
        execution("CT-04 Recherche", "FAIL", diagnostic=avis("test", "mineure", "Le cas attend un mauvais libellé")),
        execution("CT-05 Aide", "FAIL", diagnostic=avis("environnement", "majeure", "Le site répond 503")),
        execution("CT-06 Contact", "BLOQUE", interruption="quota_jour", conclusion="Quota du jour épuisé."),
    ], prevus=[cas("CT-01 Paiement"), cas("CT-02 Panier"), cas("CT-03 Connexion", "Priorité : haute\n"), cas("CT-04 Recherche"),
               cas("CT-05 Aide"), cas("CT-06 Contact"), cas("CT-07 Compte")])
    assert synthese.questions(bilan.lignes) == [
        "CT-01 Paiement : anomalie bloquante « Le paiement est refusé ». Ce cas n'est pas réussi depuis le 20/12. "
        "On corrige avant de livrer, ou on livre avec cette anomalie connue ?",
        "CT-02 Panier : échec pas encore analysé (« Texte « 5,49 € » absent de la page »). Qui l'analyse avant la décision ?",
        "CT-03 Connexion, de priorité haute, n'est pas réussi (« Étape 2 impossible »). La livraison peut-elle partir sans ce cas ?",
        "2 échecs à vérifier par le testeur : CT-04 Recherche, CT-05 Aide. Attend-on son avis avant de décider ?",
        "2 cas non testés : CT-06 Contact, CT-07 Compte. On livre sans eux, ou on attend leur passage ?",
    ]


def test_questions_pour_le_po_quand_tout_est_reussi():
    """Un feu vert laisse une question, celle que la page ne peut pas trancher : ce qu'elle n'a pas joué."""
    assert synthese.questions(synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier", heure=10)]).lignes) == [
        "Les 2 cas joués sont réussis. Couvrent-ils tout ce qui part dans cette livraison ?"]
    assert synthese.questions(synthetiser([execution("CT-01 Connexion")]).lignes) == [
        "Le cas joué est réussi. Couvre-t-il tout ce qui part dans cette livraison ?"]
    # Un cas réussi dont le verdict change souvent : le PO doit savoir que ce « réussi » est fragile
    fragile = synthetiser(serie("CT-01 Connexion", ["PASS", "FAIL", "PASS", "FAIL", "PASS"]))
    assert synthese.questions(fragile.lignes) == [
        "CT-01 Connexion est réussi, mais son verdict a changé 4 fois sur ses 8 derniers passages. Se fie-t-on à ce résultat ?"]


def test_question_de_fragilite_seulement_pour_un_cas_reussi():
    """Un cas changeant qui échoue aujourd'hui a déjà sa question : on ne demande pas en plus si on se fie à son « réussi »."""
    en_echec = synthetiser(serie("CT-01 Connexion", ["PASS", "FAIL", "PASS", "FAIL"], echecs=["Texte « Bienvenue » absent de la page"]))
    assert synthese.questions(en_echec.lignes) == [
        "CT-01 Connexion : échec pas encore analysé (« Texte « Bienvenue » absent de la page »). Ce cas réussissait le 21/12. "
        "Qui l'analyse avant la décision ?"]


def test_pas_de_question_tant_que_rien_n_est_joue():
    """Sans aucun résultat, la page n'a rien constaté : elle ne pose pas de question au PO."""
    page = synthese.blocs(synthetiser([], prevus=[cas("CT-01 Connexion"), cas("CT-02 Panier")]))
    assert ("section", "Questions pour le PO") not in page
    assert "Questions pour le PO" not in synthese.rendu_markdown(page) + synthese.rendu_texte(page)


def test_questions_pour_le_po_en_nombre_raisonnable():
    """Trente anomalies ne font pas trente questions : les dix premières, puis un renvoi aux tableaux de la page."""
    passages = [execution(f"CT-{numero:02d} Cas", "FAIL", heure=9 + numero % 8, diagnostic=avis("bug", "majeure", f"Défaut {numero}"))
                for numero in range(1, 14)]
    posees = synthese.questions(synthetiser(passages).lignes)
    assert len(posees) == 11 and posees[0].startswith("CT-01 Cas : anomalie majeure « Défaut 1 ».")
    assert posees[-1] == "Et 3 autres points du même genre : voir les tableaux de la page."
    noms = synthese.questions(synthetiser([execution(f"CT-{numero:02d} Cas", "BLOQUE", conclusion="Bloqué.") for numero in range(1, 9)]).lignes)
    assert noms == ["8 cas non testés : CT-01 Cas, CT-02 Cas, CT-03 Cas, CT-04 Cas, CT-05 Cas et 3 autres. "
                    "On livre sans eux, ou on attend leur passage ?"]


def test_page_questions_pour_le_po():
    """Les questions suivent la décision : c'est ce que le PO lit en second."""
    page = synthese.blocs(campagne_d_exemple(), titre="Boutique v1.2")
    md = synthese.rendu_markdown(page)
    assert ("C'est une proposition : la décision reste humaine.\n\n## Questions pour le PO\n\n"
            "1. CT-02 Panier : anomalie majeure « Le total du panier est faux | <b>NaN</b> ». Ce cas réussissait le 18/12. "
            "On corrige avant de livrer, ou on livre avec cette anomalie connue ?\n"
            "2. CT-05 Recherche : anomalie mineure « Le compteur oublie un résultat ». Acceptable pour cette livraison ?\n"
            "3. 1 cas non testé : CT-04 Aide. On livre sans lui, ou on attend son passage ?\n\n## En chiffres") in md
    page_html = synthese.rendu_html(page)
    assert ("<h2>Questions pour le PO</h2>\n<ol><li>CT-02 Panier : anomalie majeure « Le total du panier est faux | "
            "&lt;b&gt;NaN&lt;/b&gt; ». Ce cas réussissait le 18/12.") in page_html
    assert page_html.count("<ol>") == 1 and "<b>NaN</b>" not in page_html


def test_message_pour_le_po():
    """Le texte du point : un message à coller dans un mail, sans un seul signe de mise en forme."""
    message = synthese.rendu_texte(synthese.blocs(campagne_d_exemple(), titre="Boutique v1.2"))
    assert message.startswith(
        "Point de recette : Boutique v1.2\nExécutions du 22/12/2026 · 5 cas · page calculée sans IA, par des règles fixes\n\n"
        "DÉCISION PROPOSÉE\n🔴 Feu rouge. 1 point à traiter avant de livrer.\n- 1 anomalie majeure\n- 1 anomalie mineure\n"
        "- 1 cas non testé\nC'est une proposition : la décision reste humaine.\n\n"
        "QUESTIONS POUR LE PO\n1. CT-02 Panier : anomalie majeure « Le total du panier est faux | <b>NaN</b> ». ")
    assert "\n\nEN CHIFFRES\nRéussis : 2 · À traiter avant de livrer : 1 · Sous réserve : 1 · Non testés : 1\n\n" in message
    # Un tableau de cas devient une fiche par cas ; le lien vers un fichier de cet ordinateur n'a rien à faire dans un mail
    assert ("À TRAITER AVANT DE LIVRER\n- CT-02 Panier (priorité haute)\n  Constat : Le total du panier est faux | <b>NaN</b>\n"
            "  Pourquoi : Anomalie majeure, selon l'IA\n  Depuis quand : Régression : réussi le 18/12\n\n") in message
    assert "anomalie.md" not in message and "rapport.md" not in message and "Détail" not in message
    # Un tableau de chiffres tient sur une ligne par rangée
    assert "PAR EXIGENCE\n- US-01 Compte · Cas : 1 · Réussis : 1 · État : ✅ Validée\n- US-02 Panier · Cas : 2 · Réussis : 1 · État : ❌ En échec\n" in message
    assert "DEPUIS LE PASSAGE PRÉCÉDENT\n- 1 régression : CT-02\n- 1 cas corrigé : CT-03\n- 2 nouveaux cas : CT-04, CT-05\n" in message
    assert "EFFORT\n5 exécutions · 1 min 25 s de machine · 17 appels à l'IA · claude (claude-haiku-5-5)\n" in message
    # Aucun signe de Markdown, et pas la notice de lecture, qui reste dans la page
    assert not re.search(r"^\s*(#|\||\*\*)|\*\*|\|---", message, flags=re.MULTILINE)
    assert "COMMENT LIRE CETTE PAGE" not in message and "Feu orange :" not in message and "—" not in message
    assert message.endswith("\n") and "\n\n\n" not in message


def test_message_pour_le_po_avec_la_tendance():
    message = synthese.rendu_texte(synthese.blocs(campagne_sur_trois_jours()))
    assert ("DANS LE TEMPS\nLes derniers jours de tests\nChaque cas compte une fois par jour, avec son dernier verdict du jour.\n"
            "- 20/12 : 2 cas joués, 1 réussi, 1 échec, 0 bloqué\n- 21/12 : 2 cas joués, 2 réussis, 0 échec, 0 bloqué\n"
            "- 22/12 : 3 cas joués, 1 réussi, 1 échec, 1 bloqué\n") in message
    assert "- CT-01 Connexion : ✗ ✓ ✗ (2 changements de verdict)\n" in message
    assert ("Les cas les plus longs\nDurée habituelle d'un cas : la médiane de ses 8 derniers passages.\n"
            "- CT-03 Paiement <b> : 1 min 30 s, 20 appels à l'IA\n- CT-01 Connexion : 34 s, 8 appels à l'IA\n") in message


def test_commande_ecrit_aussi_le_message(tmp_path, capsys):
    rapports = rapports_d_exemple(tmp_path / "rapports")
    assert synthese.main(["--rapports", str(rapports), "--titre", "Boutique v1.2"]) == 1
    message = (rapports / "synthese.txt").read_text(encoding="utf-8")
    assert message.startswith("Point de recette : Boutique v1.2\n") and "QUESTIONS POUR LE PO\n1. CT-02 Panier : anomalie majeure" in message
    sortie = capsys.readouterr().out
    assert f"Message : {rapports / 'synthese.txt'}" in sortie and f"Texte : {rapports / 'synthese.md'}" in sortie


# --- Dans le temps : plusieurs missions ------------------------------------------------------------


def test_jours_de_tests_un_cas_compte_une_fois_par_jour():
    """Est-ce que ça s'améliore ? Pour chaque jour de tests, les cas joués ce jour-là, selon leur dernier verdict du jour."""
    bilan = synthetiser([
        execution("CT-01 Connexion", "FAIL", jour=20), execution("CT-02 Panier", "PASS", jour=20, heure=10),
        execution("CT-01 Connexion", "FAIL", jour=21, heure=9), execution("CT-01 Connexion", "PASS", jour=21, heure=10),
        execution("CT-03 Paiement", "BLOQUE", jour=21, heure=11), execution("CT-02 Panier", "PASS", jour=21, heure=12),
        execution("CT-02 Panier", "BLOQUE", jour=21, heure=13, interruption="arret", conclusion="Arrêt demandé."),
        execution("CT-01 Connexion", "PASS", jour=22), execution("CT-02 Panier", "FAIL", jour=22, heure=10),
    ])
    # Le 21 : CT-01 rejoué et réussi ne compte qu'une fois ; l'arrêt demandé de CT-02 ne remplace pas son verdict
    assert bilan.jours == [synthese.Jour(date(2026, 12, 20), 1, 1, 0), synthese.Jour(date(2026, 12, 21), 2, 0, 1),
                           synthese.Jour(date(2026, 12, 22), 1, 1, 0)]


def test_jours_de_tests_dix_au_plus_jusqu_a_la_fin_de_la_periode():
    passages = [execution("CT-01 Connexion", jour=jour) for jour in range(1, 16)]
    assert [jour.jour.day for jour in synthetiser(passages).jours] == list(range(6, 16))
    ancien = synthetiser(passages, depuis=date(2026, 12, 12), jusqua=date(2026, 12, 12))
    assert [jour.jour.day for jour in ancien.jours] == list(range(3, 13))  # jamais les jours d'après la période demandée
    rien = synthetiser(passages, depuis=date(2026, 12, 24))
    assert rien.niveau == synthese.AUCUN and rien.jours == []  # rien de joué sur la période : pas de tendance à montrer


def test_jours_de_tests_dans_le_perimetre():
    bilan = synthetiser([execution("CT-01 Connexion", jour=21), execution("CT-09 Autre projet", "FAIL", jour=21, heure=10),
                         execution("CT-01 Connexion", jour=22)], prevus=[cas("CT-01 Connexion")])
    assert bilan.jours == [synthese.Jour(date(2026, 12, 21), 1, 0, 0), synthese.Jour(date(2026, 12, 22), 1, 0, 0)]


def test_passages_d_un_cas_jusqu_a_son_dernier_verdict_de_la_periode():
    bilan = synthetiser([execution("CT-01 Connexion", "FAIL", jour=18), execution("CT-01 Connexion", "PASS", jour=20),
                         execution("CT-01 Connexion", "FAIL", jour=22), execution("CT-01 Connexion", "PASS", jour=23),
                         execution("CT-02 Panier", jour=18)],
                        depuis=date(2026, 12, 22), jusqua=date(2026, 12, 22), prevus=[cas("CT-01 Connexion"), cas("CT-02 Panier")])
    connexion, panier = bilan.lignes
    assert [(e.debut.day, e.statut) for e in connexion.passages] == [(18, "FAIL"), (20, "PASS"), (22, "FAIL")]
    assert panier.etat == synthese.PAS_JOUE and panier.passages == []  # pas joué sur la période : rien à montrer


def serie(titre, verdicts, **champs):
    """Un passage par jour, le dernier le 22 décembre."""
    premier = 22 - (len(verdicts) - 1)
    return [execution(titre, statut, jour=premier + rang, **champs) for rang, statut in enumerate(verdicts)]


def test_cas_au_verdict_changeant():
    """Un verdict qui change deux fois ou plus sur les 8 derniers passages : à regarder avant de s'y fier."""
    passages = (serie("CT-01 Stable", ["PASS"] * 4) + serie("CT-02 Corrigé", ["FAIL", "FAIL", "PASS", "PASS"])
                + serie("CT-03 Changeant", ["PASS", "FAIL", "PASS", "PASS"])
                + serie("CT-04 Très changeant", ["PASS", "FAIL", "BLOQUE", "PASS"])
                + serie("CT-05 Ancien", ["PASS", "FAIL", "PASS"] + ["PASS"] * 8)  # ses changements datent d'avant ses 8 derniers passages
                + serie("CT-06 Interrompu", ["PASS", "PASS"]))
    passages.append(execution("CT-06 Interrompu", "BLOQUE", jour=21, heure=15, interruption="arret", conclusion="Arrêt demandé."))
    bilan = synthetiser(passages)
    assert {ligne.titre.split()[0]: synthese.changements(ligne) for ligne in bilan.lignes} == {
        "CT-01": 0, "CT-02": 1, "CT-03": 2, "CT-04": 3, "CT-05": 0, "CT-06": 0}  # un arrêt demandé n'est pas un verdict
    assert [ligne.titre.split()[0] for ligne in synthese.instables(bilan.lignes)] == ["CT-04", "CT-03"]  # le plus changeant d'abord


def test_les_cas_les_plus_longs_par_leur_duree_habituelle():
    """Où part le temps de machine ? La durée habituelle d'un cas est la médiane de ses derniers passages."""
    passages = [execution("CT-01 Rapide", duree_s=10.0, appels=4)]
    passages += [execution("CT-02 Long", jour=20 + rang, duree_s=secondes, appels=appels)  # un passage à 300 s ne fait pas l'habitude
                 for rang, (secondes, appels) in enumerate([(60.0, 12), (300.0, 40), (62.0, 14)])]
    passages += [execution(f"CT-{numero:02d} Moyen", heure=10, duree_s=20.0 + numero, appels=6) for numero in range(3, 9)]
    passages.append(execution("CT-09 Arrêté", "BLOQUE", duree_s=900.0, interruption="arret", conclusion="Arrêt demandé."))
    passages.append(execution("CT-02 Long", jour=19))  # un vieux résultat sans durée : il ne tire pas la médiane vers zéro
    longs = synthese.plus_longs(synthetiser(passages).lignes)
    assert [(ligne.titre.split()[0], secondes, appels) for ligne, secondes, appels in longs] == [
        ("CT-02", 62.0, 14), ("CT-08", 28.0, 6), ("CT-07", 27.0, 6), ("CT-06", 26.0, 6), ("CT-05", 25.0, 6)]  # cinq au plus


def campagne_sur_trois_jours():
    """Trois jours de tests : CT-01 change deux fois de verdict, CT-02 reste réussi, CT-03 arrive le dernier jour."""
    return synthetiser([
        execution("CT-01 Connexion", "FAIL", jour=20, duree_s=40.0, appels=9),
        execution("CT-02 Panier", "PASS", jour=20, heure=10, duree_s=20.0, appels=5),
        execution("CT-01 Connexion", "PASS", jour=21, duree_s=30.0, appels=8),
        execution("CT-02 Panier", "PASS", jour=21, heure=10, duree_s=22.0, appels=5),
        execution("CT-01 Connexion", "FAIL", jour=22, duree_s=34.0, appels=8, diagnostic=avis()),
        execution("CT-02 Panier", "PASS", jour=22, heure=10, duree_s=24.0, appels=6),
        execution("CT-03 Paiement <b>", "BLOQUE", jour=22, heure=11, duree_s=90.0, appels=20, conclusion="Étape 2 impossible."),
    ])


def test_page_dans_le_temps_en_markdown():
    page = synthese.rendu_markdown(synthese.blocs(campagne_sur_trois_jours()))
    # Chaque graphique : son titre, une ligne qui dit comment le lire, puis ses chiffres
    assert ("## Dans le temps\n\n### Les derniers jours de tests\n\n"
            "Chaque cas compte une fois par jour, avec son dernier verdict du jour.\n\n"
            "| Jour | Cas joués | Réussis | Échecs | Bloqués |\n"
            "|---|---|---|---|---|\n| 20/12 | 2 | 1 | 1 | 0 |\n| 21/12 | 2 | 2 | 0 | 0 |\n| 22/12 | 3 | 1 | 1 | 1 |\n") in page
    assert ("### Cas au verdict changeant\n\n"
            "Un cas est listé ici quand son verdict a changé au moins deux fois sur ses 8 derniers passages : soit "
            "l'application a bougé, soit le cas est instable. À regarder avant de se fier à son dernier verdict.\n\n"
            "| Cas | Derniers passages, du plus ancien au plus récent | Changements de verdict |\n"
            "|---|---|---|\n| CT-01 Connexion | ✗ ✓ ✗ | 2 |\n") in page
    assert ("### Les cas les plus longs\n\nDurée habituelle d'un cas : la médiane de ses 8 derniers passages.\n\n"
            "| Cas | Durée habituelle | Appels à l'IA |\n|---|---|---|\n"
            "| CT-03 Paiement <b> | 1 min 30 s | 20 |\n| CT-01 Connexion | 34 s | 8 |\n| CT-02 Panier | 22 s | 5 |\n") in page
    # L'ordre de la page : la tendance après « Depuis le passage précédent », les cas les plus longs dans « Effort »
    assert (page.index("## Depuis le passage précédent") < page.index("## Dans le temps") < page.index("## Effort")
            < page.index("### Les cas les plus longs") < page.index("## Comment lire cette page"))
    assert "—" not in page


def test_page_dans_le_temps_aucun_cas_changeant():
    page = synthese.rendu_markdown(synthese.blocs(synthetiser(serie("CT-01 Connexion", ["FAIL", "PASS", "PASS"], duree_s=12.0))))
    assert "### Cas au verdict changeant" not in page
    assert ("Aucun cas au verdict changeant : sur les 8 derniers passages de chaque cas, le verdict a changé une fois "
            "au plus.") in page
    assert "### Les cas les plus longs" not in page  # un seul cas : rien à comparer


def test_page_un_seul_jour_de_tests_pas_de_tendance():
    """Une tendance demande au moins deux jours de tests. Les cas les plus longs, eux, se lisent dès le premier jour."""
    page = synthese.rendu_markdown(synthese.blocs(synthetiser([
        execution("CT-01 Connexion", duree_s=12.0, appels=4), execution("CT-02 Panier", heure=10, duree_s=30.0, appels=9)])))
    assert "## Dans le temps" not in page and "Les derniers jours de tests" not in page
    assert "| CT-02 Panier | 30 s | 9 |\n| CT-01 Connexion | 12 s | 4 |" in page


def test_page_dans_le_temps_en_html():
    page = synthese.rendu_html(synthese.blocs(campagne_sur_trois_jours()))
    assert "<h2>Dans le temps</h2>" in page and "<h3>Les derniers jours de tests</h3>" in page
    # La légende dit l'état par un signe et un mot, pas par la couleur seule
    assert ('<p class="legende"><span><i class="l-ok"></i>✓ Réussi</span><span><i class="l-ko"></i>✗ Échec</span>'
            '<span><i class="l-reserves"></i>! Bloqué</span></p>') in page
    assert page.count("<svg ") == 2 and page.count('<div class="defile"><svg ') == 2  # les jours, puis les cas les plus longs
    # Chaque graphique a ses chiffres en tableau, repliés
    assert page.count("<details><summary>Voir les chiffres</summary>") == 2
    assert "<tr><td>22/12</td><td>3</td><td>1</td><td>1</td><td>1</td></tr>" in page
    assert "<tr><td>CT-03 Paiement &lt;b&gt;</td><td>1 min 30 s</td><td>20</td></tr>" in page
    # Les passages d'un cas au verdict changeant : un carré par passage, avec sa date au survol
    assert ('<td><span class="passages"><span class="passage KO" title="20/12 à 09:00 : Échec">✗</span>'
            '<span class="passage OK" title="21/12 à 09:00 : Réussi">✓</span>'
            '<span class="passage KO" title="22/12 à 09:00 : Échec">✗</span></span></td><td>2</td>') in page
    # Le titre d'un cas reste du texte, dans un graphique comme ailleurs
    changeant = synthese.rendu_html(synthese.blocs(synthetiser(serie("CT-07 <i>Panier</i>", ["PASS", "FAIL", "PASS"]))))
    assert "<i>" not in changeant and "<td>CT-07 &lt;i&gt;Panier&lt;/i&gt;</td><td><span class=\"passages\">" in changeant
    assert "Paiement <b>" not in page and "CT-03 Paiement &lt;b&gt; : 1 min 30 s, 20 appels à l&#x27;IA" in page
    assert "<script" not in page and page.count(synthese.META_SECURITE) == 1


def test_page_dans_le_temps_passage_sans_date():
    """Un vieux dossier de rapport sans date lisible ne casse pas la page : son carré dit « date inconnue »."""
    passages = serie("CT-01 Connexion", ["FAIL", "PASS", "FAIL"])
    passages.append(Execution(dossier="ancien_dossier", code="CT-01", statut="PASS", titre="CT-01 Connexion", debut=None))
    bilan = synthetiser(passages)
    assert [e.statut for e in bilan.lignes[0].passages] == ["PASS", "FAIL", "PASS", "FAIL"]  # sans date : rangé en premier
    page = synthese.rendu_html(synthese.blocs(bilan))
    assert ('<span class="passage OK" title="date inconnue : Réussi">✓</span>'
            '<span class="passage KO" title="20/12 à 09:00 : Échec">✗</span>') in page
    assert "| CT-01 Connexion | ✓ ✗ ✓ ✗ | 3 |" in synthese.rendu_markdown(synthese.blocs(bilan))


def test_colonnes_des_jours_a_l_echelle():
    """Une colonne par jour : réussis en bas, puis échecs, puis bloqués, à l'échelle, le total posé sur la colonne."""
    svg = synthese.colonnes([(date(2026, 12, 20), 1, 1, 0), (date(2026, 12, 21), 2, 0, 2), (date(2026, 12, 22), 4, 0, 0)])
    carres = [(classe, float(x), float(y), float(y) + float(h))
              for classe, x, y, h in re.findall(r'<rect class="p-(\w+)" x="([\d.]+)" y="([\d.]+)" width="24" height="([\d.]+)"/>', svg)]
    arrondis = [(classe, float(x), float(haut), float(bas))
                for classe, x, bas, haut in re.findall(r'<path class="p-(\w+)" d="M([\d.]+),([\d.]+) V[\d.]+ Q[\d.]+,([\d.]+) ', svg)]
    # 4 cas au plus : 150 unités de haut pour 4, soit 37,5 par cas. Trois jours sur 900 unités : un tous les 300.
    # Le segment du haut est arrondi ; un écart de 2 unités sépare deux segments d'une même colonne.
    assert carres == [("ok", 182.0, 136.5, 174.0), ("ok", 482.0, 99.0, 174.0)]
    assert arrondis == [("ko", 182.0, 99.0, 134.5), ("reserves", 482.0, 24.0, 97.0), ("ok", 782.0, 24.0, 174.0)]
    # Le total sur la colonne, le jour dessous, et des repères ronds à gauche
    assert re.findall(r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="middle">(\d+)</text>', svg) == [
        ("194.0", "93.0", "2"), ("494.0", "18.0", "4"), ("794.0", "18.0", "4")]
    assert re.findall(r'<text class="discret" x="[\d.]+" y="192" text-anchor="middle">([^<]+)</text>', svg) == ["20/12", "21/12", "22/12"]
    assert re.findall(r'<text class="discret" x="36" y="[\d.]+" text-anchor="end">(\d+)</text>', svg) == ["0", "1", "2", "3", "4"]
    # Au survol, la colonne dit tout
    assert "<title>20/12 : 2 cas joués, 1 réussi, 1 échec, 0 bloqué</title>" in svg
    assert "<title>21/12 : 4 cas joués, 2 réussis, 0 échec, 2 bloqués</title>" in svg


def test_colonnes_des_jours_reperes_ronds_pour_de_grands_nombres():
    svg = synthese.colonnes([(date(2026, 12, 21), 13, 0, 0), (date(2026, 12, 22), 20, 3, 1)])
    assert re.findall(r'<text class="discret" x="36" y="[\d.]+" text-anchor="end">(\d+)</text>', svg) == ["0", "5", "10", "15", "20", "25"]
    # Un seul échec sur 201 cas : son segment reste visible, 1 unité au moins
    svg = synthese.colonnes([(date(2026, 12, 22), 200, 1, 0)])
    assert re.findall(r'<text class="discret" x="36" y="[\d.]+" text-anchor="end">(\d+)</text>', svg) == ["0", "50", "100", "150", "200", "250"]
    # Il se pose au-dessus des réussis (de 54 à 174), après l'écart de 2 unités, et son arrondi tient dans sa hauteur
    assert '<rect class="p-ok" x="482.0" y="54.0" width="24" height="120.0"/>' in svg
    assert '<path class="p-ko" d="M482.0,52.0 V52.0 Q482.0,51.0 483.0,51.0 H505.0 Q506.0,51.0 506.0,52.0 V52.0 Z"/>' in svg
    # Pareil pour un seul réussi sous 200 échecs : 1 unité au moins, posée sur la ligne de base
    svg = synthese.colonnes([(date(2026, 12, 22), 1, 200, 0)])
    assert '<rect class="p-ok" x="482.0" y="173.0" width="24" height="1.0"/>' in svg


def test_barres_des_durees_a_l_echelle():
    """Une barre par cas, la plus longue en haut, sa durée au bout. Les appels à l'IA sont au survol et dans le tableau."""
    long = "CT-45 Total d'une commande de trois cafés avec un code de réduction"
    svg = synthese.barres([(long, 62.0, 14), ("CT-08 Moyen", 31.0, 6)])
    barres = [(float(x0), float(y), float(x1)) for x0, y, x1 in re.findall(r'<path class="aire-1" d="M([\d.]+),([\d.]+) H[\d.]+ Q([\d.]+),', svg)]
    assert barres == [(330.0, 11.0, 850.0), (330.0, 35.0, 590.0)]  # 520 unités pour la plus longue, la moitié pour 31 s
    assert re.findall(r'<text class="discret" x="([\d.]+)" y="\d+">([^<]+)</text>', svg) == [("858.0", "1 min 02 s"), ("598.0", "31 s")]
    noms = re.findall(r'text-anchor="end">([^<]+)</text>', svg)
    assert noms == ["CT-45 Total d&#x27;une commande de trois cafés a…", "CT-08 Moyen"]  # 44 caractères au plus
    assert f"<title>{long.replace(chr(39), '&#x27;')} : 1 min 02 s, 14 appels à l&#x27;IA</title>" in svg
    assert "<title>CT-08 Moyen : 31 s, 6 appels à l&#x27;IA</title>" in svg


# --- La commande -----------------------------------------------------------------------------------


def rapports_d_exemple(dossier):
    """Trois cas joués le 22 décembre : un réussi, une anomalie majeure, un cas non testé."""
    ecrire(dossier / "20261222-090000_ct_01", titre="CT-01 Connexion", debut="2026-12-22T09:00:00", duree_s=12.0, appels_modele=5)
    ecrire(dossier / "20261222-091000_ct_02", titre="CT-02 Panier", statut="FAIL", debut="2026-12-22T09:10:00",
           diagnostic=avis("bug", "majeure"), fichiers={"anomalie": "anomalie.md"})
    ecrire(dossier / "20261222-092000_ct_03", titre="CT-03 Paiement", statut="BLOQUE", debut="2026-12-22T09:20:00",
           conclusion="Étape 2 impossible.")
    return dossier


def test_commande_ecrit_la_page_et_sort_avec_le_code_du_feu(tmp_path, capsys):
    rapports = rapports_d_exemple(tmp_path / "rapports")
    assert synthese.main(["--rapports", str(rapports), "--titre", "Boutique v1.2"]) == 1  # feu rouge
    sortie = capsys.readouterr().out
    assert "Point de recette : Boutique v1.2" in sortie and "Exécutions du 22/12/2026, 3 cas" in sortie
    assert "🔴 Feu rouge. 1 point à traiter avant de livrer." in sortie
    assert "Réussis : 1 · À traiter avant de livrer : 1 · Sous réserve : 0 · Non testés : 1" in sortie
    page = (rapports / "synthese.html").read_text(encoding="utf-8")
    assert synthese.META_SECURITE in page and "<script" not in page  # un rapport n'exécute rien
    assert '<a href="20261222-091000_ct_02/anomalie.md">' in page
    assert (rapports / "synthese.md").read_text(encoding="utf-8").startswith("# Point de recette : Boutique v1.2\n")


def test_commande_codes_de_sortie(tmp_path):
    """0 feu vert, 1 feu rouge, 2 feu orange : une chaîne de livraison peut s'arrêter sur le code."""
    rapports = tmp_path / "rapports"
    ecrire(rapports / "20261222-090000_ct_01", titre="CT-01 Connexion", debut="2026-12-22T09:00:00")
    assert synthese.main(["--rapports", str(rapports)]) == 0
    ecrire(rapports / "20261222-100000_ct_03", titre="CT-03 Paiement", statut="BLOQUE", debut="2026-12-22T10:00:00")
    assert synthese.main(["--rapports", str(rapports)]) == 2


def test_commande_perimetre_et_periode(tmp_path, capsys):
    rapports = rapports_d_exemple(tmp_path / "rapports")
    boutique = tmp_path / "cas" / "boutique"
    boutique.mkdir(parents=True)
    for titre in ("CT-01 Connexion", "CT-04 Aide"):
        (boutique / f"{titre[:5]}.md").write_text(f"# {titre}\nURL : https://boutique.exemple.fr/\n", encoding="utf-8")
    (boutique / "campagne.md").write_text("# Notes\nPas un cas de test.\n", encoding="utf-8")
    sortie = tmp_path / "docs" / "point.html"
    code = synthese.main(["--rapports", str(rapports), "--cas", str(boutique), "--depuis", "2026-12-20", "--sortie", str(sortie)])
    assert code == 2  # CT-02 et CT-03 ne sont pas dans ce dossier : il reste un cas réussi et un cas pas encore joué
    assert "Exécutions du 20/12/2026 au 22/12/2026, 2 cas" in capsys.readouterr().out
    page = sortie.with_suffix(".md").read_text(encoding="utf-8")
    assert "## Pas encore joués\n\n- CT-04 Aide\n" in page and "CT-02" not in page


@pytest.mark.parametrize("options, message", [
    (["--depuis", "22/12/2026"], "--depuis attend une date au format AAAA-MM-JJ"),
    (["--depuis", "2026-12-23", "--jusqua", "2026-12-22"], "doit précéder"),
    (["--cas", "dossier_absent"], "aucun cas de test dans"),
    (["--depuis", "2027-01-01"], "Aucun cas joué sur cette période"),
])
def test_commande_erreurs(tmp_path, capsys, options, message):
    rapports = rapports_d_exemple(tmp_path / "rapports")
    assert synthese.main(["--rapports", str(rapports), *options]) == 3
    assert message in capsys.readouterr().err
    assert not (rapports / "synthese.html").exists()


def test_commande_priorite_mal_ecrite_signalee(tmp_path, capsys):
    """Une priorité illisible ne doit pas faire disparaître le cas en silence : la décision en dépend."""
    rapports = rapports_d_exemple(tmp_path / "rapports")
    (tmp_path / "CT-01.md").write_text("# CT-01 Connexion\nURL : https://a.fr\nPriorité : très très haute\n", encoding="utf-8")
    assert synthese.main(["--rapports", str(rapports), "--cas", str(tmp_path)]) == 3
    assert "CT-01.md : Priorité inconnue" in capsys.readouterr().err


def test_commande_sortie_redirigee_vers_un_fichier_windows(tmp_path, monkeypatch):
    """Sous Windows, une sortie redirigée n'est pas en UTF-8 : le signe du feu ne doit pas faire planter la commande."""
    import io
    import sys
    tampon = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(tampon, encoding="cp1252", write_through=True))
    assert synthese.main(["--rapports", str(rapports_d_exemple(tmp_path / "rapports"))]) == 1
    assert "Feu rouge. 1 point à traiter avant de livrer." in tampon.getvalue().decode("cp1252")


# --- Dans Alfred -----------------------------------------------------------------------------------

from playwright.sync_api import expect  # noqa: E402

from test_alfred import alfred, request  # noqa: E402, F401  (alfred : le serveur des tests, avec ses cas de démo)


def test_api_synthese(alfred):  # noqa: F811
    rapports_d_exemple(alfred.missions.reports_dir)
    status, data = request(alfred, "POST", "/api/synthese", {"titre": "Boutique v1.2"})
    assert status == 200, data
    assert (data["niveau"], data["libelle"], data["phrase"]) == ("rouge", "Feu rouge", "1 point à traiter avant de livrer.")
    assert data["reserves"] == ["1 anomalie majeure", "1 cas non testé"]
    assert (data["periode"], data["cas"]) == ("Exécutions du 22/12/2026", 3)
    assert [(c["libelle"], c["nombre"]) for c in data["chiffres"]] == [
        ("Réussis", 1), ("À traiter avant de livrer", 1), ("Sous réserve", 0), ("Non testés", 1)]
    status, page = request(alfred, "GET", data["fichiers"]["page"])
    assert status == 200 and "<h1>Point de recette : Boutique v1.2</h1>" in page.decode()
    lien = re.search(r'<a href="([^"]+anomalie\.md)">', page.decode()).group(1)  # relatif à la page : il mène au rapport du cas
    assert data["fichiers"]["page"].rsplit("/", 1)[0] + "/" + lien == "/rapports/20261222-091000_ct_02/anomalie.md"
    status, texte = request(alfred, "GET", data["fichiers"]["texte"])
    assert status == 200 and texte.decode().startswith("# Point de recette : Boutique v1.2\n")
    # Les questions pour le PO, et le message à coller dans un mail
    assert data["questions"] == [
        "CT-02 Panier : anomalie majeure « Le total du panier est faux ». On corrige avant de livrer, ou on livre avec cette "
        "anomalie connue ?", "1 cas non testé : CT-03 Paiement. On livre sans lui, ou on attend son passage ?"]
    status, message = request(alfred, "GET", data["fichiers"]["message"])
    assert status == 200 and message.decode().startswith("Point de recette : Boutique v1.2\nExécutions du 22/12/2026 · 3 cas")
    assert "QUESTIONS POUR LE PO\n1. CT-02 Panier : anomalie majeure" in message.decode()


def test_api_synthese_perimetre_et_demandes_refusees(alfred):  # noqa: F811
    rapports_d_exemple(alfred.missions.reports_dir)
    assert request(alfred, "GET", "/rapports/synthese.html")[0] == 404  # pas encore de page
    status, data = request(alfred, "POST", "/api/synthese", {"dossier": "demo"})  # aucun cas du dossier n'a tourné
    assert status == 200 and data["niveau"] == "aucun" and data["phrase"] == "Aucun cas joué sur cette période."
    assert "fichiers" not in data and request(alfred, "GET", "/rapports/synthese.html")[0] == 404
    assert data["questions"] == [] and request(alfred, "GET", "/rapports/synthese.txt")[0] == 404
    status, data = request(alfred, "POST", "/api/synthese", {"depuis": "2026-12-23"})
    assert status == 200 and data["niveau"] == "aucun"
    for corps, message in (({"dossier": "../.."}, "Dossier de cas inconnu"), ({"dossier": "absent"}, "Dossier de cas inconnu"),
                           ({"depuis": "22/12"}, "AAAA-MM-JJ")):
        status, data = request(alfred, "POST", "/api/synthese", corps)
        assert status == 400 and message in data["error"], corps


def test_interface_point_pour_le_chef_de_projet(alfred, pw_page):  # noqa: F811
    rapports_d_exemple(alfred.missions.reports_dir)
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-synthese")
    expect(pw_page.locator("#synthese-dossier option")).to_have_text(["Tous les cas joués", "demo"])
    pw_page.fill("#synthese-titre", "Boutique v1.2")
    pw_page.click("#synthese-lancer")
    expect(pw_page.locator("#synthese-verdict")).to_have_text("Feu rouge : 1 point à traiter avant de livrer.")
    expect(pw_page.locator("#synthese-reserves li")).to_have_text(["1 anomalie majeure", "1 cas non testé"])
    expect(pw_page.locator("#synthese-chiffres")).to_have_text(
        "Exécutions du 22/12/2026, 3 cas. Réussis : 1 · À traiter avant de livrer : 1 · Sous réserve : 0 · Non testés : 1")
    expect(pw_page.locator("#synthese-questions li")).to_have_text([
        "CT-02 Panier : anomalie majeure « Le total du panier est faux ». On corrige avant de livrer, ou on livre avec cette "
        "anomalie connue ?", "1 cas non testé : CT-03 Paiement. On livre sans lui, ou on attend son passage ?"])
    expect(pw_page.locator("#synthese-questions-titre")).to_have_text("Questions pour le PO")
    liens = pw_page.locator("#synthese-liens > *")
    expect(liens).to_have_text(["Point pour le PO", "PDF à joindre", "Page complète"])
    assert request(alfred, "GET", liens.nth(2).get_attribute("href"))[0] == 200
    # Le point pour le PO s'ouvre dans Alfred, en page (tests/test_point_po.py) ; son texte reste à un clic, pour un mail
    liens.first.click()
    expect(pw_page.locator("#fichier-titre")).to_have_text("Point pour le PO")
    expect(pw_page.frame_locator("#fichier-page").locator("h1")).to_have_text("Point de recette : Boutique v1.2")
    expect(pw_page.locator("#fichier-contenu")).to_be_hidden()  # pas de texte brut
    expect(pw_page.locator("#fichier-copier")).to_have_text("Copier le texte")
    pw_page.click("#fichier-fermer")
    expect(pw_page.locator("#fenetre-synthese")).to_be_visible()  # la fenêtre du point est restée ouverte dessous
    pw_page.select_option("#synthese-dossier", "demo")
    pw_page.click("#synthese-lancer")
    expect(pw_page.locator("#synthese-message")).to_have_text("Aucun cas joué sur cette période.")
    expect(pw_page.locator("#synthese-resultat")).to_be_hidden()
    for phrase in ("Alfred, on peut livrer ?", "fais le point", "Prépare la synthèse pour le chef de projet"):
        assert pw_page.evaluate("(t) => window.Alfred.comprendre(t).type", phrase) == "synthese", phrase
