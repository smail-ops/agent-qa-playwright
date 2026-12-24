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


def test_api_synthese_perimetre_et_demandes_refusees(alfred):  # noqa: F811
    rapports_d_exemple(alfred.missions.reports_dir)
    assert request(alfred, "GET", "/rapports/synthese.html")[0] == 404  # pas encore de page
    status, data = request(alfred, "POST", "/api/synthese", {"dossier": "demo"})  # aucun cas du dossier n'a tourné
    assert status == 200 and data["niveau"] == "aucun" and data["phrase"] == "Aucun cas joué sur cette période."
    assert "fichiers" not in data and request(alfred, "GET", "/rapports/synthese.html")[0] == 404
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
    liens = pw_page.locator("#synthese-liens a")
    expect(liens).to_have_text(["Ouvrir la page", "Version texte"])
    assert request(alfred, "GET", liens.first.get_attribute("href"))[0] == 200
    pw_page.select_option("#synthese-dossier", "demo")
    pw_page.click("#synthese-lancer")
    expect(pw_page.locator("#synthese-message")).to_have_text("Aucun cas joué sur cette période.")
    expect(pw_page.locator("#synthese-resultat")).to_be_hidden()
    for phrase in ("Alfred, on peut livrer ?", "fais le point", "Prépare la synthèse pour le chef de projet"):
        assert pw_page.evaluate("(t) => window.Alfred.comprendre(t).type", phrase) == "synthese", phrase
