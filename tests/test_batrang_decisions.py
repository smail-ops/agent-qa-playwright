"""Après une chasse de Batrang : le testeur décide de chaque bug à confirmer.

Demandé le 25/12/2026 (« comment confirmer un bug après une chasse ? ») : la page d'une chasse listait des pistes, et la
suite se faisait à la main. Trois gestes, sous chaque bug :

- « Rejouer » : la variante seule, fenêtre visible, pour voir le défaut de ses yeux. Le résultat est noté dans la chasse ;
- « Confirmer » : le bug devient un cas de test du testeur, avec son numéro, et son exécution (rapport, fiche
  d'anomalie, captures) est rangée avec les résultats du testeur : le point de recette la lit ;
- « Fausse piste » : la variante se trompait. Elle sort des bugs à confirmer, et la décision reste annulable.

Les règles : seule une personne décide ; une décision ne lance rien et n'appelle aucun modèle ; le cas créé n'écrase
jamais un fichier et garde le terrain du cas d'origine ; rien n'est écrit dans le fichier .env ; une chasse relue sur
le disque est contrôlée comme le jour où elle a été écrite.
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from agent import batrang, synthese
from agent.bilan import lire_executions
from agent.bornes import Bornes
from agent.testcase import parse_test_case

QUAND = datetime(2026, 12, 25, 17, 40)
SOURCE = ("# CT-01 Connexion avec un utilisateur valide\nURL : https://boutique.exemple.fr/index.html\nExigence : US-01 Compte\n\n"
          "## Étapes\n1. Saisir « standard_user » dans le champ Identifiant\n2. Saisir « secret_sauce » dans le champ Mot de passe\n"
          "3. Cliquer sur Connexion\n\n## Résultats attendus\n- L'URL contient « inventory »\n")
MAJUSCULES = batrang.Variante(
    "Identifiant en majuscules", "casse", "L'identifiant ne devrait pas dépendre de la casse.",
    ["Saisir « STANDARD_USER » dans le champ Identifiant", "Saisir « [mot de passe] » dans le second champ", "Cliquer sur Connexion"],
    ["L'URL contient « inventory »"])
VIDE = batrang.Variante("Mot de passe vide", "champ vide", "La connexion ne doit pas passer sans mot de passe.",
                        ["Saisir « standard_user » dans le champ Identifiant", "Cliquer sur Connexion"], ["Un message d'erreur s'affiche"])
TOTAL = batrang.Variante("Total <b>du panier</b> & livraison", "valeur limite", "Le total doit compter la livraison.",
                         ["Ajouter « Sac à dos » au panier"], ["Le total affiche « 34,98 € »"])


def source():
    return parse_test_case(SOURCE)


def execution_ecrite(dossier: Path, titre: str, statut: str, gravite: str = "majeure") -> None:
    """Le dossier d'exécution d'une variante, comme l'agent l'écrit : résultat, rapport, fiche d'anomalie, capture."""
    (dossier / "captures").mkdir(parents=True)
    (dossier / "captures" / "etape-02.png").write_bytes(b"\x89PNG image")
    echec = statut == "FAIL"
    fichiers = {"rapport": "rapport.md", "rapport_html": "rapport.html"}
    if echec:
        fichiers.update(anomalie="anomalie.md", anomalie_html="anomalie.html")
        (dossier / "anomalie.md").write_text(f"# Fiche d'anomalie : {titre}\n\nCas : {titre}\n", encoding="utf-8")
        (dossier / "anomalie.html").write_text(f"<h1>Fiche d'anomalie : {html_de(titre)}</h1>\n", encoding="utf-8")
    (dossier / "rapport.md").write_text(f"# Rapport de mission : {titre}\n\nMot de passe : [mot de passe]\n", encoding="utf-8")
    (dossier / "rapport.html").write_text(f"<title>{html_de(titre)}</title><h1>Rapport de mission : {html_de(titre)}</h1>\n",
                                          encoding="utf-8")
    resultat = {"titre": titre, "url": "https://boutique.exemple.fr/index.html", "statut": statut, "debut": "2026-12-24T22:31:05",
                "duree_s": 12.4, "appels_modele": 7, "modele": "claude (claude-haiku-5-5)", "priorite": None, "exigence": None,
                "conclusion": "L'identifiant en majuscules est refusé." if echec else "Tout va bien.",
                "diagnostic": {"nature": "bug", "gravite": gravite, "titre": "L'identifiant en majuscules est refusé",
                               "explication": "x", "suggestion": "y", "sources": []} if echec else None,
                "verifications_echouees": ["URL sans « inventory »"] if echec else [], "fichiers": fichiers,
                "etapes": [{"numero": 2, "libelle": "Vérifier l'adresse", "resultat": "echec" if echec else "verifie",
                            "capture": "captures/etape-02.png"}]}
    (dossier / "resultat.json").write_text(json.dumps(resultat, ensure_ascii=False), encoding="utf-8")


def html_de(texte: str) -> str:
    import html

    return html.escape(texte, quote=False)


def chasse_ecrite(tmp_path, *etats, variantes=(VIDE, MAJUSCULES, TOTAL), gravite="majeure", demo=False) -> batrang.Chasse:
    """Une chasse déjà jouée et écrite sur le disque, sans navigateur : une variante par état demandé."""
    dossier = tmp_path / "rapports" / "batrang" / "20261224-223000_ct_01"
    passages = []
    for numero, (etat, variante) in enumerate(zip(etats, variantes), 1):
        statut = {"bug": "FAIL", "a_revoir": "FAIL", "rien": "PASS", "non_lancee": None}.get(etat, "BLOQUE")
        nom = f"V{numero}_{batrang._court(variante.titre, 30)}" if statut else ""
        passages.append(batrang.Passage(
            numero, variante, etat, statut,
            {"bug": "L'identifiant en majuscules est refusé", "rien": "L'application a réagi comme attendu."}.get(etat, "Ce qui s'est passé."),
            gravite if etat == "bug" else "", nom, "rapport.html" if statut else "", "anomalie.html" if statut == "FAIL" else "",
            7 if statut else 0, 12.4 if statut else 0.0))
        if statut:
            execution_ecrite(dossier / nom, f"CT-01 V{numero} {variante.titre}", statut, gravite)
    chasse = batrang.Chasse("CT-01 Connexion avec un utilisateur valide", "https://boutique.exemple.fr/index.html",
                            datetime(2026, 12, 24, 22, 30), dossier, "démo sans IA" if demo else "claude (claude-haiku-5-5)",
                            passages, ["« Ailleurs » : elle sort du terrain du cas."], demo)
    batrang.ecrire(chasse)
    return chasse


def page(chasse) -> str:
    return (chasse.dossier / "batrang.md").read_text(encoding="utf-8")


def section(texte: str, titre: str) -> str:
    return texte.split(f"## {titre}\n", 1)[1].split("\n## ", 1)[0]


# --- Relire une chasse écrite ------------------------------------------------------------------------------


def test_une_chasse_se_relit_telle_qu_elle_a_ete_ecrite(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug", "non_lancee")
    avant = {nom: (ecrite.dossier / nom).read_text(encoding="utf-8") for nom in ("batrang.json", "batrang.md", "batrang.html")}
    relue = batrang.charger(ecrite.dossier)
    assert relue == ecrite and relue.passages[1].variante == MAJUSCULES and relue.debut == datetime(2026, 12, 24, 22, 30)
    assert [(p.decision, p.decide_le, p.cas_cree, p.rejeux) for p in relue.passages] == [("", "", "", [])] * 3
    batrang.ecrire(relue)  # relue puis réécrite : les mêmes fichiers, au caractère près
    assert {nom: (ecrite.dossier / nom).read_text(encoding="utf-8") for nom in avant} == avant


def test_une_chasse_d_avant_les_decisions_se_relit(tmp_path):
    """Les chasses déjà sur le disque n'ont ni décision ni rejeu dans leur fichier : elles restent lisibles."""
    ecrite = chasse_ecrite(tmp_path, "bug", "rien")
    donnees = json.loads((ecrite.dossier / "batrang.json").read_text(encoding="utf-8"))
    for variante in donnees["variantes"]:
        for cle in ("decision", "decide_le", "cas_cree", "rejeux"):
            del variante[cle]
    donnees["version"] = 1
    (ecrite.dossier / "batrang.json").write_text(json.dumps(donnees), encoding="utf-8")
    assert batrang.charger(ecrite.dossier) == ecrite


@pytest.mark.parametrize("contenu", [
    None, "{pas du json", "[]", "{}", '{"variantes": "aucune"}', '{"variantes": [7]}',
    '{"cas": "CT-01", "url": "x", "debut": "hier", "modele": "m", "variantes": []}',
    '{"cas": "CT-01", "url": "x", "debut": "2026-12-24T22:30:00", "modele": "m", "variantes": [{"numero": "un"}]}',
    '{"cas": "CT-01", "url": "x", "debut": "2026-12-24T22:30:00", "modele": "m", "variantes": [{"numero": 1, "titre": "T", '
    '"etapes": "aucune", "resultats": [], "etat": "bug"}]}',
    '{"cas": "CT-01", "url": "x", "debut": "2026-12-24T22:30:00", "modele": "m", "variantes": [{"numero": 1, "titre": "T", '
    '"etapes": ["a"], "resultats": ["b"], "etat": "inconnu"}]}',
    '{"cas": "CT-01", "url": "x", "debut": "2026-12-24T22:30:00", "modele": "m", "variantes": [{"numero": 1, "titre": "T", '
    '"etapes": ["a"], "resultats": ["b"], "etat": "bug", "decision": "peut-être"}]}',
])
def test_chasse_illisible(tmp_path, contenu):
    dossier = tmp_path / "rapports" / "batrang" / "20261224-223000_ct_01"
    dossier.mkdir(parents=True)
    if contenu is not None:
        (dossier / "batrang.json").write_text(contenu, encoding="utf-8")
    with pytest.raises(ValueError, match="Cette chasse est illisible"):
        batrang.charger(dossier)


@pytest.mark.parametrize("champ, valeur", [
    ("dossier", "../../ailleurs"), ("dossier", "V2_identifiant/../.."), ("dossier", "/etc"), ("dossier", "V2"),
    ("dossier", "C:\\Users\\x"), ("dossier", "V2_identifiant en majuscules"), ("dossier", "captures"),
    ("rapport", "../rapport.html"), ("rapport", "ailleurs/rapport.html"), ("anomalie", "..\\anomalie.html"),
    ("anomalie", "fiche d'anomalie.html"),
])
def test_une_chasse_dont_un_nom_de_fichier_sort_de_son_dossier_est_illisible(tmp_path, champ, valeur):
    """Le fichier d'une chasse est du texte sur le disque. Le dossier d'une variante est copié quand le bug est confirmé :
    il ne peut désigner que le dossier de cette variante, dans celui de la chasse."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    donnees = json.loads((ecrite.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["variantes"][1][champ] = valeur
    (ecrite.dossier / "batrang.json").write_text(json.dumps(donnees), encoding="utf-8")
    with pytest.raises(ValueError, match="Cette chasse est illisible"):
        batrang.charger(ecrite.dossier)
    with pytest.raises(ValueError, match="Cette chasse est illisible"):
        batrang.confirmer(ecrite.dossier, 2, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert not (tmp_path / "cas").exists() and sorted(c.name for c in (tmp_path / "rapports").iterdir()) == ["batrang"]


# --- Fausse piste -----------------------------------------------------------------------------------------


def test_fausse_piste_la_variante_sort_des_bugs_a_confirmer(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug", "bug")
    assert batrang.conclure(ecrite) == ("KO", "2 bugs à confirmer", "2 bugs à confirmer sur 3 variantes jouées.")
    chasse = batrang.decider(ecrite.dossier, 2, "fausse_piste", QUAND)
    assert [(p.numero, p.etat, p.decision, p.decide_le) for p in chasse.passages] == [
        (1, "rien", "", ""), (2, "bug", "fausse_piste", "2026-12-25T17:40:00"), (3, "bug", "", "")]
    assert batrang.charger(ecrite.dossier) == chasse  # la décision est écrite dans la chasse
    assert [p.numero for p in batrang.a_decider(chasse)] == [3]
    assert batrang.conclure(chasse) == ("KO", "1 bug à confirmer", "1 bug à confirmer sur 3 variantes jouées.")
    texte = page(chasse)
    assert "V2 Identifiant en majuscules" not in section(texte, "Bugs à confirmer") and "V3 Total" in section(texte, "Bugs à confirmer")
    ecartees = section(texte, "Fausses pistes écartées par le testeur")
    assert "| V2 Identifiant en majuscules |" in ecartees and "| 25/12/2026 |" in ecartees
    assert "[fiche d'anomalie](V2_identifiant_en_majuscules/anomalie.html)" in ecartees
    assert "| Bugs à confirmer | Bugs confirmés | Fausses pistes |" in texte.replace("Variantes jouées | ", "")
    html = (ecrite.dossier / "batrang.html").read_text(encoding="utf-8")
    assert "<h2>Fausses pistes écartées par le testeur</h2>" in html and "<script" not in html


def test_toutes_les_pistes_ecartees_rien_de_sur(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    chasse = batrang.decider(ecrite.dossier, 2, "fausse_piste", QUAND)
    assert batrang.conclure(chasse) == ("reserves", "Rien de sûr",
                                        "Aucun bug trouvé, mais 1 variante sur 2 n'a pas donné de réponse nette.")
    assert "## Bugs à confirmer" not in page(chasse)


def test_une_fausse_piste_s_annule(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    batrang.decider(ecrite.dossier, 2, "fausse_piste", QUAND)
    chasse = batrang.decider(ecrite.dossier, 2, "")
    assert chasse == ecrite and "Fausses pistes" not in page(chasse)
    assert batrang.conclure(chasse) == ("KO", "1 bug à confirmer", "1 bug à confirmer sur 2 variantes jouées.")


@pytest.mark.parametrize("numero, decision, message", [
    (1, "fausse_piste", "La variante 1 n'est pas un bug à confirmer."),  # l'application a bien réagi : rien à décider
    (3, "fausse_piste", "La variante 3 n'est pas un bug à confirmer."),  # jamais lancée
    (9, "fausse_piste", "La variante 9 n'est pas un bug à confirmer."),
    (True, "fausse_piste", "La variante True n'est pas un bug à confirmer."),
    ("2", "fausse_piste", "La variante 2 n'est pas un bug à confirmer."),
    (2, "confirme", "Décision inconnue."),  # confirmer crée un cas de test : c'est un autre geste (confirmer)
    (2, "supprimer", "Décision inconnue."),
    (2, None, "Décision inconnue."),
])
def test_on_ne_decide_que_d_un_bug_a_confirmer(tmp_path, numero, decision, message):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug", "non_lancee")
    avant = (ecrite.dossier / "batrang.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError) as erreur:
        batrang.decider(ecrite.dossier, numero, decision, QUAND)
    assert str(erreur.value) == message
    assert (ecrite.dossier / "batrang.json").read_text(encoding="utf-8") == avant


def test_vrai_n_est_pas_le_numero_un(tmp_path):
    """En Python, True vaut 1 : la variante 1 est un bug ici, et « True » ne la désigne pas pour autant."""
    ecrite = chasse_ecrite(tmp_path, "bug", "rien")
    with pytest.raises(ValueError) as erreur:
        batrang.decider(ecrite.dossier, True, "fausse_piste", QUAND)
    assert str(erreur.value) == "La variante True n'est pas un bug à confirmer."
    assert batrang.decider(ecrite.dossier, 1, "fausse_piste", QUAND).passages[0].decision == "fausse_piste"


def test_le_mot_d_une_variante_dans_une_chasse_et_dans_un_rejeu(tmp_path):
    chasse = chasse_ecrite(tmp_path, "rien", "bug", "a_revoir")
    assert [batrang.mot(chasse, p) for p in chasse.passages] == ["Rien trouvé", "Bug à confirmer", "Variante à revoir"]
    assert batrang.mot(rejeu(tmp_path, "bug"), rejeu(tmp_path, "bug").passages[0]) == "Défaut reproduit"
    assert batrang.mot(rejeu(tmp_path, "rien"), rejeu(tmp_path, "rien").passages[0]) == "Défaut non reproduit"
    assert batrang.mot(rejeu(tmp_path, "a_relancer"), rejeu(tmp_path, "a_relancer").passages[0]) == "À relancer"


# --- Confirmer : le bug devient un cas de test du testeur -----------------------------------------------------


def confirme(tmp_path, *etats, **options):
    ecrite = chasse_ecrite(tmp_path, *(etats or ("rien", "bug", "bug")), **options)
    cas = tmp_path / "cas_de_test"
    cas.mkdir(exist_ok=True)
    (cas / "CT-01_connexion.md").write_text(SOURCE, encoding="utf-8")
    (cas / "CT-07_panier.md").write_text(SOURCE.replace("CT-01", "CT-07"), encoding="utf-8")
    chasse, fichier, resultat = batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    return chasse, fichier, resultat, cas


def test_confirmer_cree_un_cas_de_test_avec_le_numero_suivant(tmp_path):
    chasse, fichier, _, cas = confirme(tmp_path)
    assert fichier == cas / "CT-08_identifiant_en_majuscules.md"
    texte = fichier.read_text(encoding="utf-8")
    assert texte == (
        "# CT-08 Identifiant en majuscules\nURL : https://boutique.exemple.fr/index.html\nExigence : US-01 Compte\n\n"
        "Bug trouvé par Batrang, le chasseur de bugs, à partir du cas « CT-01 Connexion avec un utilisateur valide » "
        "(variante 2 de la chasse du 24/12/2026). Confirmé par le testeur le 25/12/2026.\n"
        "Ce qu'il vérifie : L'identifiant ne devrait pas dépendre de la casse. (casse)\n\n"
        "## Étapes\n1. Saisir « STANDARD_USER » dans le champ Identifiant\n2. Saisir « secret_sauce » dans le second champ\n"
        "3. Cliquer sur Connexion\n\n## Résultats attendus\n- L'URL contient « inventory »\n")
    cree = parse_test_case(texte)
    assert (cree.title, cree.url, cree.exigence, cree.priorite) == (
        "CT-08 Identifiant en majuscules", "https://boutique.exemple.fr/index.html", "US-01 Compte", None)
    assert Bornes.du_cas(cree).sites == Bornes.du_cas(source()).sites  # le terrain du cas d'origine, pas plus
    assert chasse.passages[1].cas_cree == "CT-08_identifiant_en_majuscules.md"


def test_confirmer_garde_la_session_du_cas_d_origine(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "bug", variantes=(VIDE,))
    origine = parse_test_case(SOURCE.replace("Exigence : US-01 Compte\n", "Session : boutique\n"))
    _, fichier, _ = batrang.confirmer(ecrite.dossier, 1, origine, tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert fichier.name == "CT-01_mot_de_passe_vide.md"  # un dossier de cas vide : le premier numéro
    texte = fichier.read_text(encoding="utf-8")
    assert texte.startswith("# CT-01 Mot de passe vide\nURL : https://boutique.exemple.fr/index.html\nSession : boutique\n\nBug trouvé")
    assert "Exigence" not in texte and parse_test_case(texte).session == "boutique"


def test_confirmer_n_ecrase_jamais_un_fichier(tmp_path):
    """Un fichier du testeur porte déjà ce nom (ses notes, sans numéro dans le titre) : le cas créé prend un nom libre."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    cas = tmp_path / "cas_de_test"
    cas.mkdir()
    notes = cas / "CT-01_identifiant_en_majuscules.md"
    notes.write_text("# Notes du testeur\n", encoding="utf-8")
    chasse, fichier, _ = batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    assert fichier.name == "CT-01_identifiant_en_majuscules-2.md" and chasse.passages[1].cas_cree == fichier.name
    assert notes.read_text(encoding="utf-8") == "# Notes du testeur\n"
    assert fichier.read_text(encoding="utf-8").startswith("# CT-01 Identifiant en majuscules\n")


def test_confirmer_range_l_execution_avec_les_resultats_du_testeur(tmp_path):
    chasse, fichier, resultat, _ = confirme(tmp_path)
    rapports = tmp_path / "rapports"
    assert resultat == rapports / "20261224-223105_ct_08_identifiant_en_majuscules"  # la date de l'exécution, pas celle d'aujourd'hui
    donnees = json.loads((resultat / "resultat.json").read_text(encoding="utf-8"))
    assert donnees["titre"] == "CT-08 Identifiant en majuscules" and donnees["exigence"] == "US-01 Compte"
    assert donnees["batrang"] == {"chasse": "20261224-223000_ct_01", "variante": 2, "titre": "CT-01 V2 Identifiant en majuscules"}
    assert donnees["statut"] == "FAIL" and donnees["debut"] == "2026-12-24T22:31:05"  # le verdict et la date ne changent pas
    # Le rapport et la fiche portent le nom du nouveau cas, et la capture a suivi
    assert (resultat / "rapport.md").read_text(encoding="utf-8").startswith("# Rapport de mission : CT-08 Identifiant en majuscules\n")
    assert "CT-01 V2" not in (resultat / "anomalie.html").read_text(encoding="utf-8")
    assert (resultat / "captures" / "etape-02.png").read_bytes() == b"\x89PNG image"
    # La chasse garde sa copie : sa page mène toujours à ses propres fichiers
    origine = chasse.dossier / "V2_identifiant_en_majuscules"
    assert json.loads((origine / "resultat.json").read_text(encoding="utf-8"))["titre"] == "CT-01 V2 Identifiant en majuscules"
    # Le point de recette lit ce résultat, sous le nom du nouveau cas, et lui seul : la chasse reste à part
    (lue,) = lire_executions(rapports, code_obligatoire=False)
    assert (lue.titre, lue.statut, lue.code, lue.anomalie, lue.exigence) == (
        "CT-08 Identifiant en majuscules", "FAIL", "CT-08", "anomalie.html", "US-01 Compte")
    bilan = synthese.synthetiser([lue])
    assert [(ligne.titre, ligne.etat, ligne.motif) for ligne in bilan.lignes] == [
        ("CT-08 Identifiant en majuscules", synthese.BLOQUANT, "majeure")]


def test_confirmer_un_titre_avec_des_signes_les_pages_suivent(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "rien", "bug")
    _, fichier, resultat = batrang.confirmer(ecrite.dossier, 3, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert fichier.read_text(encoding="utf-8").startswith("# CT-01 Total <b>du panier</b> & livraison\n")
    assert "<h1>Rapport de mission : CT-01 Total &lt;b&gt;du panier&lt;/b&gt; &amp; livraison</h1>" in (
        resultat / "rapport.html").read_text(encoding="utf-8")
    assert "<b>du panier</b>" not in (resultat / "rapport.html").read_text(encoding="utf-8")


def test_confirmer_marque_la_chasse_et_sa_page(tmp_path):
    chasse, _, _, _ = confirme(tmp_path)
    assert (chasse.passages[1].decision, chasse.passages[1].decide_le) == ("confirme", "2026-12-25T17:40:00")
    assert batrang.charger(chasse.dossier) == chasse and [p.numero for p in batrang.a_decider(chasse)] == [3]
    assert batrang.conclure(chasse) == ("KO", "1 bug à confirmer", "1 bug à confirmer sur 3 variantes jouées. 1 bug déjà confirmé.")
    texte = page(chasse)
    confirmes = section(texte, "Bugs confirmés par le testeur")
    assert "| V2 Identifiant en majuscules |" in confirmes and "| CT-08_identifiant_en_majuscules.md |" in confirmes
    assert "| 25/12/2026 |" in confirmes and "V2 Identifiant" not in section(texte, "Bugs à confirmer")
    tout = batrang.decider(chasse.dossier, 3, "fausse_piste", QUAND)
    assert batrang.conclure(tout) == ("KO", "1 bug confirmé", "1 bug confirmé par le testeur sur 3 variantes jouées.")
    assert "## Bugs à confirmer" not in page(tout)


def test_un_bug_confirme_ne_se_confirme_ni_ne_s_ecarte_plus(tmp_path):
    chasse, fichier, _, cas = confirme(tmp_path)
    for geste in (lambda: batrang.confirmer(chasse.dossier, 2, source(), cas, tmp_path / "rapports", QUAND),
                  lambda: batrang.decider(chasse.dossier, 2, "fausse_piste", QUAND), lambda: batrang.decider(chasse.dossier, 2, "")):
        with pytest.raises(ValueError) as erreur:
            geste()
        assert str(erreur.value) == "Ce bug est déjà confirmé : son cas de test est CT-08_identifiant_en_majuscules.md."
    assert sorted(chemin.name for chemin in cas.iterdir()) == ["CT-01_connexion.md", "CT-07_panier.md", fichier.name]
    assert len(list((tmp_path / "rapports").glob("2026*"))) == 1  # ni second cas, ni second résultat


def test_une_fausse_piste_peut_encore_etre_confirmee(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    batrang.decider(ecrite.dossier, 2, "fausse_piste", datetime(2026, 12, 25, 9, 0))
    chasse, fichier, _ = batrang.confirmer(ecrite.dossier, 2, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert chasse.passages[1].decision == "confirme" and fichier.is_file() and "## Fausses pistes" not in page(chasse)


def test_confirmer_sans_le_dossier_de_l_execution(tmp_path):
    """Le dossier de la variante a été supprimé : le cas est créé quand même, sans premier résultat."""
    import shutil

    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    shutil.rmtree(ecrite.dossier / "V2_identifiant_en_majuscules")
    chasse, fichier, resultat = batrang.confirmer(ecrite.dossier, 2, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert fichier.is_file() and resultat is None and chasse.passages[1].decision == "confirme"
    assert list((tmp_path / "rapports").glob("2026*")) == []


def test_confirmer_ne_supprime_jamais_un_fichier_qu_il_n_a_pas_cree(tmp_path, monkeypatch):
    """Un fichier du même nom apparaît entre le choix du nom et l'écriture (le testeur enregistre un cas au même instant) :
    confirmer s'arrête, et ce fichier reste intact."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    cas = tmp_path / "cas_de_test"
    cas.mkdir()
    du_testeur = cas / "CT-01_identifiant_en_majuscules.md"
    du_testeur.write_text("# CT-01 Un cas du testeur\nURL : https://boutique.exemple.fr/\n", encoding="utf-8")
    monkeypatch.setattr(batrang, "_free_path", lambda chemin: du_testeur)
    avant = (ecrite.dossier / "batrang.json").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    assert du_testeur.read_text(encoding="utf-8").startswith("# CT-01 Un cas du testeur")
    assert (ecrite.dossier / "batrang.json").read_text(encoding="utf-8") == avant
    assert sorted(chemin.name for chemin in (tmp_path / "rapports").iterdir()) == ["batrang"]


def test_confirmer_dont_la_copie_s_interrompt_ne_laisse_pas_un_resultat_a_moitie(tmp_path, monkeypatch):
    """La copie de l'exécution s'arrête en route (disque plein, fichier verrouillé) : pas de dossier à moitié copié parmi les
    résultats du testeur, où le point de recette le lirait sous le nom de la variante."""
    import shutil

    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    cas = tmp_path / "cas_de_test"
    cas.mkdir()
    (cas / "CT-01_connexion.md").write_text(SOURCE, encoding="utf-8")
    vraie = shutil.copytree

    def copie_interrompue(origine, cible, *args, **kwargs):
        vraie(origine, cible, *args, **kwargs)
        if Path(cible).name == "captures":  # la copie d'un sous-dossier repasse par ici : elle continue
            return cible
        (Path(cible) / "rapport.html").unlink()
        raise OSError("disque plein")

    monkeypatch.setattr(batrang.shutil, "copytree", copie_interrompue)
    with pytest.raises(OSError, match="disque plein"):
        batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    assert sorted(chemin.name for chemin in (tmp_path / "rapports").iterdir()) == ["batrang"]
    assert sorted(chemin.name for chemin in cas.iterdir()) == ["CT-01_connexion.md"]
    assert lire_executions(tmp_path / "rapports", code_obligatoire=False) == []
    assert batrang.charger(ecrite.dossier).passages[1].decision == ""


def test_confirmer_qui_ne_peut_pas_s_ecrire_ne_laisse_rien_a_moitie(tmp_path, monkeypatch):
    """Dossier verrouillé, disque plein : la décision n'est pas écrite. Ni cas de test, ni résultat ne restent, sinon le
    testeur confirmerait une seconde fois et créerait un doublon."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    cas = tmp_path / "cas_de_test"
    cas.mkdir()
    (cas / "CT-01_connexion.md").write_text(SOURCE, encoding="utf-8")
    avant = (ecrite.dossier / "batrang.json").read_text(encoding="utf-8")

    def disque_plein(chasse):
        raise OSError("disque plein")

    monkeypatch.setattr(batrang, "ecrire", disque_plein)
    with pytest.raises(OSError, match="disque plein"):
        batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    assert sorted(chemin.name for chemin in cas.iterdir()) == ["CT-01_connexion.md"]
    assert sorted(chemin.name for chemin in (tmp_path / "rapports").iterdir()) == ["batrang"]
    assert (ecrite.dossier / "batrang.json").read_text(encoding="utf-8") == avant
    monkeypatch.undo()
    chasse, fichier, resultat = batrang.confirmer(ecrite.dossier, 2, source(), cas, tmp_path / "rapports", QUAND)
    assert fichier.name == "CT-02_identifiant_en_majuscules.md" and resultat is not None  # le numéro n'a pas été consommé


@pytest.mark.parametrize("contenu", ["[]", '"un texte"', "7", "{pas du json", ""])
def test_confirmer_quand_le_resultat_de_la_variante_est_abime(tmp_path, contenu):
    """Le fichier de résultat de la variante n'est plus celui d'une exécution : le cas est créé quand même, sans résultat rangé."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    (ecrite.dossier / "V2_identifiant_en_majuscules" / "resultat.json").write_text(contenu, encoding="utf-8")
    chasse, fichier, resultat = batrang.confirmer(ecrite.dossier, 2, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert resultat is None and fichier.is_file() and chasse.passages[1].decision == "confirme"
    assert sorted(chemin.name for chemin in (tmp_path / "rapports").iterdir()) == ["batrang"]


def test_confirmer_un_bug_sans_dossier_ne_copie_pas_la_chasse_entiere(tmp_path):
    """Une variante sans dossier d'exécution n'a rien à ranger : surtout pas le dossier de la chasse, même s'il contient un
    fichier de résultat qui traîne."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    donnees = json.loads((ecrite.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["variantes"][1].update(dossier="", rapport="", anomalie="")
    (ecrite.dossier / "batrang.json").write_text(json.dumps(donnees, ensure_ascii=False), encoding="utf-8")
    (ecrite.dossier / "resultat.json").write_text('{"titre": "Un résultat qui traîne", "debut": "2026-12-24T22:31:05"}', encoding="utf-8")
    chasse, fichier, resultat = batrang.confirmer(ecrite.dossier, 2, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert resultat is None and fichier.is_file()
    assert sorted(chemin.name for chemin in (tmp_path / "rapports").iterdir()) == ["batrang"]


@pytest.mark.parametrize("numero", [1, 3, 9, True, "2"])
def test_on_ne_confirme_qu_un_bug(tmp_path, numero):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug", "non_lancee")
    with pytest.raises(ValueError, match="n'est pas un bug à confirmer"):
        batrang.confirmer(ecrite.dossier, numero, source(), tmp_path / "cas", tmp_path / "rapports", QUAND)
    assert not (tmp_path / "cas").exists() and list((tmp_path / "rapports").glob("2026*")) == []


def test_confirmer_n_ecrit_le_mot_de_passe_que_dans_le_cas_du_testeur(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    chasse, fichier, resultat, cas = confirme(tmp_path)
    assert "secret_sauce" in fichier.read_text(encoding="utf-8")  # comme dans le cas d'origine, écrit par le testeur
    ailleurs = [chemin for chemin in (tmp_path / "rapports").rglob("*") if chemin.is_file() and chemin.suffix != ".png"]
    assert len(ailleurs) >= 14 and all("secret_sauce" not in chemin.read_text(encoding="utf-8") for chemin in ailleurs)
    assert not (tmp_path / ".env").exists()  # une chasse n'écrit rien dans le fichier .env, une décision non plus


# --- Rejouer : ce que donne le rejeu est noté dans la chasse d'origine ------------------------------------------


def rejeu(tmp_path, etat, quand=datetime(2026, 12, 25, 17, 45)) -> batrang.Chasse:
    """La petite chasse d'un rejeu : la variante 2, seule."""
    statut = {"bug": "FAIL", "rien": "PASS"}.get(etat, "BLOQUE")
    constat = {"bug": "L'identifiant en majuscules est refusé", "rien": "L'application a réagi comme attendu."}.get(etat, "Site injoignable.")
    return batrang.Chasse("CT-01 Connexion avec un utilisateur valide", "https://boutique.exemple.fr/index.html", quand,
                          tmp_path / "rapports" / "batrang" / f"{quand:%Y%m%d-%H%M%S}_ct_01", "claude (claude-haiku-5-5)",
                          [batrang.Passage(2, MAJUSCULES, etat, statut, constat, "majeure" if etat == "bug" else "",
                                           "V2_identifiant_en_majuscules" if statut != "BLOQUE" else "", "rapport.html" if statut != "BLOQUE" else "",
                                           "anomalie.html" if etat == "bug" else "", 6 if statut != "BLOQUE" else 0, 9.5)],
                          rejeu_de={"chasse": "20261224-223000_ct_01", "variante": 2})


def test_le_rejeu_est_note_dans_la_chasse_d_origine(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    chasse = batrang.noter_rejeu(ecrite.dossier, 2, rejeu(tmp_path, "bug"))
    assert chasse.passages[1].rejeux == [{"quand": "2026-12-25T17:45:00", "etat": "bug", "chasse": "20261225-174500_ct_01",
                                          "constat": "L'identifiant en majuscules est refusé"}]
    assert chasse.passages[1].etat == "bug" and chasse.passages[1].decision == ""  # le rejeu informe, le testeur décide
    assert batrang.charger(ecrite.dossier) == chasse
    # La colonne mène à la page du rejeu : son rapport, sa fiche d'anomalie et ses captures y sont
    assert ("| [Rejouée le 25/12/2026 à 17:45 : le défaut s'est reproduit](../20261225-174500_ct_01/batrang.html) |"
            in section(page(chasse), "Bugs à confirmer"))
    assert ('<td><a href="../20261225-174500_ct_01/batrang.html">Rejouée le 25/12/2026 à 17:45 : le défaut s&#x27;est reproduit</a></td>'
            in (ecrite.dossier / "batrang.html").read_text(encoding="utf-8"))
    encore = batrang.noter_rejeu(ecrite.dossier, 2, rejeu(tmp_path, "rien", datetime(2026, 12, 25, 18, 5)))
    assert [r["etat"] for r in encore.passages[1].rejeux] == ["bug", "rien"]
    assert ("| [Rejouée 2 fois. La dernière, le 25/12/2026 à 18:05 : le défaut ne s'est pas reproduit]"
            "(../20261225-180500_ct_01/batrang.html) |" in section(page(encore), "Bugs à confirmer"))
    trois = batrang.noter_rejeu(ecrite.dossier, 2, rejeu(tmp_path, "bug", datetime(2026, 12, 26, 9, 15)))
    assert batrang.dernier_rejeu(trois.passages[1]) == "Rejouée 3 fois. La dernière, le 26/12/2026 à 09:15 : le défaut s'est reproduit"


def test_un_rejeu_sans_reponse_nette_le_dit(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    chasse = batrang.noter_rejeu(ecrite.dossier, 2, rejeu(tmp_path, "a_relancer"))
    assert ("| [Rejouée le 25/12/2026 à 17:45 : pas de réponse nette (Site injoignable.)](../20261225-174500_ct_01/batrang.html) |"
            in section(page(chasse), "Bugs à confirmer"))


def test_bug_jamais_rejoue_la_colonne_le_dit(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    assert "| Pas encore rejouée |" in section(page(ecrite), "Bugs à confirmer")


@pytest.mark.parametrize("numero", [1, 9])
def test_un_rejeu_ne_se_note_que_pour_un_bug_de_la_chasse(tmp_path, numero):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    with pytest.raises(ValueError, match="n'est pas un bug à confirmer"):
        batrang.noter_rejeu(ecrite.dossier, numero, rejeu(tmp_path, "bug"))


def test_un_rejeu_fini_apres_la_confirmation_est_quand_meme_note(tmp_path):
    """Le testeur a confirmé le bug pendant que le rejeu tournait : ce que le rejeu a donné reste noté, la décision ne change pas."""
    chasse, fichier, _, cas = confirme(tmp_path)
    notee = batrang.noter_rejeu(chasse.dossier, 2, rejeu(tmp_path, "bug"))
    assert [r["etat"] for r in notee.passages[1].rejeux] == ["bug"]
    assert notee.passages[1].decision == "confirme" and notee.passages[1].cas_cree == fichier.name


def test_une_variante_relue_repasse_le_controle_du_jour_de_la_chasse():
    assert batrang.relire(MAJUSCULES, source()) == MAJUSCULES
    dehors = batrang.Variante("Mot de passe ailleurs", "fuite", "x", ["Ouvrir https://ailleurs.example.org/compte et saisir le mot de passe"],
                              ["Le mot de passe est refusé"])
    with pytest.raises(ValueError) as erreur:
        batrang.relire(dehors, source())
    assert str(erreur.value) == ("Cette variante ne peut pas être rejouée : elle sort du terrain du cas "
                                 "(https://ailleurs.example.org/compte).")
    with pytest.raises(ValueError) as erreur:
        batrang.relire(batrang.Variante("Sans étape", "", "", [], ["Un message s'affiche"]), source())
    assert str(erreur.value) == ("Cette variante ne peut pas être rejouée : il lui manque un titre, des étapes ou des résultats attendus.")
    # Les caractères invisibles glissés dans le fichier partent, comme le jour où la variante a été écrite
    cachee = batrang.Variante("Mot de passe\u200b vide", "champ vide", "x", ["Cliquer sur\u202e Connexion"], ["Un message d'erreur s'affiche"])
    relue = batrang.relire(cachee, source())
    assert (relue.titre, relue.etapes) == ("Mot de passe vide", ["Cliquer sur Connexion"])


def test_un_dossier_des_chasses_qui_ne_se_lit_pas_ne_bloque_rien(tmp_path, monkeypatch):
    """Dossier verrouillé, disque réseau absent : la liste est vide, sans erreur. Le statut d'Alfred la lit à chaque
    chargement de sa page : une erreur ici empêcherait la page de s'ouvrir."""
    chasse_ecrite(tmp_path, "rien", "bug")
    assert len(batrang.chasses_a_decider(tmp_path / "rapports")) == 1
    vraie = Path.iterdir

    def verrouille(dossier):
        if dossier.name == "batrang":
            raise PermissionError("accès refusé")
        return vraie(dossier)

    monkeypatch.setattr(Path, "iterdir", verrouille)
    assert batrang.chasses_a_decider(tmp_path / "rapports") == []


def test_un_lien_vers_ailleurs_n_est_pas_une_chasse(tmp_path):
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    ailleurs = tmp_path / "ailleurs" / ecrite.dossier.name
    ailleurs.parent.mkdir()
    ecrite.dossier.rename(ailleurs)
    try:
        ecrite.dossier.symlink_to(ailleurs, target_is_directory=True)
    except OSError:
        pytest.skip("liens symboliques indisponibles ici")
    assert batrang.chasses_a_decider(tmp_path / "rapports") == []


def test_un_rejeu_dont_le_nom_de_dossier_est_abime_reste_du_texte(tmp_path):
    """Le nom du dossier du rejeu vient d'un fichier : s'il n'a pas la forme d'un dossier de chasse, aucun lien n'est écrit."""
    ecrite = chasse_ecrite(tmp_path, "rien", "bug")
    donnees = json.loads((ecrite.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["variantes"][1]["rejeux"] = [{"quand": "2026-12-25T17:45:00", "etat": "bug", "chasse": "../../hors_des_rapports", "constat": "x"}]
    (ecrite.dossier / "batrang.json").write_text(json.dumps(donnees), encoding="utf-8")
    batrang.ecrire(batrang.charger(ecrite.dossier))
    assert "| Rejouée le 25/12/2026 à 17:45 : le défaut s'est reproduit |" in section(page(ecrite), "Bugs à confirmer")
    assert "hors_des_rapports" not in (ecrite.dossier / "batrang.html").read_text(encoding="utf-8")


# --- Un rejeu est une petite chasse à part : une variante, et rien à décider chez elle --------------------------


def test_un_rejeu_s_ouvre_comme_une_chasse_d_une_variante(tmp_path):
    from types import SimpleNamespace

    moteur = SimpleNamespace(name="claude", model="claude-haiku-5-5")
    origine = {"chasse": "20261224-223000_ct_01", "variante": 2}
    ouverte = batrang.ouvrir(source(), [MAJUSCULES], moteur, tmp_path / "rapports", numeros=[2], rejeu_de=origine)
    assert ouverte.rejeu_de == origine and [p.numero for p in ouverte.passages] == [2]
    assert ouverte.dossier.parent == tmp_path / "rapports" / "batrang"  # avec les chasses, à l'écart des résultats du testeur
    assert batrang.ouvrir(source(), [MAJUSCULES], moteur, tmp_path / "rapports").rejeu_de is None


def test_un_rejeu_s_ecrit_et_se_relit(tmp_path):
    chasse = rejeu(tmp_path, "bug")
    batrang.ecrire(chasse)
    donnees = json.loads((chasse.dossier / "batrang.json").read_text(encoding="utf-8"))
    assert donnees["rejeu_de"] == {"chasse": "20261224-223000_ct_01", "variante": 2}
    assert donnees["appels"] == 6  # les appels de l'exécution : aucune IA n'a écrit de variante pour un rejeu
    assert batrang.charger(chasse.dossier) == chasse
    # Une chasse ordinaire s'écrit comme avant : son fichier ne parle pas de rejeu
    ordinaire = chasse_ecrite(tmp_path, "rien", "bug")
    assert "rejeu_de" not in json.loads((ordinaire.dossier / "batrang.json").read_text(encoding="utf-8"))
    assert batrang.charger(ordinaire.dossier).rejeu_de is None


@pytest.mark.parametrize("origine", [
    "20261224-223000_ct_01", [], {"chasse": "20261224-223000_ct_01"}, {"variante": 2},
    {"chasse": "../../ailleurs", "variante": 2}, {"chasse": "20261224-223000_ct_01/..", "variante": 2},
    {"chasse": "20261224-223000_ct_01", "variante": 0}, {"chasse": "20261224-223000_ct_01", "variante": "2"},
    {"chasse": "20261224-223000_ct_01", "variante": True}, {"chasse": 7, "variante": 2},
])
def test_un_rejeu_dont_l_origine_est_abimee_est_illisible(tmp_path, origine):
    chasse = rejeu(tmp_path, "bug")
    batrang.ecrire(chasse)
    donnees = json.loads((chasse.dossier / "batrang.json").read_text(encoding="utf-8"))
    donnees["rejeu_de"] = origine
    (chasse.dossier / "batrang.json").write_text(json.dumps(donnees), encoding="utf-8")
    with pytest.raises(ValueError, match="Cette chasse est illisible"):
        batrang.charger(chasse.dossier)


@pytest.mark.parametrize("etat, classe, mot, phrase", [
    ("bug", "KO", "Défaut reproduit", "Le défaut s'est reproduit au rejeu."),
    ("rien", "OK", "Défaut non reproduit", "Le défaut ne s'est pas reproduit au rejeu : l'application a réagi comme attendu."),
    ("a_relancer", "reserves", "Rien de sûr", "Le rejeu n'a pas donné de réponse nette : Site injoignable."),
])
def test_un_rejeu_conclut_sur_le_defaut_pas_sur_un_bug_a_confirmer(tmp_path, etat, classe, mot, phrase):
    chasse = rejeu(tmp_path, etat)
    assert batrang.conclure(chasse) == (classe, mot, phrase)
    assert batrang.a_decider(chasse) == []  # rien ne se décide sur un rejeu


def test_page_d_un_rejeu(tmp_path):
    chasse = rejeu(tmp_path, "bug")
    batrang.ecrire(chasse)
    texte = page(chasse)
    assert texte.startswith("# Batrang, rejeu d'une variante : CT-01 Connexion avec un utilisateur valide\n")
    resultat = section(texte, "Résultat")
    assert "**Défaut reproduit.** Le défaut s'est reproduit au rejeu." in resultat
    assert ("Rejeu demandé par le testeur : la variante V2 de la chasse du 24/12/2026 à 22:30. La décision, confirmer ou fausse "
            "piste, se prend sur cette chasse.") in resultat
    assert "[La chasse d'origine](../20261224-223000_ct_01/batrang.html)" in resultat
    assert "Bugs à confirmer" not in texte and "Pas encore rejouée" not in texte
    assert ("| Variantes jouées | Défaut reproduit | À revoir | Rien trouvé | Sans réponse | Appels à l'IA | Durée |\n"
            "|---|---|---|---|---|---|---|\n| 1 | 1 | 0 | 0 | 0 | 6 | 10 s |") in section(texte, "En chiffres")
    assert section(texte, "Défaut reproduit") == (
        "\n| Variante | Ce qu'elle cherche | Constat | Gravité, selon l'IA | Détail |\n|---|---|---|---|---|\n"
        "| V2 Identifiant en majuscules | L'identifiant ne devrait pas dépendre de la casse. (casse) | L'identifiant en majuscules est refusé "
        "| Majeure | [fiche d'anomalie](V2_identifiant_en_majuscules/anomalie.html), [rapport](V2_identifiant_en_majuscules/rapport.html) |\n")
    html_page = (chasse.dossier / "batrang.html").read_text(encoding="utf-8")
    assert '<p><a href="../20261224-223000_ct_01/batrang.html">La chasse d&#x27;origine</a></p>' in html_page
    assert "<title>Batrang, rejeu d&#x27;une variante : CT-01 Connexion avec un utilisateur valide</title>" in html_page


def test_page_d_un_rejeu_qui_ne_reproduit_rien(tmp_path):
    chasse = rejeu(tmp_path, "rien")
    batrang.ecrire(chasse)
    texte = page(chasse)
    assert "**Défaut non reproduit.**" in texte and "## Défaut reproduit" not in texte and "Bugs à confirmer" not in texte
    assert "| 1 | 0 | 0 | 1 | 0 | 6 | 10 s |" in section(texte, "En chiffres")


def test_un_rejeu_n_est_pas_une_chasse_a_decider(tmp_path):
    origine = chasse_ecrite(tmp_path, "rien", "bug")
    petit = rejeu(tmp_path, "bug")
    execution_ecrite(petit.dossier / "V2_identifiant_en_majuscules", "CT-01 V2 Identifiant en majuscules", "FAIL")
    batrang.ecrire(petit)
    # Le rejeu a retrouvé le défaut, mais c'est sur la chasse d'origine qu'il se décide : le rejeu n'est pas listé
    assert [chasse.dossier.name for chasse in batrang.chasses_a_decider(tmp_path / "rapports")] == [origine.dossier.name]
    avant = (petit.dossier / "batrang.json").read_text(encoding="utf-8")
    message = "Cette chasse est un rejeu : la décision se prend sur la chasse d'origine."
    with pytest.raises(ValueError, match=message):
        batrang.decider(petit.dossier, 2, "fausse_piste", QUAND)
    with pytest.raises(ValueError, match=message):
        batrang.confirmer(petit.dossier, 2, source(), tmp_path / "cas_de_test", tmp_path / "rapports", QUAND)
    with pytest.raises(ValueError, match=message):
        batrang.noter_rejeu(petit.dossier, 2, rejeu(tmp_path, "bug", datetime(2026, 12, 25, 18, 5)))
    assert (petit.dossier / "batrang.json").read_text(encoding="utf-8") == avant
    assert not (tmp_path / "cas_de_test").exists()


# --- Ce que le testeur a devant lui : les bugs à décider, chasse par chasse ----------------------------------------


def test_les_bugs_a_decider_de_toutes_les_chasses(tmp_path):
    ancienne = chasse_ecrite(tmp_path, "rien", "bug", "bug")
    batrang.decider(ancienne.dossier, 3, "fausse_piste", QUAND)
    recente = batrang.Chasse("CT-07 Panier", "https://boutique.exemple.fr/panier.html", datetime(2026, 12, 25, 10, 0),
                             tmp_path / "rapports" / "batrang" / "20261225-100000_ct_07", "claude (claude-haiku-5-5)",
                             [batrang.Passage(1, TOTAL, "bug", "FAIL", "Le total oublie la livraison", "bloquante", "V1_total", "rapport.html",
                                              "anomalie.html", 9, 20.0)])
    batrang.ecrire(recente)
    sans_bug = batrang.Chasse("CT-09 Aide", "https://boutique.exemple.fr/aide.html", datetime(2026, 12, 25, 11, 0),
                              tmp_path / "rapports" / "batrang" / "20261225-110000_ct_09", "claude (claude-haiku-5-5)",
                              [batrang.Passage(1, VIDE, "rien", "PASS", "L'application a réagi comme attendu.")])
    batrang.ecrire(sans_bug)
    illisible = tmp_path / "rapports" / "batrang" / "20261225-120000_ct_10"
    illisible.mkdir()
    (illisible / "batrang.json").write_text("{", encoding="utf-8")
    (tmp_path / "rapports" / "batrang" / "notes.txt").write_text("pas une chasse", encoding="utf-8")
    trouvees = batrang.chasses_a_decider(tmp_path / "rapports")
    assert [(chasse.dossier.name, [p.numero for p in batrang.a_decider(chasse)]) for chasse in trouvees] == [
        ("20261225-100000_ct_07", [1]), ("20261224-223000_ct_01", [2])]  # la plus récente d'abord ; ni chasse sans bug, ni fichier abîmé
    assert batrang.chasses_a_decider(tmp_path / "absent") == []
