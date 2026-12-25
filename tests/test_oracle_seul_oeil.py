"""Oracle est le seul œil d'Alfred : la « vision » n'existe plus.

Demandé le 25/12/2026 : la case « Vision » était restée à côté de la case « Oracle », alors qu'Oracle devait la
remplacer entièrement. Plus de capture envoyée au pilote à chaque tour, plus de captures envoyées avec l'analyse d'un
site : ni case, ni option, ni ligne dans le rapport. « Oracle interdit » veut dire, sans exception, qu'aucune capture
ne part à l'IA.

Depuis, demandé le même jour : c'est Oracle qui regarde les pages pendant l'analyse d'un site, pour ne rien perdre
(test_oracle_analyse.py). Le modèle qui rédige les user stories, lui, ne reçoit toujours que du texte.
"""

import dataclasses
import inspect
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_agent import make_case
from test_alfred import alfred, read_events, request  # noqa: F401  (alfred : le serveur des tests)
from test_oracle import DIAGNOSTIC, Pilote, avis, commande, fin, mission, regard

from agent import analyse, bilan, browser, prompts, propositions, runner
from agent.execution import run_case
from agent.runner import Agent, RunResult
from alfred import conversation, missions
from alfred import server as alfred_server

RACINE = Path(__file__).resolve().parent.parent


@pytest.fixture
def captures(monkeypatch):
    """Compte les captures masquées prises pour l'IA pendant un test : il n'y a plus qu'un endroit qui en prend."""
    prises = []
    vraie = runner.vision_screenshot

    def espion(*args, **options):
        prises.append(options.get("entiere"))
        return vraie(*args, **options)

    monkeypatch.setattr(runner, "vision_screenshot", espion)
    return prises


def test_le_pilote_ne_peut_plus_recevoir_de_capture(pw_page, demo_url, tmp_path, captures):
    """Aucun réglage ne joint une capture aux tours du pilote : seul Oracle regarde, quand le pilote le demande."""
    for fonction in (Agent.__init__, run_case, missions.MissionManager.start, missions.MissionManager.start_chasse):
        assert "vision" not in inspect.signature(fonction).parameters, fonction.__qualname__
    assert "vision" not in {champ.name for champ in dataclasses.fields(RunResult)}
    assert "vision" not in {champ.name for champ in dataclasses.fields(missions.Options)}
    assert "screenshot" not in {champ.name for champ in dataclasses.fields(browser.Observation)}  # l'état de la page : du texte
    assert list(inspect.signature(prompts.system_prompt).parameters) == ["oracle"] and not hasattr(prompts, "VISION_PROMPT")
    for consignes in (prompts.system_prompt(), prompts.system_prompt(oracle=False)):
        assert "Vision" not in consignes and "jointe à chaque tour" not in consignes

    pilote = Pilote([{"action": "check_text", "args": {"text": "Boutique"}}, regard("Le logo s'affiche"),
                     avis(True, "Le logo est en haut à gauche."), fin("PASS", "ok")])
    run = Agent(pilote).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert run.status == "PASS" and len(pilote.tours) == 3  # trois tours du pilote, en texte
    assert len(captures) == 1  # une seule capture a été prise pour l'IA pendant tout le test : celle qu'Oracle a reçue
    assert len(pilote.regards) == 1 and len(pilote.regards[0][2]) == 1


def test_oracle_interdit_plus_aucune_capture_ne_part(demo_url, tmp_path, monkeypatch, captures):
    """Pour une application confidentielle : Oracle décoché, pas une image ne part, ni au pilote ni avec le diagnostic."""
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    run, pilote = mission(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Texte introuvable"}}, regard(),
                                               fin("FAIL", "Le texte manque."), DIAGNOSTIC], oracle=False)
    assert run.status == "FAIL" and run.regards == [] and len(pilote.tours) == 3
    assert captures == []  # pas une capture n'a été prise pour l'IA
    assert [images for _, _, images in pilote.regards] == [[]]  # un seul appel hors pilote, le diagnostic : sans image
    assert not list(run.out_dir.rglob("*-ia.jpg")) and not list(run.out_dir.rglob("*-oracle.jpg"))


def test_rapports_sans_ligne_vision(demo_url, tmp_path):
    run, _ = mission(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Produits"}}, fin("PASS", "ok")])
    rapport, page = run.report_path.read_text(encoding="utf-8"), run.html_path.read_text(encoding="utf-8")
    assert "Vision" not in rapport and "Vision" not in page
    assert "| Oracle | n'a pas regardé l'écran : aucune capture n'est partie à l'IA |" in rapport
    assert "<tr><th>Oracle</th><td>n&#x27;a pas regardé l&#x27;écran : aucune capture n&#x27;est partie à l&#x27;IA</td></tr>" in page
    resultat = json.loads((run.out_dir / "resultat.json").read_text(encoding="utf-8"))
    assert "vision" not in resultat and resultat["oracle"] is None


def test_ligne_de_commande_ancienne_option_vision(demo_url, tmp_path, capsys, monkeypatch):
    """Une ancienne commande avec --vision ne plante pas : elle dit qu'Oracle a pris la suite, et le test se joue."""
    monkeypatch.delenv("AGENT_VISION", raising=False)
    scenario = [regard(), avis(True, "Chaque carte a son image."), fin("PASS", "ok")]
    note = "Note        : l'option --vision n'existe plus. Oracle regarde l'écran quand un résultat se vérifie à l'œil."
    assert commande(demo_url, tmp_path, scenario) == 0
    sortie = capsys.readouterr().out
    assert "vision" not in sortie.lower().replace("agent de vision", "") and "Note" not in sortie

    assert commande(demo_url, tmp_path, scenario, "--vision") == 0
    sortie = capsys.readouterr().out
    assert sortie.count(note) == 1 and "Vision      :" not in sortie
    assert "Oracle      : a regardé l'écran à l'étape 2" in sortie

    # Le réglage du fichier .env n'a plus d'effet non plus : la console dit quoi en faire
    monkeypatch.setenv("AGENT_VISION", "1")
    assert commande(demo_url, tmp_path, scenario) == 0
    assert ("Note        : le réglage AGENT_VISION n'a plus d'effet (tu peux retirer sa ligne du fichier .env). "
            "Oracle regarde l'écran quand un résultat se vérifie à l'œil.") in capsys.readouterr().out
    monkeypatch.setenv("AGENT_VISION", "0")
    assert commande(demo_url, tmp_path, scenario) == 0 and "Note" not in capsys.readouterr().out

    # L'aide ne propose plus l'option
    from agent.__main__ import main

    with pytest.raises(SystemExit):
        main(["--help"])
    aide = capsys.readouterr().out
    assert "--vision" not in aide and "--sans-oracle" in aide


CAMPAGNE = """| Cas | Site | Type | {colonne} | Verdict attendu | Raison |
|---|---|---|---|---|---|
| CT-19 | Site B | Parcours normal | oui | FAIL | Deux images cassées. |
| CT-20 | Site B | Parcours normal |  | PASS | Rien à signaler. |
"""


def test_campagne_un_cas_qui_se_verifie_a_l_oeil(tmp_path):
    """La colonne « Visuel » dit qu'un cas se vérifie à l'œil : c'est Oracle qui regarde. Les anciens fichiers (« Vision ») se lisent encore."""
    for colonne in ("Visuel", "visuel", "Vision"):
        cas = bilan.lire_campagne(CAMPAGNE.format(colonne=colonne))
        assert [(c.code, c.visuel) for c in cas] == [("CT-19", True), ("CT-20", False)], colonne
    assert not hasattr(cas[0], "vision")
    for fichier in ("terrain/campagne.md", "jamais_vus/campagne_jamais_vus.md", "non_regression/campagne_non_regression.md"):
        texte = (RACINE / "cas_de_test" / fichier).read_text(encoding="utf-8")
        assert "| Cas | Site | Type | Visuel | Verdict attendu | Raison |" in texte and "--vision" not in texte, fichier
    assert [c.code for c in bilan.lire_campagne((RACINE / "cas_de_test/terrain/campagne.md").read_text(encoding="utf-8")) if c.visuel] == ["CT-30"]

    def execution(dossier, **resultat):
        return bilan.execution_depuis({"titre": "CT-19 Images", "statut": "FAIL", "conclusion": "Images cassées.", **resultat}, dossier, True)

    def remarques(passage):
        (ligne,) = bilan.comparer(bilan.lire_campagne(CAMPAGNE.format(colonne="Visuel"))[:1], [passage])
        return ligne.remarques

    sans = "lancé sans qu'Oracle regarde l'écran, alors que le cas se vérifie à l'œil"
    assert sans in remarques(execution("20261225-100000_ct_19", oracle=None))
    assert sans not in remarques(execution("20261225-100100_ct_19", oracle={"modele": "gemini (x)", "etapes": [2]}))
    # Une exécution d'avant : le pilote voyait l'écran (ancienne option --vision), le cas a bien été regardé
    assert sans not in remarques(execution("20261223-100000_ct_19", vision=True, oracle=None))


def test_campagne_lance_sans_option_vision(demo_url, tmp_path, capsys, monkeypatch):
    """La campagne ne règle plus rien pour un cas « visuel » : Oracle est là pour tous les cas. Elle le dit au passage."""
    from test_industrialisation import in_thread

    from agent import campagne

    cas = tmp_path / "CT-19_images.md"
    cas.write_text(f"# CT-19 Images\nURL : {demo_url}/inventory.html\n\n## Résultats attendus\n- Chaque produit a sa propre image\n",
                   encoding="utf-8")
    (tmp_path / "scenario_CT-19.json").write_text(json.dumps([regard(), avis(False, "Cadres vides."), fin("FAIL", "Images cassées.")]),
                                                  encoding="utf-8")
    (tmp_path / "CT-20_accueil.md").write_text(f"# CT-20 Accueil\nURL : {demo_url}/index.html\n", encoding="utf-8")
    (tmp_path / "scenario_CT-20.json").write_text(json.dumps([{"action": "check_url", "args": {"contains": "index"}}, fin("PASS", "ok")]),
                                                  encoding="utf-8")
    fichier = tmp_path / "campagne.md"
    fichier.write_text("| Cas | Site | Type | Visuel | Verdict attendu | Raison |\n|---|---|---|---|---|---|\n"
                       "| [CT-19](CT-19_images.md) | Site B | Parcours normal | oui | FAIL | Images cassées. |\n"
                       "| [CT-20](CT-20_accueil.md) | Site B | Parcours normal |  | PASS | Rien à signaler. |\n", encoding="utf-8")
    recus = {}
    vrai = campagne.run_case

    def espion(*args, **options):
        recus.update(options)
        return vrai(*args, **options)

    monkeypatch.setattr(campagne, "run_case", espion)
    monkeypatch.chdir(tmp_path)
    code = in_thread(lambda: campagne.main(["--campagne", str(fichier), "--provider", "scripted", "--pause", "0"]))
    sortie = capsys.readouterr().out
    assert code == 0, sortie
    assert "vision" not in recus and "CT-19_images.md (se vérifie à l'œil : Oracle regarde)\n" in sortie
    assert "CT-20_accueil.md\n" in sortie  # un cas ordinaire : rien à signaler à son lancement
    assert "avec la vision" not in sortie


# --- Dans Alfred --------------------------------------------------------------------------------------


def test_alfred_n_a_plus_de_reglage_vision(alfred, monkeypatch, captures):
    """Une ancienne page, ou une ancienne habitude du modèle, envoie encore « vision » : le serveur n'en fait rien."""
    pilote = Pilote([{"action": "check_url", "args": {"contains": "index"}}, fin("PASS", "ok")])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: pilote)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    statut, corps = request(alfred, "POST", "/api/missions", {"case": "CT-01_autre.md", "provider": "gemini", "vision": True, "pause": 0})
    assert statut == 201, corps
    fin_de_mission = read_events(alfred, corps["id"])[-1]
    assert fin_de_mission["type"] == "done" and fin_de_mission["status"] == "PASS"
    assert len(pilote.tours) == 2 and captures == [] and pilote.regards == []  # aucune capture prise, aucune image envoyée
    # La conversation ne propose plus ce réglage au modèle d'Alfred (test_conversation.py : s'il le renvoie, il est écarté)
    assert '"vision"' not in conversation.PROMPT and "Oracle" in conversation.IDENTITE


def test_interface_sans_case_vision(alfred, pw_page):
    """Un seul réglage parle de regarder l'écran : Oracle. La fenêtre des propositions n'a plus de case non plus."""
    pw_page.goto(alfred.url)
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    expect(pw_page.locator("#option-oracle")).to_be_checked()
    for case in ("#option-vision", "#prop-vision", "#prop-option-vision"):
        expect(pw_page.locator(case)).to_have_count(0)
    assert "Vision" not in pw_page.evaluate("document.body.textContent")  # nulle part dans la page, fenêtres comprises
    with pw_page.expect_request("**/api/missions") as envoi:
        pw_page.fill("#option-pause", "0")
        pw_page.click("#bouton-lancer")
    corps = envoi.value.post_data_json
    assert "vision" not in corps and corps["oracle"] is True
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)
    pw_page.click("#bouton-proposer")
    expect(pw_page.locator("#fenetre-propositions")).to_be_visible()


# --- L'analyse d'un site : aucune capture jointe au modèle qui rédige -----------------------------------


def test_analyse_d_un_site_sans_capture(alfred, pw_page, demo_url, monkeypatch):
    """Le modèle qui propose les user stories reçoit le relevé du site, en texte, données personnelles masquées. Rien d'autre.
    Oracle interdit : une seule requête part, celle-là. Oracle autorisé : c'est lui qui regarde (test_oracle_analyse.py)."""
    assert "vision" not in inspect.signature(analyse.explore).parameters
    assert "vision" not in inspect.signature(analyse.analyse_site).parameters
    assert list(inspect.signature(propositions.propose_stories).parameters) == ["analysis", "provider"]
    assert "screenshot" not in {champ.name for champ in dataclasses.fields(analyse.PageSummary)}
    assert not hasattr(analyse.SiteAnalysis, "images") and not hasattr(analyse, "MAX_SHOTS")

    stories = json.loads((RACINE / "cas_de_test/demo/propositions_demo.json").read_text(encoding="utf-8"))["stories"]
    modele = Pilote([{"raw": json.dumps(stories, ensure_ascii=False)}])
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: modele)
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    statut, corps = request(alfred, "POST", "/api/propositions/stories",
                            {"url": f"{demo_url}/index.html", "provider": "gemini", "vision": True, "oracle": False})
    assert statut == 200 and corps["stories"], corps
    (_, releve, images), = modele.regards
    assert images == [] and "Page 1 : Boutique Démo" in releve  # le relevé des pages, en texte


def test_ligne_de_commande_des_propositions_ancienne_option_vision(capsys, monkeypatch, tmp_path):
    recu = {}
    monkeypatch.setattr(propositions, "make_provider", lambda *a, **k: object())
    monkeypatch.setattr(propositions, "analyse_site", lambda url, identifiant, mot_de_passe, **options: recu.update(options) or analyse.SiteAnalysis(url=url))
    monkeypatch.setattr(propositions, "propose_stories", lambda analysis, provider: [])
    monkeypatch.setattr(propositions, "save_stories", lambda *a: [])
    assert propositions.main(["https://exemple.test", "--vision", "--dossier", str(tmp_path)]) == 0
    sortie = capsys.readouterr().out
    assert "Note : l'option --vision n'existe plus. Oracle regarde les pages pendant l'analyse (--sans-oracle pour l'interdire)." in sortie
    assert "vision" not in recu
    assert propositions.main(["https://exemple.test", "--dossier", str(tmp_path)]) == 0 and "Note" not in capsys.readouterr().out
