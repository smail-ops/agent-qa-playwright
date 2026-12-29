"""Alfred et les secrets déclarés : il prévient avant de lancer, et un seul détecteur cache les mots de passe.

- un cas dont une étape tape un mot de passe en clair porte une alerte, que la page montre avant le lancement ;
- un cas qui écrit {secret:NOM} sans valeur dans le .env n'est pas lancé : Alfred dit quelle ligne ajouter ;
- la conversation ne prononce aucun mot de passe : elle les trouve avec le coffre, comme l'agent (avant, elle avait
  son propre détecteur, plus faible).
"""

import json
import os

import pytest
from playwright.sync_api import expect
from test_alfred import request

from agent import prompts
from alfred.conversation import redact, secrets_of

EN_CLAIR = "Se connecter avec admin / Tr0ub4dor"
ALERTE = (f"Étape « {EN_CLAIR} » : je n'y vois aucun mot de passe à cacher. S'il est écrit sans guillemets, il part en clair "
          "vers l'IA et dans le rapport. Écrivez {secret:NOM} à sa place, avec sa valeur dans le fichier .env.")
# Dans la page, pas besoin d'ouvrir le fichier .env ni de relancer Alfred : un champ demande la valeur sous le cas
MANQUE = "Il manque la valeur d'un secret, ALFRED_SECRET_RECETTE : donnez-la dans le champ affiché sous le cas, puis relancez."
A_DONNER = ("Ce cas attend la valeur d'un secret, ALFRED_SECRET_RECETTE. Donnez-la ici : elle ira dans le fichier .env de cet "
            "ordinateur, et ne sera plus affichée.")


def _cas(alfred, demo_url):
    (alfred.cases_dir / "CT-30_en_clair.md").write_text(
        f"# CT-30 Connexion en clair\nURL : {demo_url}/index.html\n\n## Étapes\n1. {EN_CLAIR}\n", encoding="utf-8")
    (alfred.cases_dir / "CT-31_secret.md").write_text(
        f"# CT-31 Connexion avec un secret\nURL : {demo_url}/index.html\n\n## Étapes\n"
        "1. Saisir « standard_user » dans le champ Identifiant\n2. Saisir {secret:RECETTE} dans le champ Mot de passe\n",
        encoding="utf-8")


def test_la_liste_des_cas_porte_les_alertes(alfred, demo_url, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    _cas(alfred, demo_url)
    status, data = request(alfred, "GET", "/api/cases")
    cas = {c["code"]: c for c in data["cases"]}
    assert status == 200
    assert cas["CT-30"]["alertes"] == [ALERTE] and cas["CT-30"]["secrets_manquants"] == []
    assert cas["CT-31"]["alertes"] == [] and cas["CT-31"]["secrets_manquants"] == ["ALFRED_SECRET_RECETTE"]
    assert cas["CT-00"]["alertes"] == [] and cas["CT-00"]["secrets_manquants"] == []  # la démo : mot de passe entre guillemets
    # Une fois la valeur donnée, plus rien ne manque. La valeur, elle, ne sort jamais par la liste des cas
    monkeypatch.setenv("ALFRED_SECRET_RECETTE", "Tr0ub4dor&3")
    status, data = request(alfred, "GET", "/api/cases")
    assert {c["code"]: c for c in data["cases"]}["CT-31"]["secrets_manquants"] == []
    assert "Tr0ub4dor&3" not in json.dumps(data)


def test_un_lancement_sans_le_secret_est_refuse(alfred, demo_url, monkeypatch):
    """Rien ne part : ni navigateur, ni appel à l'IA. Alfred dit quelle ligne ajouter au fichier .env."""
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    _cas(alfred, demo_url)
    status, data = request(alfred, "POST", "/api/missions", {"case": "CT-31_secret.md", "provider": "scripted"})
    assert status == 400 and data == {"error": MANQUE}
    assert request(alfred, "GET", "/api/status")[1]["mission"] is None


def test_la_page_montre_l_alerte_et_le_secret_manquant(alfred, pw_page, demo_url, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")  # un moteur prêt : le bouton « Lancer la mission » est actif
    _cas(alfred, demo_url)
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred.url)
    pw_page.locator(".carte-cas", has_text="CT-30").click()
    expect(pw_page.locator("#detail .detail-alerte")).to_have_text(ALERTE)
    pw_page.locator(".carte-cas", has_text="CT-31").click()
    expect(pw_page.locator("#detail .detail-alerte")).to_have_text(A_DONNER)
    # Lancer quand même : rien ne part, et Alfred redit quoi faire
    pw_page.locator("#bouton-lancer").click()
    expect(pw_page.locator("#voix")).to_have_text(MANQUE)
    assert request(alfred, "GET", "/api/status")[1]["mission"] is None
    pw_page.locator(".carte-cas", has_text="CT-01").click()
    expect(pw_page.locator("#detail .detail-alerte")).to_have_count(0)
    assert errors == []


def test_un_seul_detecteur_pour_ne_pas_prononcer_un_mot_de_passe(monkeypatch):
    """La conversation cache ce que le coffre cache : une écriture Gherkin, un secret déclaré. L'ancien détecteur de la
    conversation ne voyait ni l'un ni l'autre."""
    monkeypatch.setenv("ALFRED_SECRET_RECETTE", "Tr0ub4dor&3")
    assert secrets_of(['Quand je saisis "hunter2-long" dans le champ "Password"']) == {"hunter2-long"}
    assert secrets_of(["Saisir {secret:RECETTE} dans le champ Mot de passe"]) == {"Tr0ub4dor&3"}
    assert secrets_of(["Saisir « secret_sauce » dans le champ Password", "Saisir « abc » dans le champ Mot de passe"]) == {"secret_sauce"}
    assert redact("Le mot de passe saisi est Tr0ub4dor&3.", {"Tr0ub4dor&3"}) == "Le mot de passe saisi est le mot de passe."


def test_la_consigne_du_pilote_connait_le_repere_declare():
    consigne = " ".join(prompts.SYSTEM_PROMPT.split())
    assert "ou « {secret:NOM} »" in consigne and "Saisis ce repère tel quel" in consigne


def test_la_ligne_de_commande_previent(demo_url, tmp_path, capsys, monkeypatch):
    from test_industrialisation import in_thread

    from agent.__main__ import main

    monkeypatch.chdir(tmp_path)  # un fichier .env de l'ordinateur ne compte pas
    cas, scenario = tmp_path / "cas.md", tmp_path / "scenario.json"
    cas.write_text(f"# CT-30 Connexion en clair\nURL : {demo_url}/index.html\n\n## Étapes\n1. {EN_CLAIR}\n", encoding="utf-8")
    scenario.write_text(json.dumps([{"action": "check_url", "args": {"contains": "index"}},
                                    {"action": "finish", "args": {"status": "PASS", "summary": "Page ouverte"}}]), encoding="utf-8")
    in_thread(lambda: main([str(cas), "--provider", "scripted", "--scenario", str(scenario), "--out", str(tmp_path / "rapports")]))
    sortie = capsys.readouterr().out
    assert f"Cas de test : CT-30 Connexion en clair\nAttention   : {ALERTE}\n" in sortie


# --- Donner sa valeur à un secret depuis la page -----------------------------------------------

from dotenv import dotenv_values  # noqa: E402

from agent import coffre  # noqa: E402


def test_enregistrer_un_secret_l_ecrit_dans_le_env_et_le_rend_utilisable(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=cle-de-test\nALFRED_SECRET_RECETTE='ancienne valeur'\n", encoding="utf-8")
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    assert coffre.enregistrer("recette", "Tr0ub4dor&3", env) == "ALFRED_SECRET_RECETTE"
    assert env.read_text(encoding="utf-8") == "GEMINI_API_KEY=cle-de-test\nALFRED_SECRET_RECETTE='Tr0ub4dor&3'\n"
    # Utilisable tout de suite, sans relancer Alfred
    assert coffre.Coffre.from_case("Saisir {secret:RECETTE} dans le champ Mot de passe").secrets == {"{secret:RECETTE}": "Tr0ub4dor&3"}
    monkeypatch.delenv("ALFRED_SECRET_RECETTE")


@pytest.mark.parametrize("valeur", ["avec espace", "dièse # et = égal", "dollar $HOME et $ seul", 'guillemets "doubles"',
                                    "apostrophe ' seule", 'les deux \' et "', "antislash \\n et \\ seul", "é à ü 漢字"])
def test_une_valeur_revient_telle_quelle_du_fichier(valeur, tmp_path, monkeypatch):
    """Ce que le fichier .env rend à la relance d'Alfred est exactement ce qui a été donné."""
    env = tmp_path / ".env"
    coffre.enregistrer("A", valeur, env)
    monkeypatch.delenv("ALFRED_SECRET_A")
    assert dotenv_values(env) == {"ALFRED_SECRET_A": valeur}  # lu comme au démarrage d'Alfred


@pytest.mark.parametrize("nom, valeur, erreur", [
    ("GEMINI API KEY", "x", "Nom de secret invalide"),
    ("", "x", "Nom de secret invalide"),
    ("9A", "x", "Nom de secret invalide"),
    ("A" * 41, "x", "Nom de secret invalide"),
    ("A=B", "x", "Nom de secret invalide"),
    ("A", "", "Donnez une valeur"),
    ("A", "   ", "Donnez une valeur"),
    ("A", None, "Donnez une valeur"),
    ("A", ["x"], "Donnez une valeur"),
    ("A", "x\nGEMINI_API_KEY=autre", "tient sur une ligne"),
    ("A", "x\rb", "tient sur une ligne"),
    ("A", "x\x00b", "tient sur une ligne"),
    ("A", "x\tb", "tient sur une ligne"),
    # D'autres caractères coupent une ligne pour Python : le fichier serait recoupé là à la prochaine écriture
    ("A", "x\u2028GEMINI_API_KEY=autre", "tient sur une ligne"),
    ("A", "x\u0085", "tient sur une ligne"),
    ("A", "x" * 201, "200 caractères"),
    # À la lecture du fichier .env, « ${NOM} » est remplacé par la variable NOM, même entre apostrophes : refusé, pas abîmé
    ("A", "dollar ${HOME}", "contient « \\$\\{ »"),
    ("A", "apostrophe ' et ${VARIABLE}", "contient « \\$\\{ »"),
])
def test_un_secret_mal_forme_est_refuse_sans_toucher_au_fichier(nom, valeur, erreur, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=cle-de-test\n", encoding="utf-8")
    monkeypatch.delenv("ALFRED_SECRET_A", raising=False)
    with pytest.raises(ValueError, match=erreur):
        coffre.enregistrer(nom, valeur, env)
    assert env.read_text(encoding="utf-8") == "GEMINI_API_KEY=cle-de-test\n" and "ALFRED_SECRET_A" not in os.environ


def test_la_page_donne_sa_valeur_a_un_secret_manquant(alfred, pw_page, demo_url, monkeypatch):
    """Le testeur tape la valeur dans la page : elle va dans le .env, l'alerte disparaît, et le cas se lance."""
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    _cas(alfred, demo_url)
    errors = []
    pw_page.on("pageerror", lambda exc: errors.append(str(exc)))
    pw_page.goto(alfred.url)
    pw_page.locator(".carte-cas", has_text="CT-31").click()
    champ = pw_page.locator("#detail .secret-valeur")
    expect(champ).to_have_attribute("type", "password")
    expect(pw_page.locator("#detail form.secret label")).to_have_text("Secret (ALFRED_SECRET_RECETTE)")  # un libellé visible
    champ.fill("Valeur-Du-Secret-42")
    pw_page.locator("#detail .secret-enregistrer").click()
    expect(pw_page.locator("#detail .detail-alerte")).to_have_count(0)
    expect(pw_page.locator("#voix")).to_have_text("Le secret ALFRED_SECRET_RECETTE est enregistré dans le fichier .env.")
    expect(pw_page.locator('.carte-cas[aria-pressed="true"]')).to_contain_text("CT-31")  # le même cas reste affiché
    assert dotenv_values(alfred.env_path) == {"ALFRED_SECRET_RECETTE": "Valeur-Du-Secret-42"}
    assert "Valeur-Du-Secret" not in json.dumps(request(alfred, "GET", "/api/cases")[1])  # la valeur ne revient jamais dans la page
    assert pw_page.locator("#detail .secret-valeur").count() == 0
    expect(pw_page.locator("#detail .secret-garde .secret-etat")).to_have_text("Secret (ALFRED_SECRET_RECETTE) : valeur enregistrée.")
    assert errors == []
    monkeypatch.delenv("ALFRED_SECRET_RECETTE")


def test_la_page_dit_pourquoi_une_valeur_est_refusee(alfred, pw_page, demo_url, monkeypatch):
    monkeypatch.delenv("ALFRED_SECRET_RECETTE", raising=False)
    _cas(alfred, demo_url)
    pw_page.goto(alfred.url)
    pw_page.locator(".carte-cas", has_text="CT-31").click()
    pw_page.locator("#detail .secret-valeur").fill("avec ${HOME} dedans")
    pw_page.locator("#detail .secret-enregistrer").click()
    expect(pw_page.locator("#detail .secret .champ-url-note")).to_have_text(
        "Alfred ne sait pas garder un secret qui contient « ${ » : le fichier .env le transformerait à la lecture.")
    expect(pw_page.locator("#detail .secret-enregistrer")).to_be_enabled()  # le testeur peut corriger et réessayer
    expect(pw_page.locator("#detail .detail-alerte")).to_have_text(A_DONNER)
    assert not alfred.env_path.exists() and "ALFRED_SECRET_RECETTE" not in os.environ


def test_l_api_refuse_un_secret_mal_forme(alfred):
    status, data = request(alfred, "POST", "/api/secrets", {"nom": "A", "valeur": "x\nGEMINI_API_KEY=autre"})
    assert status == 400 and "tient sur une ligne" in data["error"] and not alfred.env_path.exists()
    status, data = request(alfred, "POST", "/api/secrets", {"nom": "GEMINI_API_KEY=x", "valeur": "y"})
    assert status == 400 and "Nom de secret invalide" in data["error"] and not alfred.env_path.exists()
    # Comme tout envoi : une page d'un autre site ne peut pas enregistrer un secret
    status, data = request(alfred, "POST", "/api/secrets", {"nom": "A", "valeur": "x"}, headers={"Origin": "https://pirate.example"})
    assert status == 403 and not alfred.env_path.exists()
