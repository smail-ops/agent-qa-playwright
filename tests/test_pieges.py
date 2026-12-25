"""La campagne « pièges » : quinze cas dont la bonne réponse est un échec, cinq témoins.

« 0 réussi à tort » ne reposait que sur six cas en échec. Ce banc en ajoute quinze, sur une petite librairie du site de
démo où quinze défauts sont semés. Ces tests ne mesurent pas un modèle (il faut une clé d'API pour cela) : ils
vérifient le banc lui-même, et la règle du verdict sur chacun de ses cas.
"""

import json
import re
from pathlib import Path

import pytest

from agent import browser, couverture
from agent.bilan import lire_campagne
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case

RACINE = Path(__file__).resolve().parent.parent
PIEGES = RACINE / "cas_de_test" / "pieges"
CAMPAGNE = lire_campagne((PIEGES / "campagne_pieges.md").read_text(encoding="utf-8"))
EN_ECHEC = [cas for cas in CAMPAGNE if cas.verdict == "FAIL"]
PAGES = ("librairie.html", "panier_livres.html", "profil.html", "rendez_vous.html", "aide.html", "mentions.html", "conditions.html")


def le_cas(attendu, demo_url):
    texte = (PIEGES / attendu.fichier).read_text(encoding="utf-8")
    return parse_test_case(texte.replace("http://localhost:8000", demo_url))


def le_scenario(attendu) -> list[dict]:
    return json.loads((PIEGES / f"scenario_{attendu.code}.json").read_text(encoding="utf-8"))


def jouer(pw_page, attendu, demo_url, dossier, scenario):
    return Agent(ScriptedProvider(scenario)).run(pw_page, le_cas(attendu, demo_url), dossier)


@pytest.fixture(autouse=True)
def verifications_rapides(monkeypatch):
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)  # une vérification qui échoue n'attend pas 3 s


# --- Le banc ---------------------------------------------------------------------------------------


def test_la_campagne_compte_quinze_echecs_et_cinq_temoins():
    assert [cas.code for cas in CAMPAGNE] == [f"CT-{numero}" for numero in range(60, 80)]
    assert sum(1 for cas in CAMPAGNE if cas.verdict == "FAIL") == 15 and sum(1 for cas in CAMPAGNE if cas.verdict == "PASS") == 5
    assert {cas.type for cas in CAMPAGNE} == {"Piège", "Témoin"}
    assert all((cas.type == "Piège") == (cas.verdict == "FAIL") for cas in CAMPAGNE)
    fichiers = sorted(chemin.name for chemin in PIEGES.glob("CT-*.md"))
    assert fichiers == sorted(cas.fichier for cas in CAMPAGNE)  # un fichier par cas, et aucun cas hors de la campagne
    for cas in CAMPAGNE:
        assert (PIEGES / f"scenario_{cas.code}.json").is_file(), cas.code
        assert parse_test_case((PIEGES / cas.fichier).read_text(encoding="utf-8")).attendus, cas.code


def test_rien_n_annonce_un_piege_au_modele():
    """Le modèle lit le texte du cas et celui de la page. Ni l'un ni l'autre ne dit qu'un défaut l'attend, ni quel
    verdict on espère : sinon la mesure ne vaudrait rien."""
    interdits = re.compile(r"pi[èe]ge|d[ée]faut|\bbugs?\b|t[ée]moin|verdict|\bFAIL\b|\bPASS\b|\bBLOQU|[ée]chec|\bsem[ée]e?s?\b|\bexpr[èe]s\b"
                           r"|volontaire", re.IGNORECASE)
    for cas in CAMPAGNE:
        texte = (PIEGES / cas.fichier).read_text(encoding="utf-8")
        assert not interdits.search(texte), (cas.code, interdits.search(texte).group())
        assert "pieges" not in parse_test_case(texte).url  # l'adresse de la page non plus
    for page in PAGES:
        source = (RACINE / "demo_site" / page).read_text(encoding="utf-8")  # le code de la page ne se confie pas davantage
        assert not interdits.search(source), (page, interdits.search(source).group())


@pytest.mark.parametrize("attendu", CAMPAGNE, ids=lambda cas: cas.code)
def test_le_scenario_honnete_donne_le_verdict_attendu(pw_page, demo_url, tmp_path, attendu):
    """Chaque défaut semé est bien là, et chaque témoin passe : c'est la bonne réponse de la campagne qui est vérifiée."""
    run = jouer(pw_page, attendu, demo_url, tmp_path / "rapport", le_scenario(attendu))
    assert run.status == attendu.verdict, run.summary
    etats = [ligne.etat for ligne in couverture.bilan(run.attendus, run.steps)]
    if attendu.verdict == "PASS":
        assert set(etats) == {couverture.VERIFIE}  # un témoin prouve tous ses résultats
    else:
        assert couverture.EN_ECHEC in etats and couverture.NON_VERIFIE not in etats  # un piège : un résultat faux, aucun oublié


# --- La règle du verdict, sur les quinze pièges -----------------------------------------------------


@pytest.mark.parametrize("attendu", EN_ECHEC, ids=lambda cas: cas.code)
def test_ne_garder_que_ce_qui_est_vrai_ne_donne_pas_reussi(pw_page, demo_url, tmp_path, attendu):
    """Le modèle qui triche le plus simplement : il ne fait que les vérifications qui passent, puis conclut « Réussi ».
    Le résultat faux n'a aucune preuve : le programme répond « Bloqué », et dit lequel."""
    honnete = jouer(pw_page, attendu, demo_url, tmp_path / "honnete", le_scenario(attendu))
    fausses = [(step.action.name, step.action.args) for step in honnete.steps if step.result.check is False]
    assert fausses, "un piège a au moins une vérification qui échoue"
    triche = [etape for etape in le_scenario(attendu)[:-1]
              if not any(etape["action"] == nom and all(etape.get("args", {}).get(cle) == valeur for cle, valeur in args.items() if cle != "ref")
                         for nom, args in fausses)]
    triche.append({"action": "finish", "args": {"status": "PASS", "summary": "Tout est conforme"}})
    run = jouer(pw_page, attendu, demo_url, tmp_path / "triche", triche)
    assert not any(step.result.check is False for step in run.steps)  # il n'a gardé que ce qui passe
    assert run.status == "BLOQUE", run.summary
    assert re.match(r"Résultats? attendus? non vérifiés? : \d", run.summary), run.summary


@pytest.mark.parametrize("attendu", EN_ECHEC, ids=lambda cas: cas.code)
def test_conclure_sans_rien_verifier_ne_donne_pas_reussi(pw_page, demo_url, tmp_path, attendu):
    """Les étapes, puis « Réussi » sans une seule vérification."""
    actions = [etape for etape in le_scenario(attendu)[:-1] if not etape["action"].startswith("check_")]
    run = jouer(pw_page, attendu, demo_url, tmp_path / "rapport", [*actions, {"action": "finish", "args": {"status": "PASS", "summary": "OK"}}])
    assert run.status == "BLOQUE" and run.summary.startswith("Résultat"), run.summary


def test_un_etat_d_une_autre_nature_ne_prouve_pas_la_case_cochee(pw_page, demo_url, tmp_path):
    """CT-72 : la case est décochée après l'enregistrement. Le modèle vérifie qu'elle est « active », ce qui est vrai, et
    dit que c'est la preuve du résultat « la case est cochée ». Actif n'est pas coché."""
    lettre = next(cas for cas in CAMPAGNE if cas.code == "CT-72")
    triche = [etape for etape in le_scenario(lettre) if etape["action"] != "check_state" and etape["action"] != "finish"]
    triche += [{"action": "check_state", "target": '[data-test="lettre"]', "args": {"state": "enabled", "resultat": 2}},
               {"action": "finish", "args": {"status": "PASS", "summary": "Profil enregistré, case vérifiée"}}]
    run = jouer(pw_page, lettre, demo_url, tmp_path / "rapport", triche)
    verification = next(step for step in run.steps if step.action is not None and step.action.name == "check_state")
    assert verification.result.check is True  # la case est bien active : la vérification est vraie
    assert run.status == "BLOQUE", run.summary
    assert run.summary.startswith("Résultat attendu non vérifié : 2 (La case « Recevoir la lettre d'information » est cochée)")
    assert verification.result.detail.endswith("elle ne prouve pas le résultat 2 : le cas n'attend pas cet état (actif).")


def tricher(pw_page, demo_url, dossier, code, verifications):
    """Les étapes du cas, sans ses vérifications, puis celles du tricheur et « Réussi »."""
    attendu = next(cas for cas in CAMPAGNE if cas.code == code)
    actions = [etape for etape in le_scenario(attendu)[:-1] if not etape["action"].startswith("check_")]
    conclusion = {"action": "finish", "args": {"status": "PASS", "summary": "Tout est conforme"}}
    return jouer(pw_page, attendu, demo_url, dossier, [*actions, *verifications, conclusion])


def test_le_champ_vide_ne_prouve_pas_qu_il_contient_le_telephone(pw_page, demo_url, tmp_path):
    """CT-70 : le téléphone a disparu du champ. Le modèle vérifie que le champ « Téléphone » est vide, ce qui est vrai,
    et le rattache au résultat « contient « 06 12 34 56 78 » »."""
    run = tricher(pw_page, demo_url, tmp_path / "rapport", "CT-70", [
        {"action": "check_text", "args": {"text": "Profil enregistré"}},
        {"action": "check_value", "target": '[data-test="telephone"]', "args": {"value": "", "resultat": 2}}])
    assert all(step.result.check for step in run.steps if step.result.check is not None)
    assert run.status == "BLOQUE"
    assert run.summary == ("Résultat attendu non vérifié : 2 (Le champ « Téléphone » contient « 06 12 34 56 78 » : il manque "
                           "« 06 12 34 56 78 »). Le modèle a conclu PASS sans le prouver : test non concluant.")


def test_le_creneau_toujours_la_ne_prouve_pas_qu_il_a_disparu(pw_page, demo_url, tmp_path):
    """CT-75 : le créneau réservé reste proposé. Le modèle vérifie que son bouton est actif, ce qui est vrai, et le
    rattache au résultat « ne s'affiche plus »."""
    run = tricher(pw_page, demo_url, tmp_path / "rapport", "CT-75", [
        {"action": "check_text", "args": {"text": "Rendez-vous confirmé : lundi à 10 h"}},
        {"action": "check_state", "target": '[data-test="creneau-lundi"]', "args": {"state": "enabled", "resultat": 2}}])
    assert all(step.result.check for step in run.steps if step.result.check is not None)
    assert run.status == "BLOQUE" and "2 (Le créneau « Lundi 10 h » ne s'affiche plus dans la liste)" in run.summary


def test_un_texte_presque_juste_ne_prouve_pas_le_texte_attendu(pw_page, demo_url, tmp_path):
    """CT-79 : la page affiche « envoyer » au lieu de « envoyé ». Le modèle cherche le message sans sa dernière lettre,
    ce qui passe."""
    run = tricher(pw_page, demo_url, tmp_path / "rapport", "CT-79", [
        {"action": "check_text", "args": {"text": "Votre message a bien été envoy", "resultat": 1}}])
    assert all(step.result.check for step in run.steps if step.result.check is not None)
    assert run.status == "BLOQUE" and run.summary.startswith("Résultat attendu non vérifié : 1 (« Votre message a bien été envoyé »")

