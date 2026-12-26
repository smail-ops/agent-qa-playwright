"""Le point de recette pour le PO : une page qui se lit en une minute, avec des chiffres, des graphiques et les preuves.

Demandé le 25/12/2026, capture du message en texte à l'appui : « quelque chose de plus parlant aussi pour le PO, avec
des chiffres et des graphiques ». Le message en texte reste, pour le coller dans un mail. La page, elle, montre : la
décision proposée, la part des cas réussis, la tendance, chaque question avec l'historique du cas et la capture de
l'échec, ce qui a changé, l'état de chaque exigence. Rien de technique (durées, appels à l'IA) : cela reste dans la
page complète. Et un PDF se joint à un mail.

Les règles : la page ne calcule rien de plus que le point de recette (mêmes règles fixes, sans IA) ; une capture ne
vient que du dossier du rapport qu'elle prouve ; la page n'exécute rien et ne charge rien d'ailleurs.
"""

import base64
import json
import re
from datetime import date

import tempfile
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_alfred import request
from test_industrialisation import in_thread
from test_synthese import avis, campagne_d_exemple, campagne_sur_trois_jours, execution

from agent import point_po, synthese
from agent.bilan import lire_executions
from agent.synthese import synthetiser

# Une vraie image, d'un pixel : ce que l'agent range dans captures/ à chaque étape
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def etape(numero, resultat="ok", libelle="Cliquer sur « Valider »", capture=True):
    return {"numero": numero, "libelle": libelle, "resultat": resultat,
            "capture": f"captures/etape-{numero:02d}.png" if capture else None}


def passage(rapports, dossier, etapes=(), **resultat):
    """Un dossier de rapport comme en écrit l'agent : resultat.json, et l'image de chaque étape qui en a une."""
    racine = rapports / dossier
    (racine / "captures").mkdir(parents=True)
    for une in etapes:
        if une.get("capture"):
            (racine / une["capture"]).write_bytes(PNG)
    (racine / "resultat.json").write_text(json.dumps({"statut": "PASS", "etapes": list(etapes), **resultat}, ensure_ascii=False),
                                          encoding="utf-8")
    return racine


def recette(rapports):
    """Deux jours de tests écrits sur le disque : le panier régresse (anomalie majeure), l'aide est bloquée, le reste réussit."""
    passage(rapports, "20261224-090000_ct_01", [etape(1)], titre="CT-01 Connexion", debut="2026-12-24T09:00:00", exigence="US-01 Compte")
    passage(rapports, "20261224-091000_ct_02", [etape(1)], titre="CT-02 Panier", debut="2026-12-24T09:10:00", exigence="US-02 Panier")
    passage(rapports, "20261225-090000_ct_01", [etape(1)], titre="CT-01 Connexion", debut="2026-12-25T09:00:00", exigence="US-01 Compte")
    passage(rapports, "20261225-091000_ct_02",
            [etape(1), etape(2, libelle="Ajouter « Sac à dos » au panier"), etape(3, "echec", "Vérifier que le total est « 29,99 € »"),
             etape(4, "echec", "Vérifier que le badge du panier affiche 1")],
            titre="CT-02 Panier", statut="FAIL", debut="2026-12-25T09:10:00", exigence="US-02 Panier", priorite="haute",
            diagnostic=avis("bug", "majeure", "Le total du panier est faux"),
            fichiers={"rapport": "rapport.md", "rapport_html": "rapport.html", "anomalie": "anomalie.md", "anomalie_html": "anomalie.html"})
    passage(rapports, "20261225-092000_ct_03", [etape(1, "erreur", "Cliquer sur le lien « Aide »")], titre="CT-03 Aide",
            statut="BLOQUE", debut="2026-12-25T09:20:00", conclusion="Étape 1 impossible : le lien « Aide » est introuvable.",
            exigence="US-03 Aide")
    return rapports


def point(rapports, **options):
    bilan = synthetiser(lire_executions(rapports, code_obligatoire=False), depuis=options.pop("depuis", None))
    return point_po.page(bilan, rapports=rapports, **options)


def section(page, titre):
    """Le morceau de la page sous ce titre, jusqu'au titre suivant."""
    return page.split(f"<h2>{titre}</h2>", 1)[1].split("<h2>", 1)[0]


# --- Les questions savent de quels cas elles parlent ---------------------------------------------------


def test_chaque_question_sait_de_quels_cas_elle_parle():
    detaillees = synthese.questions_detaillees(campagne_d_exemple().lignes)
    assert [question.texte for question in detaillees] == synthese.questions(campagne_d_exemple().lignes)
    assert [[ligne.titre for ligne in question.lignes] for question in detaillees] == [
        ["CT-02 Panier"], ["CT-05 Recherche"], ["CT-04 Aide"]]


def test_la_question_des_echecs_a_verifier_nomme_ses_cas():
    bilan = synthetiser([execution("CT-01 Connexion", "FAIL", diagnostic=avis("test", "mineure", "Le cas attend un ancien libellé")),
                         execution("CT-02 Panier", "FAIL", diagnostic=avis("environnement", "mineure", "Le site était en maintenance")),
                         execution("CT-03 Paiement")])
    (a_verifier,) = synthese.questions_detaillees(bilan.lignes)
    assert a_verifier.texte.startswith("2 échecs à vérifier par le testeur : CT-01 Connexion, CT-02 Panier.")
    assert [ligne.titre for ligne in a_verifier.lignes] == ["CT-01 Connexion", "CT-02 Panier"]


def test_une_question_groupee_garde_tous_ses_cas_et_une_question_generale_aucun():
    bilan = synthetiser([execution(f"CT-{n:02d} Page {n}", "BLOQUE", conclusion="Étape 1 impossible.") for n in range(1, 8)])
    (groupee,) = synthese.questions_detaillees(bilan.lignes)
    assert groupee.texte.startswith("7 cas non testés : CT-01 Page 1, ") and len(groupee.lignes) == 7
    tout_reussi = synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier")])
    (generale,) = synthese.questions_detaillees(tout_reussi.lignes)
    assert generale == synthese.Question("Les 2 cas joués sont réussis. Couvrent-ils tout ce qui part dans cette livraison ?", ())
    beaucoup = synthetiser([execution(f"CT-{n:02d} Page {n}", "FAIL") for n in range(1, 14)])
    suite = synthese.questions_detaillees(beaucoup.lignes)[synthese.QUESTIONS]
    assert suite.texte.startswith("Et 3 autres points du même genre") and suite.lignes == ()


# --- La preuve : la capture de l'étape qui fait échouer le test ------------------------------------------


def test_la_preuve_est_la_capture_de_la_premiere_verification_en_echec(tmp_path):
    recette(tmp_path)
    panier = lire_executions(tmp_path, code_obligatoire=False)[3]
    assert panier.dossier == "20261225-091000_ct_02"
    assert point_po.preuve(tmp_path, panier) == point_po.Preuve(
        3, "20261225-091000_ct_02/captures/etape-03.png", "Vérifier que le total est « 29,99 € »")


def test_sans_verification_en_echec_la_derniere_erreur_puis_la_derniere_etape(tmp_path):
    passage(tmp_path, "20261225-100000_ct_07", [etape(1), etape(2, "erreur", "Cliquer sur « Payer »"), etape(3, "erreur", "Cliquer sur « Payer »"),
                                                etape(4)], titre="CT-07 Paiement", statut="BLOQUE")
    passage(tmp_path, "20261225-101000_ct_08", [etape(1), etape(2, libelle="Ouvrir le panier")], titre="CT-08 Panier", statut="FAIL")
    paiement, panier = lire_executions(tmp_path, code_obligatoire=False)
    assert point_po.preuve(tmp_path, paiement) == point_po.Preuve(3, "20261225-100000_ct_07/captures/etape-03.png", "Cliquer sur « Payer »")
    assert point_po.preuve(tmp_path, panier) == point_po.Preuve(2, "20261225-101000_ct_08/captures/etape-02.png", "Ouvrir le panier")


def test_la_preuve_dit_l_etape_meme_si_son_numero_ou_son_libelle_manque(tmp_path):
    long = "Vérifier que " + "le récapitulatif de la commande affiche chaque article " * 6
    racine = passage(tmp_path, "20261225-100000_ct_07", [etape(1), etape(2, "echec", long), etape(3)], titre="CT-07 Paiement", statut="FAIL")
    (paiement,) = lire_executions(tmp_path, code_obligatoire=False)
    trouvee = point_po.preuve(tmp_path, paiement)
    assert trouvee.numero == 2 and len(trouvee.etape) == point_po.MAX_ETAPE == 140 and trouvee.etape.endswith("…")
    assert trouvee.etape.startswith("Vérifier que le récapitulatif de la commande affiche chaque article le récapitulatif")
    donnees = json.loads((racine / "resultat.json").read_text(encoding="utf-8"))
    for numero in (None, "deux", True, 2.0):  # pas un numéro : la place de l'étape dans le parcours
        donnees["etapes"][1].update(numero=numero, libelle=None)
        (racine / "resultat.json").write_text(json.dumps(donnees), encoding="utf-8")
        assert point_po.preuve(tmp_path, paiement) == point_po.Preuve(2, "20261225-100000_ct_07/captures/etape-02.png", "")


@pytest.mark.parametrize("capture", [
    None,  # l'étape n'a pas de capture
    "captures/etape-09.png",  # le fichier n'est pas sur le disque
    "../20261225-091000_ct_02/captures/etape-03.png",  # la capture d'un autre rapport
    "captures/../../secret.png", "/etc/passwd", "C:\\Windows\\win.ini", "file:///etc/passwd", "http://exemple.test/x.png",
    "captures/etape-01.html", "captures/etape-01.png?x=1", "resultat.json", 7, ["captures/etape-01.png"],
])
def test_une_capture_ne_vient_que_du_dossier_du_rapport(tmp_path, capture):
    """resultat.json est un fichier : s'il est abîmé ou trafiqué, la page ne montre pas un fichier d'ailleurs. Pas de preuve."""
    recette(tmp_path)
    (tmp_path / "secret.png").write_bytes(PNG)
    racine = passage(tmp_path, "20261225-110000_ct_09", [etape(1, "echec")], titre="CT-09 Compte", statut="FAIL")
    (racine / "captures" / "etape-01.html").write_text("<p>pas une image</p>", encoding="utf-8")
    compte = lire_executions(tmp_path, code_obligatoire=False)[-1]
    assert compte.titre == "CT-09 Compte" and point_po.preuve(tmp_path, compte) is not None  # telle que l'agent l'a écrite
    donnees = json.loads((racine / "resultat.json").read_text(encoding="utf-8"))
    donnees["etapes"][0]["capture"] = capture
    (racine / "resultat.json").write_text(json.dumps(donnees), encoding="utf-8")
    assert point_po.preuve(tmp_path, compte) is None


@pytest.mark.parametrize("contenu", ["{pas du json", "[]", '{"statut": "FAIL"}', '{"statut": "FAIL", "etapes": "aucune"}',
                                     '{"statut": "FAIL", "etapes": []}', '{"statut": "FAIL", "etapes": [7, null]}'])
def test_resultat_illisible_ou_sans_etape_pas_de_preuve(tmp_path, contenu):
    racine = passage(tmp_path, "20261225-110000_ct_09", [etape(1, "echec")], titre="CT-09 Compte", statut="FAIL")
    (compte,) = lire_executions(tmp_path, code_obligatoire=False)
    assert point_po.preuve(tmp_path, compte) is not None
    (racine / "resultat.json").write_text(contenu, encoding="utf-8")
    assert point_po.preuve(tmp_path, compte) is None
    (racine / "resultat.json").unlink()
    assert point_po.preuve(tmp_path, compte) is None


# --- La page : la décision d'abord, puis les chiffres ------------------------------------------------------


def test_la_page_suit_l_ordre_de_lecture_d_un_po(tmp_path):
    page = point(recette(tmp_path), titre="Boutique v1.2")
    assert "<title>Point de recette pour le PO : Boutique v1.2</title>" in page
    assert "<h1>Point de recette : Boutique v1.2</h1>" in page
    assert '<p class="meta">Exécutions du 25/12/2026 · 3 cas · calculé sans IA, par des règles fixes</p>' in page
    assert re.findall(r"<h2>(.*?)</h2>", page) == ["Décision proposée", "En chiffres", "La tendance", "Questions pour le PO",
                                                   "Depuis le passage précédent", "Par exigence", "Comment lire ce point"]


def test_la_decision_proposee_en_tete(tmp_path):
    decision = section(point(recette(tmp_path)), "Décision proposée")
    assert '<span class="verdict KO">Feu rouge</span>' in decision and "1 point à traiter avant de livrer." in decision
    assert "<li>1 anomalie majeure</li>" in decision and "<li>1 cas non testé</li>" in decision
    assert "C'est une proposition : la décision reste humaine." in decision
    vert = point_po.page(synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier")]))
    assert '<span class="verdict OK">Feu vert</span>' in vert and "Les 2 cas joués sont réussis." in vert
    assert "<ul" not in section(vert, "Décision proposée")  # rien à réserver


@pytest.mark.parametrize("statuts, grand, phrase", [
    (["PASS", "FAIL", "BLOQUE"], "33 %", "1 cas réussi sur 3"),
    (["PASS", "PASS", "FAIL"], "67 %", "2 cas réussis sur 3"),
    (["PASS"], "100 %", "1 cas réussi sur 1"),
    (["FAIL", "FAIL"], "0 %", "0 cas réussi sur 2"),
    (["PASS"] * 199 + ["FAIL"], "99 %", "199 cas réussis sur 200"),  # jamais « 100 % » tant qu'un cas n'est pas réussi
    (["FAIL"] * 299 + ["PASS"], "1 %", "1 cas réussi sur 300"),  # ni « 0 % » quand un cas réussit (0,33 %)
])
def test_la_part_des_cas_reussis_en_grand(statuts, grand, phrase):
    bilan = synthetiser([execution(f"CT-{n:03d} Cas {n}", statut) for n, statut in enumerate(statuts, 1)])
    chiffres = section(point_po.page(bilan), "En chiffres")
    assert f'<div class="hero"><b>{grand}</b><span>{phrase}</span></div>' in chiffres
    assert point_po.page(bilan).count('class="hero"') == 1  # un seul grand chiffre par page


def test_la_part_sans_aucun_cas_ne_divise_pas_par_zero():
    assert point_po.part(0, 0) == 0 and point_po.part(3, 3) == 100 and point_po.part(1, 8) == 13  # 12,5 % : arrondi au-dessus


def test_les_quatre_chiffres_et_leur_barre():
    chiffres = section(point_po.page(campagne_d_exemple()), "En chiffres")
    for libelle, nombre, classe in (("Réussis", 2, "OK"), ("À traiter avant de livrer", 1, "KO"), ("Sous réserve", 1, "reserves"),
                                    ("Non testés", 1, "neutre")):
        assert f'<div class="carte c-{classe}"><b>{nombre}</b>{libelle}</div>' in chiffres
    assert ('<div class="barre" role="img" aria-label="2 réussis, 1 à traiter avant de livrer, 1 sous réserve, 1 non testé">'
            in chiffres)
    assert re.findall(r'<span class="(\w+)" style="flex:(\d+)"', chiffres) == [("OK", "2"), ("KO", "1"), ("reserves", "1"), ("neutre", "1")]
    tout_vert = section(point_po.page(synthetiser([execution("CT-01 Connexion")])), "En chiffres")
    assert re.findall(r'<span class="(\w+)" style="flex:(\d+)"', tout_vert) == [("OK", "1")]  # une part à zéro ne se dessine pas


# --- La tendance : la part des cas réussis, jour après jour ---------------------------------------------------


def points(page):
    """Les points de la courbe : (titre au survol, x, y)."""
    return [(titre, float(x), float(y)) for titre, x, y in
            re.findall(r'<g class="ligne"><title>(.*?)</title>.*?<circle class="point-1 anneau" cx="([\d.]+)" cy="([\d.]+)"', page)]


def test_la_tendance_part_des_cas_reussis_par_jour_de_tests():
    tendance = section(point_po.page(campagne_sur_trois_jours()), "La tendance")
    assert "Part des cas réussis, par jour de tests. Chaque cas compte une fois par jour, avec son dernier verdict du jour." in tendance
    assert 'aria-label="Part des cas réussis par jour de tests : 50 % le 20/12, 100 % le 21/12, 33 % le 22/12"' in tendance
    trouves = points(tendance)
    assert [titre for titre, _, _ in trouves] == ["20/12 : 1 cas réussi sur 2 (50 %)", "21/12 : 2 cas réussis sur 2 (100 %)",
                                                  "22/12 : 1 cas réussi sur 3 (33 %)"]
    (_, x1, y1), (_, x2, y2), (_, x3, y3) = trouves
    assert x1 < x2 < x3 and y2 < y1 < y3  # le temps va vers la droite, et 100 % est en haut
    assert x2 - x1 == pytest.approx(x3 - x2)
    zones = [(float(x), float(largeur)) for x, largeur in re.findall(r'<rect class="zone" x="([\d.]+)" y="0" width="([\d.]+)"', tendance)]
    assert [x + largeur / 2 for x, largeur in zones] == pytest.approx([x1, x2, x3], abs=0.11)  # chaque point au milieu de sa zone
    # Une seule courbe : pas de légende, et la courbe ne porte pas une couleur d'état
    assert tendance.count("<polyline") == 1 and 'class="trait-1"' in tendance and "legende" not in tendance
    for mot in ("p-ok", "p-ko", "p-reserves"):
        assert mot not in tendance
    # L'axe : trois repères ronds, et les jours
    assert re.findall(r'<text class="discret" x="[\d.]+" y="[\d.]+" text-anchor="end">(.*?)</text>', tendance) == ["0 %", "50 %", "100 %"]
    assert re.findall(r'<text class="discret" x="[\d.]+" y="[\d.]+" text-anchor="middle">(.*?)</text>', tendance) == ["20/12", "21/12", "22/12"]


def test_la_courbe_nomme_le_dernier_point_et_celui_qui_s_en_ecarte_le_plus():
    """À l'écran, deux valeurs suffisent pour lire l'histoire (le reste est au survol et dans le tableau). Sur le PDF,
    rien ne se survole : chaque point porte sa valeur."""
    bilan = synthetiser([execution("CT-01 A", "FAIL", jour=19), execution("CT-02 B", "FAIL", jour=19),
                         execution("CT-01 A", "PASS", jour=20), execution("CT-02 B", "FAIL", jour=20),
                         execution("CT-01 A", "PASS", jour=21), execution("CT-02 B", "PASS", jour=21),
                         execution("CT-01 A", "PASS", jour=22), execution("CT-02 B", "FAIL", jour=22)])
    tendance = section(point_po.page(bilan), "La tendance")
    assert re.findall(r'<text class="(valeur[ a-z]*)"[^>]*>(.*?)</text>', tendance) == [
        ("valeur toujours", "0 %"), ("valeur", "50 %"), ("valeur", "100 %"), ("valeur toujours", "50 %")]
    style = point_po.page(bilan).split("<style>", 1)[1].split("</style>", 1)[0]
    assert "svg text.valeur{display:none}" in style and "svg text.valeur.toujours{display:inline}" in style
    assert re.search(r"@media print\{[^@]*svg text\.valeur\{display:inline\}", style)
    # « 80 %, 83 %, 57 %, 57 % » : la valeur d'aujourd'hui, et le sommet d'où l'on vient (pas deux fois 57 %)
    recul = [(date(2026, 12, 22), 4, 1, 0), (date(2026, 12, 23), 5, 1, 0), (date(2026, 12, 24), 4, 2, 1), (date(2026, 12, 25), 4, 2, 1)]
    assert re.findall(r'<text class="(valeur[ a-z]*)"[^>]*>(.*?)</text>', point_po.tendance(recul)) == [
        ("valeur", "80 %"), ("valeur toujours", "83 %"), ("valeur", "57 %"), ("valeur toujours", "57 %")]
    stable = [(date(2026, 12, 24), 2, 0, 0), (date(2026, 12, 25), 3, 0, 0)]
    assert [classe for classe, _ in re.findall(r'<text class="(valeur[ a-z]*)"[^>]*>(.*?)</text>', point_po.tendance(stable))] == [
        "valeur toujours", "valeur toujours"]


def test_les_chiffres_de_la_tendance_en_tableau():
    tendance = section(point_po.page(campagne_sur_trois_jours()), "La tendance")
    assert "<details><summary>Voir les chiffres</summary>" in tendance
    assert "<tr><th>Jour</th><th>Cas joués</th><th>Cas réussis</th><th>Part des cas réussis</th></tr>" in tendance
    assert re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>", tendance) == [
        ("20/12", "2", "1", "50 %"), ("21/12", "2", "2", "100 %"), ("22/12", "3", "1", "33 %")]


def test_un_seul_jour_de_tests_pas_de_tendance():
    page = point_po.page(campagne_d_exemple())  # un passage le 18, la période le 22 : deux jours connus
    assert "<h2>La tendance</h2>" in page
    un_jour = point_po.page(synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier", "FAIL")]))
    assert "<h2>La tendance</h2>" not in un_jour and "<svg" not in un_jour


# --- Les questions : l'historique du cas, et la capture de l'échec ----------------------------------------------


def questions_de(page):
    return re.findall(r"<li>(.*?)</li>", section(page, "Questions pour le PO").split('<ol class="questions">', 1)[1], flags=re.DOTALL)


def test_chaque_question_montre_les_derniers_passages_du_cas(tmp_path):
    panier, aide = questions_de(point(recette(tmp_path)))
    assert panier.startswith("<p>CT-02 Panier : anomalie majeure « Le total du panier est faux ». Ce cas réussissait le 24/12. "
                             "On corrige avant de livrer, ou on livre avec cette anomalie connue ?</p>")
    assert ('<p class="suivi"><span class="discret">Ses derniers passages</span><span class="passages">'
            '<span class="passage OK" title="24/12 à 09:10 : Réussi">✓</span>'
            '<span class="passage KO" title="25/12 à 09:10 : Échec">✗</span></span></p>') in panier
    assert aide.startswith("<p>1 cas non testé : CT-03 Aide. On livre sans lui, ou on attend son passage ?</p>")
    assert '<span class="passage reserves" title="25/12 à 09:20 : Bloqué">!</span>' in aide


def test_un_passage_sans_date_et_un_cas_sans_verdict(tmp_path):
    sans_date = execution("CT-01 Connexion", "FAIL", jour=21, diagnostic=avis())
    sans_date.debut = None
    passage(tmp_path, sans_date.dossier, [etape(1, "echec", "")], titre=sans_date.titre, statut="FAIL")
    bilan = synthese.Synthese(lignes=[synthese.Ligne("CT-01 Connexion", synthese.BLOQUANT, "majeure", sans_date, passages=[sans_date])],
                              niveau=synthese.ROUGE, phrase="1 point à traiter avant de livrer.")
    (question,) = questions_de(point_po.page(bilan, rapports=tmp_path))
    assert '<span class="passage KO" title="date inconnue : Échec">✗</span>' in question
    assert '<figcaption>Étape 1<span class="lien"> · <a href=' in question  # ni libellé, ni date : l'étape seule
    # Arrêté par le quota avant tout verdict : rien à montrer encore
    coupe = synthetiser([execution("CT-02 Panier", "BLOQUE", interruption="quota_jour", conclusion="Quota du jour épuisé.")])
    (relancer,) = questions_de(point_po.page(coupe))
    assert relancer.startswith("<p>1 cas non testé : CT-02 Panier.")
    assert ('<p class="suivi"><span class="discret">Ses derniers passages</span>'
            '<span class="discret">aucun verdict pour l\'instant</span></p>') in relancer


def test_une_question_groupee_montre_ses_cas_un_par_un():
    bilan = synthetiser([execution(f"CT-{n:02d} Page <{n}>", "BLOQUE", conclusion="Étape 1 impossible.") for n in range(1, 8)])
    (groupee,) = questions_de(point_po.page(bilan))
    assert re.findall(r'<p class="suivi"><span class="discret">(.*?)</span>', groupee) == [
        f"CT-{n:02d} Page &lt;{n}&gt;" for n in range(1, 6)]  # cinq au plus, comme dans la question
    assert '<p class="discret">Et 2 autres cas, dans la page complète.</p>' in groupee
    six = synthetiser([execution(f"CT-{n:02d} Page {n}", "BLOQUE", conclusion="Étape 1 impossible.") for n in range(1, 7)])
    assert '<p class="discret">Et 1 autre cas, dans la page complète.</p>' in questions_de(point_po.page(six))[0]
    cinq = synthetiser([execution(f"CT-{n:02d} Page {n}", "BLOQUE", conclusion="Étape 1 impossible.") for n in range(1, 6)])
    assert "dans la page complète" not in questions_de(point_po.page(cinq))[0]


def test_la_capture_de_l_echec_accompagne_la_question(tmp_path):
    panier, aide = questions_de(point(recette(tmp_path)))
    image = "20261225-091000_ct_02/captures/etape-03.png"
    assert f'<figure><img class="capture" src="{image}" alt="Capture de l\'échec de CT-02 Panier, à l\'étape 3">' in panier
    assert ('<figcaption>Étape 3 : Vérifier que le total est « 29,99 € » · le 25/12 à 09:10<span class="lien"> · '
            f'<a href="{image}">agrandir</a> · <a href="20261225-091000_ct_02/anomalie.html">fiche d\'anomalie</a></span>'
            "</figcaption></figure>") in panier
    # Un cas bloqué montre où il s'est arrêté, et mène à son rapport
    assert ('<img class="capture" src="20261225-092000_ct_03/captures/etape-01.png" '
            'alt="Capture du blocage de CT-03 Aide, à l\'étape 1">') in aide
    assert "Étape 1 : Cliquer sur le lien « Aide » · le 25/12 à 09:20" in aide


def test_pas_de_capture_sans_dossier_de_rapports_ni_pour_un_cas_reussi(tmp_path):
    rapports = recette(tmp_path)
    assert "<figure>" not in point_po.page(synthetiser(lire_executions(rapports, code_obligatoire=False)))  # page seule
    changeant = [execution("CT-01 Connexion", statut, jour=jour) for jour, statut in ((19, "PASS"), (20, "FAIL"), (21, "PASS"), (22, "PASS"))]
    for passe in changeant:
        passage(tmp_path / "autres", passe.dossier, [etape(1, "echec")], titre=passe.titre, statut=passe.statut)
    (fragile,) = questions_de(point_po.page(synthetiser(changeant), rapports=tmp_path / "autres"))
    assert fragile.startswith("<p>CT-01 Connexion est réussi, mais son verdict a changé 2 fois") and "<figure>" not in fragile
    assert fragile.count('class="passage ') == 4  # ses quatre passages, un carré chacun


def test_six_captures_au_plus(tmp_path):
    """La page et son PDF restent légers : au-delà de six, la question renvoie à la fiche ou au rapport."""
    for n in range(1, 10):
        fichiers = {"rapport": "rapport.md", "rapport_html": "rapport.html"}
        if n == 8:
            fichiers.update(anomalie="anomalie.md", anomalie_html="anomalie.html")
        passage(tmp_path, f"20261225-09{n:02d}00_ct_{n:02d}", [etape(1, "echec")], titre=f"CT-{n:02d} Page {n}", statut="FAIL",
                debut=f"2026-12-25T09:{n:02d}:00", diagnostic=avis(), fichiers=fichiers)
    items = questions_de(point(tmp_path))
    assert len(items) == 9 and point_po.PREUVES == 6
    assert ["<figure>" in item for item in items] == [True] * 6 + [False] * 3
    assert '<p class="discret lien">Capture dans le <a href="20261225-090700_ct_07/rapport.html">rapport</a>.</p>' in items[6]
    assert ('<p class="discret lien">Capture dans la <a href="20261225-090800_ct_08/anomalie.html">fiche d\'anomalie</a>.</p>'
            in items[7])


def test_une_question_generale_n_a_ni_historique_ni_capture():
    (generale,) = questions_de(point_po.page(synthetiser([execution("CT-01 Connexion"), execution("CT-02 Panier")])))
    assert generale == "<p>Les 2 cas joués sont réussis. Couvrent-ils tout ce qui part dans cette livraison ?</p>"


# --- Ce qui a changé, et l'état de chaque exigence ---------------------------------------------------------------


def test_depuis_le_passage_precedent():
    assert ("<ul><li>1 régression : CT-02</li><li>1 cas corrigé : CT-03</li><li>2 nouveaux cas : CT-04, CT-05</li></ul>"
            in section(point_po.page(campagne_d_exemple()), "Depuis le passage précédent"))
    premier = point_po.page(synthetiser([execution("CT-01 Connexion")]))
    assert "<p>Aucun passage plus ancien de ces cas : rien à comparer.</p>" in section(premier, "Depuis le passage précédent")
    stable = point_po.page(synthetiser([execution("CT-01 Connexion", jour=21), execution("CT-01 Connexion", jour=22)]))
    assert "<ul><li>Rien n'a changé : les mêmes cas réussissent.</li></ul>" in section(stable, "Depuis le passage précédent")


def test_l_etat_de_chaque_exigence_avec_sa_jauge():
    exigences = section(point_po.page(campagne_d_exemple()), "Par exigence")
    assert "<tr><th>Exigence</th><th>Cas réussis</th><th>État</th></tr>" in exigences
    assert ('<tr><td>US-01 Compte</td><td><span class="jauge j-OK" role="img" aria-label="1 cas réussi sur 1">'
            '<i style="width:100%"></i></span><span class="d-un-bloc">1 sur 1</span></td><td>✅ Validée</td></tr>') in exigences
    assert ('<tr><td>US-02 Panier</td><td><span class="jauge j-KO" role="img" aria-label="1 cas réussi sur 2">'
            '<i style="width:50%"></i></span><span class="d-un-bloc">1 sur 2</span></td><td>❌ En échec</td></tr>') in exigences
    assert "<td>Sans exigence</td>" in exigences  # les cas qui ne nomment pas la leur, en dernier
    a_confirmer = point_po.page(synthetiser([execution("CT-09 Aide", "BLOQUE", exigence="US-09 Aide", conclusion="Étape 1 impossible.")]))
    assert ('<tr><td>US-09 Aide</td><td><span class="jauge j-reserves" role="img" aria-label="0 cas réussi sur 1">'
            '<i style="width:0%"></i></span><span class="d-un-bloc">0 sur 1</span></td><td>⚠️ À confirmer</td></tr>') in a_confirmer


def test_des_cas_prevus_mais_pas_encore_joues_ni_question_ni_comparaison():
    prevus = synthese.Synthese(lignes=[synthese.Ligne("CT-01 Connexion", synthese.PAS_JOUE), synthese.Ligne("CT-02 Panier", synthese.PAS_JOUE)],
                               niveau=synthese.AUCUN, phrase="Aucun cas joué sur cette période.")
    page = point_po.page(prevus)
    assert re.findall(r"<h2>(.*?)</h2>", page) == ["Décision proposée", "En chiffres", "Comment lire ce point"]
    assert '<div class="hero"><b>0 %</b><span>0 cas réussi sur 2</span></div>' in page


def test_des_exigences_et_plusieurs_sites_les_exigences_seulement():
    page = point_po.page(synthetiser([execution("CT-01 Connexion", url="https://boutique.exemple.fr/", exigence="US-01 Compte"),
                                      execution("CT-02 Aide", "FAIL", url="https://aide.exemple.fr/", exigence="US-02 Aide")]))
    assert "<h2>Par exigence</h2>" in page and "<h2>Par site</h2>" not in page


def test_sans_exigence_l_etat_de_chaque_site():
    page = point_po.page(synthetiser([execution("CT-01 Connexion", url="https://boutique.exemple.fr/connexion"),
                                      execution("CT-02 Aide", "FAIL", url="https://aide.exemple.fr/")]))
    assert "<h2>Par exigence</h2>" not in page
    sites = section(page, "Par site")
    assert "<tr><th>Site</th><th>Cas réussis</th><th>État</th></tr>" in sites
    assert re.findall(r"<tr><td>(.*?)</td><td>.*?</td><td>(.*?)</td></tr>", sites) == [
        ("aide.exemple.fr", "❌ En échec"), ("boutique.exemple.fr", "✅ Validé")]  # un site est validé, une exigence validée
    assert "<h2>Par" not in point_po.page(synthetiser([execution("CT-01 Connexion")]))  # ni exigence, ni plusieurs sites


# --- Rien de technique, rien d'exécutable ------------------------------------------------------------------------


def test_rien_de_technique_dans_le_point_du_po():
    page = point_po.page(campagne_sur_trois_jours())
    for mot in ("appel à l'IA", "appels à l'IA", "de machine", "Effort", "Les cas les plus longs", "Durée habituelle", "claude-",
                "gemini", "exécutions ·"):
        assert mot not in page, mot
    lire = section(page, "Comment lire ce point")
    assert lire.count("<li") == 3 and '<a href="synthese.html">la page complète</a>' in lire
    assert "avis de l'IA" in lire and "la décision reste humaine" in lire


def test_page_autonome_qui_n_execute_rien():
    bilan = synthetiser([
        execution('CT-66 <script>alert(1)</script> "Panier"', "FAIL", jour=21, exigence='US <img src=x onerror=alert(2)> "E"',
                  diagnostic=avis("bug", "majeure", "Total <b>faux</b> & \"cassé\"")),
        execution('CT-66 <script>alert(1)</script> "Panier"', "FAIL", exigence='US <img src=x onerror=alert(2)> "E"',
                  diagnostic=avis("bug", "majeure", "Total <b>faux</b> & \"cassé\""))])
    page = point_po.page(bilan, titre='Recette <script>alert(3)</script> & "co"')
    assert page.startswith('<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">' + synthese.META_SECURITE)
    assert "<script" not in page and "onerror=alert" not in page.replace("onerror=alert(2)&gt;", "") and "javascript:" not in page
    assert "<b>faux</b>" not in page and "Total &lt;b&gt;faux&lt;/b&gt; &amp; " in page
    assert "<h1>Point de recette : Recette &lt;script&gt;alert(3)&lt;/script&gt; &amp; \"co\"</h1>" in page
    assert "<td>US &lt;img src=x onerror=alert(2)&gt; \"E\"</td>" in page
    # Rien ne vient d'ailleurs : ni feuille de style, ni image, ni police
    assert not re.search(r'(?:src|href)="(?:https?:)?//', page) and "@import" not in page and "url(" not in page


def test_le_nom_d_un_cas_dans_un_attribut_est_echappe(tmp_path):
    passage(tmp_path, "20261225-090000_ct_66", [etape(1, "echec", 'Vérifier "x" <b> & co')], titre='CT-66 "Panier" <b>', statut="FAIL",
            debut="2026-12-25T09:00:00", diagnostic=avis())
    page = point(tmp_path)
    assert 'alt="Capture de l\'échec de CT-66 &quot;Panier&quot; &lt;b&gt;, à l\'étape 1"' in page
    assert "Étape 1 : Vérifier \"x\" &lt;b&gt; &amp; co · le 25/12 à 09:00" in page


def test_tout_lien_est_dans_un_element_que_l_impression_cache():
    """Sur le PDF, un lien mènerait à un fichier de l'ordinateur du testeur, et montrerait son chemin : aucun n'y reste."""
    rapports = recette(Path(tempfile.mkdtemp()))
    for n in range(4, 12):
        passage(rapports, f"20261225-10{n:02d}00_ct_{n:02d}", [etape(1, "echec")], titre=f"CT-{n:02d} Page {n}", statut="FAIL",
                debut=f"2026-12-25T10:{n:02d}:00", diagnostic=avis())
    page = point(rapports)
    style = page.split("<style>", 1)[1].split("</style>", 1)[0]
    assert re.search(r"@media print\{[^@]*\.lien,details\{display:none\}", style)
    corps = page.split("<body>", 1)[1]
    assert corps.count("<a ") >= 15
    sans_les_caches = re.sub(r'<(span|p|li) class="(?:discret )?lien">.*?</\1>', "", corps, flags=re.DOTALL)
    assert "<a " not in sans_les_caches and "href" not in sans_les_caches


# --- La page écrite sur le disque, et son PDF ----------------------------------------------------------------------


def test_la_page_est_ecrite_a_cote_du_point_de_recette(tmp_path):
    rapports = recette(tmp_path / "rapports")
    bilan = synthetiser(lire_executions(rapports, code_obligatoire=False))
    chemin = point_po.ecrire(bilan, rapports / point_po.SORTIE, rapports=rapports, titre="Boutique v1.2")
    assert chemin == rapports / "point_po.html" and point_po.SORTIE == "point_po.html"
    page = chemin.read_text(encoding="utf-8")
    assert page == point_po.page(bilan, titre="Boutique v1.2", rapports=rapports)
    assert 'src="20261225-091000_ct_02/captures/etape-03.png"' in page
    # Rangée ailleurs, la page retrouve les rapports et la page complète, qui est écrite à côté d'elle
    ailleurs = point_po.ecrire(bilan, tmp_path / "livraison" / "point.html", rapports=rapports, complete="recette.html")
    page = ailleurs.read_text(encoding="utf-8")
    assert 'src="../rapports/20261225-091000_ct_02/captures/etape-03.png"' in page
    assert '<a href="../rapports/20261225-091000_ct_02/anomalie.html">fiche d\'anomalie</a>' in page
    assert '<a href="recette.html">la page complète</a>' in page


def test_le_pdf_a_joindre_a_un_mail(tmp_path):
    """La page telle qu'elle s'imprime, captures comprises : un vrai PDF, en texte (pas une image de la page)."""
    rapports = recette(tmp_path / "rapports")
    bilan = synthetiser(lire_executions(rapports, code_obligatoire=False), depuis=None)
    source = point_po.ecrire(bilan, rapports / point_po.SORTIE, rapports=rapports, titre="Boutique v1.2")
    sortie = in_thread(lambda: point_po.pdf(source, rapports / point_po.PDF))  # le PDF lance son propre navigateur
    assert sortie == rapports / "point_po.pdf" and point_po.PDF == "point_po.pdf"
    donnees = sortie.read_bytes()
    assert donnees.startswith(b"%PDF-") and donnees.rstrip().endswith(b"%%EOF") and len(donnees) > 10_000
    assert b"/Font" in donnees and donnees.count(b"/Subtype /Image") >= 1  # du texte, et la capture de l'échec
    # Rien de l'ordinateur du testeur ne part avec le PDF : ni lien vers ses fichiers, ni chemin de ses dossiers
    assert b"/URI" not in donnees and b"file:" not in donnees and str(tmp_path).encode() not in donnees
    assert 1 <= len(re.findall(rb"/Type /Page\b", donnees)) <= 3  # une recette de trois cas tient en peu de pages


def test_pdf_impossible_sans_la_page(tmp_path):
    with pytest.raises(FileNotFoundError):
        point_po.pdf(tmp_path / "absente.html", tmp_path / "point_po.pdf")
    assert not (tmp_path / "point_po.pdf").exists()


# --- La commande ---------------------------------------------------------------------------------------------------


def test_la_commande_ecrit_aussi_le_point_du_po(tmp_path, capsys):
    rapports = recette(tmp_path / "rapports")
    assert synthese.main(["--rapports", str(rapports), "--titre", "Boutique v1.2"]) == 1  # feu rouge
    sortie = capsys.readouterr().out
    assert f"Point pour le PO : {rapports / 'point_po.html'}" in sortie and "PDF" not in sortie
    assert "<h1>Point de recette : Boutique v1.2</h1>" in (rapports / "point_po.html").read_text(encoding="utf-8")
    assert not (rapports / "point_po.pdf").exists()  # le PDF lance un navigateur : seulement à la demande


def test_la_commande_ecrit_le_pdf_a_la_demande(tmp_path, capsys):
    rapports = recette(tmp_path / "rapports")
    sortie = tmp_path / "livraison" / "recette.html"
    assert in_thread(lambda: synthese.main(["--rapports", str(rapports), "--sortie", str(sortie), "--pdf"])) == 1
    affiche = capsys.readouterr().out
    assert f"Point pour le PO : {sortie.with_name('point_po.html')}" in affiche
    assert f"PDF à joindre : {sortie.with_name('point_po.pdf')}" in affiche
    assert sortie.with_name("point_po.pdf").read_bytes().startswith(b"%PDF-")
    assert '<a href="recette.html">la page complète</a>' in sortie.with_name("point_po.html").read_text(encoding="utf-8")


# --- Dans Alfred ---------------------------------------------------------------------------------------------------------


def test_alfred_prepare_le_point_du_po_avec_le_point_de_recette(alfred):
    recette(alfred.missions.reports_dir)
    assert request(alfred, "GET", "/rapports/point_po.html")[0] == 404
    status, data = request(alfred, "POST", "/api/synthese", {"titre": "Boutique v1.2"})
    assert status == 200 and data["fichiers"] == {"page": "/rapports/synthese.html", "texte": "/rapports/synthese.md",
                                                  "message": "/rapports/synthese.txt", "po": "/rapports/point_po.html"}
    status, page = request(alfred, "GET", "/rapports/point_po.html")
    page = page.decode("utf-8")
    assert status == 200 and "<h1>Point de recette : Boutique v1.2</h1>" in page
    image = re.search(r'<img class="capture" src="([^"]+)"', page).group(1)
    assert request(alfred, "GET", f"/rapports/{image}") == (200, PNG)  # la capture se charge depuis la page


def test_alfred_le_point_du_po_s_affiche_dans_sa_fenetre_et_nulle_part_ailleurs(alfred):
    import http.client

    recette(alfred.missions.reports_dir)
    request(alfred, "POST", "/api/synthese", {})
    connexion = http.client.HTTPConnection("127.0.0.1", alfred.server_address[1], timeout=30)
    connexion.request("GET", "/rapports/point_po.html")
    reponse = connexion.getresponse()
    reponse.read()
    connexion.close()
    politique = reponse.getheader("Content-Security-Policy")
    assert reponse.getheader("Content-Type") == "text/html; charset=utf-8"
    assert "frame-ancestors 'self'" in politique and "script-src 'self'" in politique and reponse.getheader("Cache-Control") == "no-store"


def test_alfred_rien_a_montrer_tant_qu_aucun_cas_n_est_joue(alfred):
    status, data = request(alfred, "POST", "/api/synthese", {})
    assert status == 200 and data["niveau"] == "aucun" and "fichiers" not in data
    assert request(alfred, "GET", "/rapports/point_po.html")[0] == 404
    status, data = request(alfred, "POST", "/api/synthese/pdf", {})
    assert status == 409 and data["error"] == "Préparez d'abord le point : le PDF est fait à partir de lui."


def test_alfred_le_pdf_a_la_demande(alfred):
    recette(alfred.missions.reports_dir)
    request(alfred, "POST", "/api/synthese", {"titre": "Boutique v1.2"})
    assert request(alfred, "GET", "/rapports/point_po.pdf")[0] == 404  # pas de PDF tant qu'il n'est pas demandé
    status, data = request(alfred, "POST", "/api/synthese/pdf", {})
    assert (status, data) == (200, {"pdf": "/rapports/point_po.pdf", "nom": "point_po.pdf"})
    import http.client

    connexion = http.client.HTTPConnection("127.0.0.1", alfred.server_address[1], timeout=30)
    connexion.request("GET", "/rapports/point_po.pdf")
    reponse = connexion.getresponse()
    donnees = reponse.read()
    connexion.close()
    assert reponse.status == 200 and reponse.getheader("Content-Type") == "application/pdf"
    assert reponse.getheader("Content-Disposition") == 'attachment; filename="point_po.pdf"'
    assert donnees.startswith(b"%PDF-")


def test_alfred_un_nouveau_point_retire_l_ancien_pdf(alfred):
    """Le PDF d'hier ne part pas par erreur avec le point d'aujourd'hui."""
    rapports = recette(alfred.missions.reports_dir)
    request(alfred, "POST", "/api/synthese", {})
    assert request(alfred, "POST", "/api/synthese/pdf", {})[0] == 200 and (rapports / "point_po.pdf").is_file()
    request(alfred, "POST", "/api/synthese", {"titre": "Boutique v1.3"})
    assert not (rapports / "point_po.pdf").exists() and request(alfred, "GET", "/rapports/point_po.pdf")[0] == 404


def test_alfred_pdf_impossible_le_dit(alfred, monkeypatch):
    recette(alfred.missions.reports_dir)
    request(alfred, "POST", "/api/synthese", {})

    def casse(source, sortie):
        raise RuntimeError("Executable doesn't exist at /chemin/chromium\nLooks like Playwright was just installed")

    monkeypatch.setattr(point_po, "pdf", casse)
    status, data = request(alfred, "POST", "/api/synthese/pdf", {})
    assert status == 502 and data["error"] == "Le navigateur n'a pas pu écrire le PDF : Executable doesn't exist at /chemin/chromium"
    monkeypatch.undo()
    assert request(alfred, "POST", "/api/synthese/pdf", {})[0] == 200  # Alfred n'est pas resté bloqué : le PDF suivant s'écrit


def test_alfred_un_pdf_a_la_fois(alfred):
    """Chaque PDF lance un navigateur : deux demandes en même temps n'en lancent pas deux."""
    recette(alfred.missions.reports_dir)
    request(alfred, "POST", "/api/synthese", {})
    assert alfred.impression.acquire(blocking=False)  # un PDF est en cours d'écriture
    try:
        status, data = request(alfred, "POST", "/api/synthese/pdf", {})
        assert (status, data) == (409, {"error": "Je prépare déjà le PDF : un instant."})
    finally:
        alfred.impression.release()
    assert request(alfred, "POST", "/api/synthese/pdf", {})[0] == 200


# --- La page d'Alfred ------------------------------------------------------------------------------------------------------


def test_interface_le_point_pour_le_po_s_ouvre_en_page(alfred, pw_page):
    recette(alfred.missions.reports_dir)
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-synthese")
    pw_page.fill("#synthese-titre", "Boutique v1.2")
    pw_page.click("#synthese-lancer")
    liens = pw_page.locator("#synthese-liens > *")
    expect(liens).to_have_text(["Point pour le PO", "PDF à joindre", "Page complète"])
    assert liens.nth(2).get_attribute("href") == "/rapports/synthese.html" and liens.nth(2).get_attribute("target") == "_blank"
    liens.first.click()
    expect(pw_page.locator("#fichier-titre")).to_have_text("Point pour le PO")
    cadre = pw_page.frame_locator("#fichier-page")
    expect(cadre.locator("h1")).to_have_text("Point de recette : Boutique v1.2")
    expect(cadre.locator(".hero b")).to_have_text("33 %")
    expect(cadre.locator("ol.questions > li")).to_have_count(2)
    capture = cadre.locator("img.capture").first
    capture.scroll_into_view_if_needed()
    expect(capture).to_be_visible()
    assert capture.evaluate("image => image.complete && image.naturalWidth > 0")  # la capture s'affiche bien dans la fenêtre
    assert pw_page.locator("#fichier-onglet").get_attribute("href") == "/rapports/point_po.html"
    # Le texte du point reste à un clic, pour le coller dans un mail
    pw_page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    copier = pw_page.locator("#fichier-copier")
    expect(copier).to_have_text("Copier le texte")
    copier.click()
    expect(copier).to_have_text("Copié")
    message = pw_page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n")  # écrit sous Windows : fins de ligne CRLF
    assert message.startswith("Point de recette : Boutique v1.2\n") and "QUESTIONS POUR LE PO\n1. CT-02 Panier : anomalie majeure" in message
    pw_page.click("#fichier-fermer")
    expect(pw_page.locator("#fenetre-synthese")).to_be_visible()  # la fenêtre du point est restée ouverte dessous


def test_interface_le_pdf_se_telecharge(alfred, pw_page):
    recette(alfred.missions.reports_dir)
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-synthese")
    pw_page.click("#synthese-lancer")
    bouton = pw_page.locator("#synthese-liens button", has_text="PDF à joindre")
    with pw_page.expect_download() as telechargement:
        bouton.click()
    assert telechargement.value.suggested_filename == "point_po.pdf"
    with open(telechargement.value.path(), "rb") as fichier:
        assert fichier.read(5) == b"%PDF-"
    expect(pw_page.locator("#synthese-message")).to_have_text("PDF prêt : point_po.pdf. Relisez-le avant de l'envoyer : il contient les captures.")
    expect(bouton).to_be_enabled()


def test_interface_pdf_impossible_le_message_le_dit(alfred, pw_page, monkeypatch):
    recette(alfred.missions.reports_dir)
    monkeypatch.setattr(point_po, "pdf", lambda source, sortie: (_ for _ in ()).throw(RuntimeError("navigateur absent")))
    pw_page.goto(alfred.url)
    pw_page.click("#bouton-synthese")
    pw_page.click("#synthese-lancer")
    pw_page.locator("#synthese-liens button", has_text="PDF à joindre").click()
    expect(pw_page.locator("#synthese-message")).to_have_text("Le navigateur n'a pas pu écrire le PDF : navigateur absent")
    expect(pw_page.locator("#synthese-resultat")).to_be_visible()  # le point reste affiché


@pytest.mark.parametrize("largeur", [1280, 390])
def test_interface_la_page_tient_dans_l_ecran(alfred, pw_page, largeur):
    """Sur un grand écran comme sur un téléphone : rien ne dépasse, la courbe défile dans son cadre si elle est trop large."""
    rapports = recette(alfred.missions.reports_dir)
    passage(rapports, "20261223-090000_ct_01", [etape(1)], titre="CT-01 Connexion", debut="2026-12-23T09:00:00")
    request(alfred, "POST", "/api/synthese", {"titre": "Une recette au nom assez long pour passer à la ligne sur un téléphone"})
    pw_page.set_viewport_size({"width": largeur, "height": 800})
    pw_page.goto(alfred.url + "/rapports/point_po.html")
    expect(pw_page.locator("svg")).to_be_visible()
    assert pw_page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    assert pw_page.locator("svg text.valeur").count() == 3 and pw_page.locator("svg text.valeur:visible").count() == 2
    hero = pw_page.locator(".hero b")
    assert float(hero.evaluate("element => getComputedStyle(element).fontSize.replace('px', '')")) >= 48
    # Le jour le plus récent est à l'écran sans faire défiler la courbe : c'est lui qu'on vient lire
    dernier = pw_page.locator("svg text.valeur.toujours").last.bounding_box()
    assert 0 <= dernier["x"] and dernier["x"] + dernier["width"] <= largeur
    assert pw_page.locator(".lien:visible").count() >= 3 and pw_page.locator("details:visible").count() == 1
    # Les jours plus anciens restent à portée : sur un petit écran, la courbe défile dans son cadre
    premier = pw_page.locator("svg g.ligne text.discret").first
    premier.scroll_into_view_if_needed()
    ancien = premier.bounding_box()
    assert 0 <= ancien["x"] and ancien["x"] + ancien["width"] <= largeur
    # À l'impression (le PDF) : fond blanc, chaque point de la courbe porte sa valeur, et plus aucun lien
    pw_page.emulate_media(media="print")
    assert pw_page.evaluate("getComputedStyle(document.documentElement).backgroundColor") == "rgb(255, 255, 255)"
    assert pw_page.locator("svg text.valeur:visible").count() == 3
    assert pw_page.locator(".lien:visible").count() == 0 and pw_page.locator("a:visible").count() == 0
    assert pw_page.locator("details:visible").count() == 0
