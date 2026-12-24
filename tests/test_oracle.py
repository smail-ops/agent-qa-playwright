"""Oracle, l'agent de vision : le pilote dit quoi vérifier à l'œil, Oracle regarde la capture et répond.

Demandé le 24/12/2026 : CT-30 (trois images, dont deux cassées) finissait « Bloqué » tant que la case Vision
n'était pas cochée. L'agent doit régler ce problème lui-même, avec un second agent IA qui ne fait que regarder.
"""

import json

import pytest
from test_agent import make_case

from agent import oracle
from agent.providers import ProviderError, ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case

IMAGES = "Chaque produit a sa propre image"


class Pilote(ScriptedProvider):
    """Un faux modèle qui garde ce que le pilote et Oracle ont reçu. Les réponses d'Oracle sont les « raw » du scénario."""

    name, model = "gemini", "faux modèle"

    def __init__(self, steps):
        super().__init__(steps)
        self.tours, self.regards = [], []

    def next_action(self, system, user, observation):
        self.tours.append((system, user, observation.screenshot))
        return super().next_action(system, user, observation)

    def complete(self, system, user, images=(), max_tokens=None):
        self.regards.append((system, user, list(images)))
        return super().complete(system, user, images, max_tokens)


def avis(conforme, constat):
    return {"raw": json.dumps({"conforme": conforme, "constat": constat}, ensure_ascii=False)}


def regard(attendu=IMAGES):
    return {"action": "check_visual", "args": {"expected": attendu}}


def fin(statut="FAIL", resume="Conclusion."):
    return {"action": "finish", "args": {"status": statut, "summary": resume}}


def boutique(demo_url):
    return parse_test_case(f"# CT-16 Images des produits\nURL : {demo_url}/inventory.html\n\n## Étapes\n1. Regarder les images\n\n"
                           f"## Résultats attendus\n- {IMAGES}\n")


def dimensions(jpeg: bytes) -> tuple[int, int]:
    """Largeur et hauteur d'une image JPEG, lues dans son en-tête."""
    position = 2
    while position < len(jpeg):
        marqueur, taille = jpeg[position + 1], int.from_bytes(jpeg[position + 2:position + 4], "big")
        if marqueur in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(jpeg[position + 7:position + 9], "big"), int.from_bytes(jpeg[position + 5:position + 7], "big")
        position += 2 + taille
    raise ValueError("pas une image JPEG")


# --- La réponse d'Oracle : deux champs, rien de plus -------------------------------------------------


def test_reponse_d_oracle_controlee():
    vu = oracle.lire('Voici : {"conforme": false, "constat": " Deux images\\n sur trois sont cassées. ", "action": "goto", "url": "https://ailleurs.test"}')
    assert vu == oracle.Regard(False, "Deux images sur trois sont cassées.") and vu.verdict == "non conforme"
    assert not hasattr(vu, "action") and not hasattr(vu, "url")  # Oracle n'a pas de mains : rien d'autre n'est gardé
    assert oracle.lire('{"conforme": "true", "constat": "Les trois images sont là."}').conforme is True
    assert oracle.lire('{"conforme": null, "constat": "La zone est hors de la capture."}').verdict == "impossible à trancher"
    long = oracle.lire(json.dumps({"conforme": True, "constat": "mot " * 300})).constat
    assert len(long) <= oracle.MAX_CONSTAT and long.endswith("mot…")


@pytest.mark.parametrize("reponse, raison", [
    ("je ne sais pas", "illisible"),
    ('["conforme"]', "illisible"),
    ('{"constat": "Rien à signaler."}', "« conforme » manque"),
    ('{"conforme": "peut-être", "constat": "Flou."}', "true, false ou null"),
    ('{"conforme": 1, "constat": "Flou."}', "true, false ou null"),
    ('{"conforme": true, "constat": "  "}', "« constat » est vide"),
])
def test_reponse_d_oracle_inutilisable(reponse, raison):
    with pytest.raises(oracle.OracleError, match=raison):
        oracle.lire(reponse)


# --- Un regard pendant un test ------------------------------------------------------------------------


def test_le_pilote_demande_oracle_regarde(pw_page, demo_url, tmp_path):
    """Sans cocher Vision : le pilote ne reçoit aucune capture, Oracle en reçoit une, avec la seule phrase à vérifier."""
    pilote = Pilote([{"action": "check_text", "args": {"text": "Produits"}}, regard(),
                     avis(False, "Aucune image de produit n'est affichée : chaque carte montre un cadre vide."),
                     fin("FAIL", "Les images des produits manquent.")])
    run = Agent(pilote).run(pw_page, boutique(demo_url), tmp_path / "rapport")

    assert run.status == "FAIL" and not run.vision
    assert all(capture is None for _, _, capture in pilote.tours)  # le pilote ne voit pas l'écran
    (consigne, question, images), = pilote.regards
    assert consigne == oracle.CONSIGNE
    assert question == "Résultat attendu à vérifier sur la capture :\nChaque produit a sa propre image\n\nRéponds uniquement en JSON."
    assert oracle.demande("Le logo\n  s'affiche,\tcentré") == (
        "Résultat attendu à vérifier sur la capture :\nLe logo s'affiche, centré\n\nRéponds uniquement en JSON.")
    assert len(images) == 1 and images[0][0] == "image/jpeg" and images[0][1].startswith(b"\xff\xd8")
    # Ni le cas de test, ni l'historique : seulement la phrase
    assert "CT-16" not in question and "Étapes" not in question and "check_text" not in question and demo_url not in question

    visuel = run.steps[2]
    assert visuel.result.ok and visuel.result.check is False and visuel.result.by_ai
    assert visuel.result.detail == ("Avis d'Oracle sur la capture d'écran (non conforme) : Aucune image de produit n'est affichée : "
                                    "chaque carte montre un cadre vide.")
    assert run.model_calls == 4  # trois tours du pilote, un regard d'Oracle
    assert run.regards == [3] and run.oracle == "gemini (faux modèle)"
    # La capture qu'Oracle a vue est gardée avec le rapport : on sait ce qui est parti à l'IA
    assert visuel.vu == "captures/etape-03-oracle.jpg" and (run.out_dir / visuel.vu).read_bytes() == images[0][1]


def test_consignes_du_pilote_avec_oracle(pw_page, demo_url, tmp_path):
    """check_visual fait partie des actions de base : plus de « Bloqué, je ne vois pas l'écran »."""
    pilote = Pilote([fin("BLOQUE", "stop")])
    Agent(pilote).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    consigne = " ".join(pilote.tours[0][0].split())
    assert '- check_visual : {"expected": "..."}' in consigne and "Oracle" in consigne
    assert "Ne conclus jamais BLOQUE parce que tu ne vois pas l'écran" in consigne
    assert '"seen"' not in consigne and '"ok"' not in consigne  # le pilote ne juge plus ce qui se voit
    # Avec la case Vision, le pilote voit l'écran pour se repérer, mais c'est toujours Oracle qui juge
    avec = Pilote([fin("BLOQUE", "stop")])
    Agent(avec, vision=True).run(pw_page, make_case(demo_url), tmp_path / "rapport2")
    assert "c'est Oracle qui juge" in " ".join(avec.tours[0][0].split()) and avec.tours[0][2].startswith(b"\xff\xd8")


def test_test_reussi_sur_le_seul_avis_d_oracle(pw_page, demo_url, tmp_path):
    pilote = Pilote([regard("Le logo s'affiche"), avis(True, "Le logo est en haut à gauche."), fin("PASS", "Page conforme.")])
    run = Agent(pilote).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert run.status == "PASS" and run.summary.startswith("PASS fondé uniquement sur l'avis visuel de l'IA, à confirmer.")
    assert run.steps[1].result.detail == "Avis d'Oracle sur la capture d'écran (conforme) : Le logo est en haut à gauche."


def test_le_temps_d_oracle_est_du_temps_d_ia(pw_page, demo_url, tmp_path):
    """Dans la frise du rapport, le regard d'Oracle compte comme réflexion de l'IA, pas comme temps de navigateur."""
    import time

    class Lent(Pilote):
        def complete(self, system, user, images=(), max_tokens=None):
            time.sleep(0.4)
            return super().complete(system, user, images, max_tokens)

    run = Agent(Lent([regard(), avis(True, "Chaque carte a son image."), fin("PASS", "ok")])).run(pw_page, boutique(demo_url), tmp_path / "r")
    visuel = run.steps[1]
    assert visuel.ia_s >= 0.4 and visuel.action_s < 0.4, (visuel.ia_s, visuel.action_s)


def test_action_check_visual_le_pilote_ne_dit_que_ce_qu_il_faut_voir():
    from agent.actions import parse_action

    action = parse_action('{"action": "check_visual", "args": {"expected": "Le logo s\'affiche", "seen": "Je le vois", "ok": true}}')
    assert action.args == {"expected": "Le logo s'affiche"}  # un ancien réflexe du pilote (seen, ok) est ignoré : Oracle juge
    with pytest.raises(ValueError, match="« expected » obligatoire"):
        parse_action('{"action": "check_visual", "args": {"expected": "  "}}')
    with pytest.raises(ValueError, match="« expected » manquant"):
        parse_action('{"action": "check_visual", "args": {"seen": "Je le vois", "ok": true}}')


# --- Les garde-fous -----------------------------------------------------------------------------------


def test_oracle_interdit_aucune_capture_ne_part(pw_page, demo_url, tmp_path):
    """Une application confidentielle : le réglage interdit tout envoi de capture. Le test le dit, sans rien envoyer."""
    pilote = Pilote([regard(), fin("BLOQUE", "Le résultat ne se vérifie qu'à l'œil et Oracle est interdit.")])
    run = Agent(pilote, oracle=False).run(pw_page, boutique(demo_url), tmp_path / "rapport")
    assert pilote.regards == [] and run.regards == [] and run.oracle == ""
    refus = run.steps[1].result
    assert not refus.ok and refus.check is None and refus.detail == oracle.INTERDIT
    assert run.status == "BLOQUE"
    assert "Oracle est interdit pour ce test" in " ".join(pilote.tours[0][0].split())
    assert not list((run.out_dir / "captures").glob("*oracle*"))


def test_oracle_au_plus_cinq_regards(pw_page, demo_url, tmp_path):
    scenario = []
    for numero in range(oracle.MAX_REGARDS):
        scenario += [regard(f"Résultat {numero}"), avis(True, "C'est conforme.")]
    scenario += [regard("Un regard de trop"), fin("PASS", "ok")]
    pilote = Pilote(scenario)
    run = Agent(pilote).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert len(pilote.regards) == oracle.MAX_REGARDS == 5
    assert not run.steps[-1].result.ok and run.steps[-1].result.detail == oracle.LIMITE


def test_oracle_ne_peut_pas_trancher(pw_page, demo_url, tmp_path):
    """Ni réussite ni échec : le pilote peut faire défiler la page et redemander."""
    pilote = Pilote([regard(), avis(None, "Les images sont plus bas que la capture."), {"action": "scroll", "args": {"to": "bottom"}},
                     regard(), avis(True, "Chaque carte a son image."), fin("PASS", "ok")])
    run = Agent(pilote).run(pw_page, boutique(demo_url), tmp_path / "rapport")
    indecis = run.steps[1].result
    assert not indecis.ok and indecis.check is None
    assert indecis.detail == "Oracle ne peut pas trancher : Les images sont plus bas que la capture."
    assert run.status == "PASS" and run.regards == [2, 4] and len(run.checks) == 1


def test_oracle_illisible_ou_en_panne(pw_page, demo_url, tmp_path):
    class EnPanne(Pilote):
        def complete(self, system, user, images=(), max_tokens=None):
            raise ProviderError("le réseau ne répond pas")

    run = Agent(Pilote([regard(), {"raw": "je ne sais pas"}, fin("BLOQUE", "stop")])).run(pw_page, make_case(demo_url), tmp_path / "a")
    assert not run.steps[1].result.ok and run.steps[1].result.detail.startswith("Réponse d'Oracle inutilisable : réponse illisible")
    assert run.steps[1].result.check is None and run.regards == [2]  # la capture est partie : le rapport le dit
    assert run.model_calls == 3  # deux tours du pilote, et la réponse d'Oracle, même inutilisable : elle a été payée
    panne = Agent(EnPanne([regard(), fin("BLOQUE", "stop")])).run(pw_page, make_case(demo_url), tmp_path / "b")
    assert panne.steps[1].result.detail == "Oracle n'a pas pu répondre : le réseau ne répond pas"
    assert panne.model_calls == 2  # deux tours du pilote : le regard n'a pas abouti


def test_mot_de_passe_jamais_montre_a_oracle(pw_page, demo_url, tmp_path):
    """La phrase à vérifier passe par le coffre, et un mot de passe lu sur la capture ne sort pas dans le rapport."""
    case = parse_test_case(f"# CT-01 Connexion\nURL : {demo_url}/index.html\n\n## Étapes\n"
                           "1. Saisir « secret_sauce » dans le champ Mot de passe\n")
    pilote = Pilote([regard("Le mot de passe secret_sauce est caché par des points"),
                     avis(False, "Le champ affiche secret_sauce en clair."), fin("FAIL", "Mot de passe visible.")])
    run = Agent(pilote).run(pw_page, case, tmp_path / "rapport")
    question = pilote.regards[0][1]
    assert "secret_sauce" not in question and "[mot de passe]" in question
    assert "secret_sauce" not in run.steps[1].result.detail and "[mot de passe]" in run.steps[1].result.detail


def test_oracle_voit_toute_une_page_courte_et_l_ecran_d_une_page_longue(pw_page, demo_url, tmp_path):
    """Trois images ne sont pas forcément en haut : sur une page de taille raisonnable, Oracle reçoit la page entière."""
    pw_page.set_viewport_size({"width": 1000, "height": 420})
    atelier = parse_test_case(f"# CT-91 Atelier\nURL : {demo_url}/atelier.html\n\n## Étapes\n1. Regarder\n")
    pilote = Pilote([regard("Le bouton Charger le stock est visible"), avis(True, "Le bouton est en bas de la page."), fin("PASS", "ok")])
    Agent(pilote).run(pw_page, atelier, tmp_path / "courte")
    largeur, hauteur = dimensions(pilote.regards[0][2][0][1])
    assert largeur == 1000 and 700 < hauteur <= oracle.MAX_HAUTEUR  # plus haut que l'écran : toute la page

    pw_page.set_content("<h1>Longue page</h1>" + "<p>ligne</p>" * 800)
    longue = Pilote([regard("Le titre est visible"), avis(True, "Le titre est en haut."), fin("PASS", "ok")])
    Agent(longue).run(pw_page, make_case(demo_url), tmp_path / "longue")
    pw_page.set_content("<h1>Longue page</h1>" + "<p>ligne</p>" * 800)
    assert oracle.hauteur_de_capture(pw_page) is None  # au-delà de MAX_HAUTEUR : seulement l'écran


def test_avis_d_oracle_jamais_memorise(pw_page, demo_url, tmp_path):
    """Un avis d'Oracle ne se rejoue pas sans IA : ce parcours reste fait avec le modèle."""
    from agent.memoire import Memory

    memory = Memory(tmp_path / "memoire")
    pilote = Pilote([{"action": "check_text", "args": {"text": "Boutique"}}, regard("Le formulaire est centré"),
                     avis(True, "Il est centré."), fin("PASS", "Page conforme.")])
    run = Agent(pilote, memory=memory).run(pw_page, make_case(demo_url), tmp_path / "rapport")
    assert run.status == "PASS" and not run.memory_saved and memory.load(make_case(demo_url)) is None


# --- Le modèle d'Oracle -------------------------------------------------------------------------------


def test_oracle_peut_etre_un_modele_plus_fort_que_le_pilote(monkeypatch):
    from agent.providers import ClaudeProvider, GeminiProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", "clé-de-test")
    monkeypatch.setenv("GEMINI_API_KEY", "clé-de-test")
    monkeypatch.delenv("CLAUDE_ORACLE_MODEL", raising=False)
    haiku = ClaudeProvider("claude-haiku-5-5")
    assert oracle.fournisseur(haiku) is haiku  # sans réglage : le même modèle que le pilote
    monkeypatch.setenv("CLAUDE_ORACLE_MODEL", "claude-sonnet-5-6")
    fort = oracle.fournisseur(haiku)
    assert (fort.name, fort.model) == ("claude", "claude-sonnet-5-6") and oracle.libelle(fort) == "claude (claude-sonnet-5-6)"
    gemini = GeminiProvider("gemini-flash-latest")
    assert oracle.fournisseur(gemini) is gemini  # le réglage de Claude ne touche pas Gemini
    demo = ScriptedProvider([])
    assert oracle.fournisseur(demo) is demo  # la démo sans IA joue des réponses enregistrées


# --- Ce que disent les rapports, et ce que reçoit le diagnostic ---------------------------------------


def mission(demo_url, tmp_path, scenario, **options):
    """Une exécution complète, comme depuis Alfred ou la ligne de commande : rapports et fiche d'anomalie compris."""
    from test_industrialisation import in_thread

    from agent.execution import run_case

    pilote = Pilote(scenario)
    run = in_thread(lambda: run_case(boutique(demo_url), pilote, tmp_path / "rapports" / "20261224-233000_ct_16",
                                     env_path=tmp_path / ".env", **options))
    return run, pilote


DIAGNOSTIC = {"raw": json.dumps({"nature": "bug", "gravite": "majeure", "titre": "Les images des produits manquent",
                                 "explication": "Chaque carte montre un cadre vide.", "suggestion": "Signaler le défaut."},
                                ensure_ascii=False)}


def test_rapports_apres_un_regard_d_oracle(demo_url, tmp_path):
    """Le lecteur sait à quelle étape une capture est partie à l'IA, à quel modèle, et voit ce qu'Oracle a vu."""
    run, pilote = mission(demo_url, tmp_path, [regard(), avis(False, "Chaque carte montre un cadre vide."),
                                               fin("FAIL", "Les images manquent."), DIAGNOSTIC])
    assert run.status == "FAIL" and run.regards == [2]
    phrase = "a regardé l'écran à l'étape 2 : une capture est partie à gemini (faux modèle), données personnelles cachées"
    assert f"| Oracle | {phrase} |" in run.report_path.read_text(encoding="utf-8")
    page = run.html_path.read_text(encoding="utf-8")
    assert f"<tr><th>Oracle</th><td>{phrase.replace(chr(39), '&#x27;')}</td></tr>" in page
    assert "Vérification visuelle par Oracle : «\xa0Chaque produit a sa propre image\xa0»" in page
    assert '<a href="captures/etape-02-oracle.jpg">Capture vue par Oracle</a>' in page
    bilan = json.loads((run.out_dir / "resultat.json").read_text(encoding="utf-8"))
    assert bilan["oracle"] == {"modele": "gemini (faux modèle)", "etapes": [2]}
    assert bilan["etapes"][1]["vu"] == "captures/etape-02-oracle.jpg" and bilan["etapes"][0]["vu"] is None
    fiche = run.anomaly_path.read_text(encoding="utf-8")
    assert "- Avis d'Oracle sur la capture d'écran (non conforme) : Chaque carte montre un cadre vide." in fiche
    from agent.bilan import lire_executions

    (passage,) = lire_executions(run.out_dir.parent)  # le bilan de campagne sait qu'Oracle a regardé
    assert passage.oracle and not passage.vision

    # Le diagnostic reçoit la capture qu'Oracle a vue, données personnelles cachées : jamais la capture brute du rapport
    (_, _, vue), (consigne, _, jointe) = pilote.regards
    assert "Tu es un testeur logiciel expérimenté" in consigne
    assert jointe == vue and jointe[0][0] == "image/jpeg"


def test_rapports_sans_regard(demo_url, tmp_path):
    run, pilote = mission(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Produits"}}, fin("PASS", "ok")])
    assert run.status == "PASS" and run.regards == []
    assert "| Oracle | n'a pas regardé l'écran : aucune capture n'est partie à l'IA |" in run.report_path.read_text(encoding="utf-8")
    bilan = json.loads((run.out_dir / "resultat.json").read_text(encoding="utf-8"))
    assert bilan["oracle"] is None and "Capture vue par Oracle" not in run.html_path.read_text(encoding="utf-8")
    from agent.bilan import lire_executions

    assert not lire_executions(run.out_dir.parent)[0].oracle


def test_plusieurs_regards_dans_le_rapport(demo_url, tmp_path):
    run, _ = mission(demo_url, tmp_path, [regard("Le logo s'affiche"), avis(True, "Le logo est là."),
                                          {"action": "check_text", "args": {"text": "Produits"}},
                                          regard(), avis(True, "Chaque carte a son image."), fin("PASS", "ok")])
    assert "| Oracle | a regardé l'écran aux étapes 2 et 4 : 2 captures sont parties à gemini (faux modèle), données personnelles cachées |" \
        in run.report_path.read_text(encoding="utf-8")


def test_diagnostic_avec_la_vision_seulement_la_capture_masquee(demo_url, tmp_path, monkeypatch):
    """Case Vision cochée, vérification en échec : le diagnostic reçoit ce que le pilote a vu (données personnelles cachées).

    Avant le 24/12/2026, il recevait la capture brute de l'étape, celle du rapport, où rien n'est masqué.
    """
    from agent import browser

    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    run, pilote = mission(demo_url, tmp_path, [{"action": "check_text", "args": {"text": "Produits"}},
                                               {"action": "check_text", "args": {"text": "Texte introuvable"}},
                                               fin("FAIL", "Le texte manque."), DIAGNOSTIC], vision=True)
    assert run.status == "FAIL" and run.regards == []  # aucune vérification visuelle : Oracle n'a pas regardé
    (_, _, jointe), = pilote.regards
    assert [mime for mime, _ in jointe] == ["image/jpeg"]
    assert jointe[0][1] == pilote.tours[1][2]  # exactement la capture masquée que le pilote a reçue à ce tour
    assert run.steps[2].vu == "captures/etape-03-ia.jpg" and (run.out_dir / run.steps[2].vu).read_bytes() == jointe[0][1]
    # Gardée seulement pour l'étape qui échoue : la vérification réussie d'avant n'en a pas
    assert run.steps[1].result.check is True and run.steps[1].vu is None
    assert [fichier.name for fichier in (run.out_dir / "captures").glob("*-ia.jpg")] == ["etape-03-ia.jpg"]
    # Sans la vision et sans regard d'Oracle : aucune image ne part avec le diagnostic
    sans, autre = mission(demo_url, tmp_path / "sans", [{"action": "check_text", "args": {"text": "Texte introuvable"}},
                                                        fin("FAIL", "Le texte manque."), DIAGNOSTIC])
    assert autre.regards[0][2] == [] and sans.steps[1].vu is None and sans.status == "FAIL"


# --- La ligne de commande -----------------------------------------------------------------------------


def commande(demo_url, tmp_path, scenario, *options):
    from test_industrialisation import in_thread

    from agent.__main__ import main

    cas = tmp_path / "CT-16_images.md"
    cas.write_text(boutique(demo_url).text, encoding="utf-8")
    fichier = tmp_path / "scenario.json"
    fichier.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    return in_thread(lambda: main([str(cas), "--provider", "scripted", "--scenario", str(fichier), "--out", str(tmp_path / "rapports"),
                                   "--sans-memoire", *options]))


def test_ligne_de_commande_oracle(demo_url, tmp_path, capsys):
    """La console dit quand une capture est partie à l'IA. Dans la démo sans IA, la réponse d'Oracle est enregistrée."""
    code = commande(demo_url, tmp_path, [regard(), avis(False, "Chaque carte montre un cadre vide."), fin("FAIL", "Les images manquent.")])
    sortie = capsys.readouterr().out
    assert code == 1 and "Statut      : ❌ FAIL" in sortie
    assert "Oracle      : a regardé l'écran à l'étape 2 : une capture est partie à scripted (scénario simulé), données personnelles cachées" in sortie


def test_ligne_de_commande_sans_oracle(demo_url, tmp_path, capsys):
    """--sans-oracle : pour une application confidentielle, aucune capture ne part. La console le dit dès le départ."""
    code = commande(demo_url, tmp_path, [regard(), fin("BLOQUE", "Ce résultat ne se vérifie qu'à l'œil.")], "--sans-oracle")
    sortie = capsys.readouterr().out
    assert code == 2 and "Statut      : ⚠️ BLOQUÉ" in sortie
    assert "Oracle      : interdit pour ce test, aucune capture d'écran ne part à l'IA" in sortie
    assert not list((tmp_path / "rapports").rglob("*oracle*"))


# --- Dans Alfred --------------------------------------------------------------------------------------

from playwright.sync_api import expect  # noqa: E402
from test_alfred import FauxGemini, alfred, read_events, request  # noqa: E402, F401  (alfred : le serveur des tests)

from alfred import server as alfred_server  # noqa: E402

REGARD_D_ALFRED = [regard("Le logo de la boutique s'affiche"), avis(False, "Le logo est remplacé par une icône d'image cassée."),
                   fin("FAIL", "Le logo ne s'affiche pas."), DIAGNOSTIC]


def test_alfred_dit_quand_oracle_regarde(alfred, monkeypatch):
    """Le journal et la voix annoncent le regard ; la capture vue par Oracle se consulte depuis Alfred."""
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(REGARD_D_ALFRED))
    events = read_events(alfred, request(alfred, "POST", "/api/missions", {"case": "CT-01_autre.md", "provider": "gemini"})[1]["id"])
    annonce = next(e for e in events if e["type"] == "oracle")
    assert annonce["say"] == "Je demande à Oracle de regarder l'écran."
    assert (annonce["number"], annonce["model"]) == (2, "gemini (faux modèle)")
    etape = [e for e in events if e["type"] == "step"][1]
    assert etape["label"] == "Vérification visuelle par Oracle : «\xa0Le logo de la boutique s'affiche\xa0»"
    assert etape["check"] is False and etape["vu"].endswith("/captures/etape-02-oracle.jpg")
    status, image = request(alfred, "GET", etape["vu"])
    assert status == 200 and image.startswith(b"\xff\xd8")
    fin_ = events[-1]
    assert fin_["status"] == "FAIL" and fin_["say"].startswith(
        "Le test a échoué : à l'écran, le logo est remplacé par une icône d'image cassée.")


def test_alfred_oracle_interdit_par_le_reglage(alfred, monkeypatch):
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini([regard(), fin("BLOQUE", "Résultat à vérifier à l'œil.")]))
    corps = {"case": "CT-01_autre.md", "provider": "gemini", "oracle": False}
    events = read_events(alfred, request(alfred, "POST", "/api/missions", corps)[1]["id"])
    assert not [e for e in events if e["type"] == "oracle"]
    refus = [e for e in events if e["type"] == "step"][1]
    assert refus["detail"] == oracle.INTERDIT and refus["vu"] is None
    assert events[-1]["status"] == "BLOQUE"


def test_interface_reglage_oracle(alfred, pw_page):
    """La case « Oracle » est cochée au départ. La décocher interdit tout envoi de capture, et le choix est gardé."""
    pw_page.goto(alfred.url)
    case = pw_page.locator("#option-oracle")
    expect(case).to_be_checked()
    expect(pw_page.locator("label:has(#option-oracle)")).to_contain_text("Oracle : il regarde l'écran quand un résultat se vérifie à l'œil")
    pw_page.fill("#option-pause", "0")
    with pw_page.expect_request(lambda r: r.url.endswith("/api/missions") and r.method == "POST") as envoi:
        pw_page.click("#bouton-lancer")
    assert envoi.value.post_data_json["oracle"] is True
    expect(pw_page.locator(".verdict-mot")).to_have_text("Réussi", timeout=30_000)

    case.uncheck()
    pw_page.reload()
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    expect(pw_page.locator("#option-oracle")).not_to_be_checked()  # une appli confidentielle reste protégée après un rechargement
    pw_page.fill("#option-pause", "0")
    with pw_page.expect_request(lambda r: r.url.endswith("/api/missions") and r.method == "POST") as envoi:
        pw_page.click("#bouton-lancer")
    assert envoi.value.post_data_json["oracle"] is False


def test_interface_journal_du_regard_d_oracle(alfred, pw_page, monkeypatch):
    monkeypatch.setattr(alfred_server, "make_provider", lambda name: FauxGemini(REGARD_D_ALFRED))
    monkeypatch.setenv("GEMINI_API_KEY", "cle-de-test")
    pw_page.goto(alfred.url)
    pw_page.click("text=Autre cas")
    pw_page.check('input[name="moteur"][value="gemini"]')
    pw_page.fill("#option-pause", "0")
    pw_page.click("#bouton-lancer")
    expect(pw_page.locator(".verdict-mot")).to_have_text("Échec", timeout=30_000)
    expect(pw_page.locator(".note-journal", has_text="Oracle regarde l'écran")).to_have_text(
        "Étape 2 : Oracle regarde l'écran (gemini, faux modèle). Une capture part à l'IA, données personnelles cachées.")
    lien = pw_page.locator("#etapes a", has_text="Capture vue par Oracle")
    assert lien.get_attribute("href").endswith("/captures/etape-02-oracle.jpg") and lien.get_attribute("target") == "_blank"


# --- Le modèle d'Oracle, choisi dans Alfred -----------------------------------------------------------


def test_modele_d_oracle_enregistre_dans_le_env(alfred, monkeypatch):
    """Haiku pilote, Sonnet regarde : le choix va dans le .env, à côté du modèle du pilote, sans toucher aux clés."""
    from agent.providers import ClaudeProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("CLAUDE_ORACLE_MODEL", raising=False)
    alfred.env_path.write_text("ANTHROPIC_API_KEY=cle-de-test\nCLAUDE_MODEL=claude-haiku-5-5\n", encoding="utf-8")
    assert request(alfred, "GET", "/api/status")[1]["providers"]["claude"]["oracle"] == ""  # le même que le pilote

    status, data = request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "claude-sonnet-5-6", "role": "oracle"})
    assert status == 200 and data["modele"] == "claude-sonnet-5-6"
    assert data["providers"]["claude"]["oracle"] == "claude-sonnet-5-6" and data["providers"]["claude"]["model"] == "claude-haiku-5-5"
    assert alfred.env_path.read_text(encoding="utf-8").splitlines() == [
        "ANTHROPIC_API_KEY=cle-de-test", "CLAUDE_MODEL=claude-haiku-5-5", "CLAUDE_ORACLE_MODEL=claude-sonnet-5-6"]
    assert oracle.fournisseur(ClaudeProvider("claude-haiku-5-5")).model == "claude-sonnet-5-6"  # dès la mission suivante

    # « Le même que le pilote » : la ligne disparaît
    status, data = request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "", "role": "oracle"})
    assert status == 200 and data["modele"] == "" and data["providers"]["claude"]["oracle"] == ""
    assert "ORACLE" not in alfred.env_path.read_text(encoding="utf-8")
    pilote = ClaudeProvider("claude-haiku-5-5")
    assert oracle.fournisseur(pilote) is pilote

    # Le modèle du pilote se règle comme avant, et un nom ou un rôle farfelu est refusé
    assert request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "claude-opus-5-6"})[1]["modele"] == "claude-opus-5-6"
    assert request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "", "role": "pilote"})[0] == 400
    assert request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "rm -rf", "role": "oracle"})[0] == 400
    status, data = request(alfred, "POST", "/api/modele", {"moteur": "claude", "modele": "claude-sonnet-5-6", "role": "chef"})
    assert status == 400 and "Rôle inconnu" in data["error"]
    monkeypatch.delenv("CLAUDE_ORACLE_MODEL", raising=False)


def test_interface_modele_d_oracle(alfred, pw_page, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-de-test")
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("CLAUDE_ORACLE_MODEL", raising=False)
    pw_page.goto(alfred.url)
    expect(pw_page.locator("#ligne-oracle")).to_be_hidden()  # la démo sans IA joue des réponses enregistrées
    pw_page.check('input[name="moteur"][value="claude"]')
    liste = pw_page.locator("#option-oracle-modele")
    expect(liste).to_be_visible()
    expect(liste).to_have_value("")
    expect(liste.locator("option").first).to_have_text("Le même que le pilote")
    liste.select_option("claude-sonnet-5-6")
    expect(pw_page.locator("#voix")).to_have_text("Oracle regardera l'écran avec Sonnet 5.6 (plus fin), dès la prochaine mission.")
    assert "CLAUDE_ORACLE_MODEL=claude-sonnet-5-6" in alfred.env_path.read_text(encoding="utf-8")
    pw_page.reload()
    pw_page.check('input[name="moteur"][value="claude"]')
    expect(pw_page.locator("#option-oracle-modele")).to_have_value("claude-sonnet-5-6")
    pw_page.locator("#option-oracle-modele").select_option("")
    expect(pw_page.locator("#voix")).to_have_text("Oracle regardera l'écran avec le modèle du pilote, dès la prochaine mission.")
    assert "ORACLE" not in alfred.env_path.read_text(encoding="utf-8")
    monkeypatch.delenv("CLAUDE_ORACLE_MODEL", raising=False)
