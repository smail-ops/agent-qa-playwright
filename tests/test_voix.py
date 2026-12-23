"""La voix d'Alfred dans le navigateur : quelle voix il choisit, quand il salue, ce qu'il fait quand le micro n'entend rien."""

import json

import pytest
from playwright.sync_api import expect

from alfred import maitre
from test_alfred import alfred, request  # noqa: F401  (alfred : le serveur des tests, avec ses cas de démo)

HORTENSE, JULIE, PAUL = ("Microsoft Hortense - French (France)", "Microsoft Julie - French (France)",
                         "Microsoft Paul - French (France)")
DENISE, ELOISE, HENRI = ("Microsoft Denise Online (Natural) - French (France)",
                         "Microsoft Eloise Online (Natural) - French (France)",
                         "Microsoft Henri Online (Natural) - French (France)")
SYLVIE = "Microsoft Sylvie Online (Natural) - French (Canada)"
GOOGLE = "Google français"
LOCALES = [(HORTENSE, "fr-FR"), (JULIE, "fr-FR"), (PAUL, "fr-FR")]  # les voix de Windows : toujours là, mais robotiques

# Remplace la synthèse et la reconnaissance vocales du navigateur : les tests voient ce qu'Alfred dit, et avec quelle voix.
FAUX_NAVIGATEUR = """
(() => {
  const voix = %s.map(([name, lang]) => ({ name, lang, voiceURI: name, default: false, localService: !/Online|Google/.test(name) }));
  window.__dit = [];
  const synthese = { speaking: false, pending: false, getVoices: () => voix, cancel() {}, addEventListener() {},
                     speak(phrase) {
                       window.__dit.push({ texte: phrase.text, voix: phrase.voice ? phrase.voice.name : null });
                       const enLigne = phrase.voice && !phrase.voice.localService;
                       const erreur = window.__panneGenerale || (enLigne && window.__panne);  // __panne : les voix en ligne seulement
                       if (erreur) setTimeout(() => phrase.onerror && phrase.onerror({ error: erreur }), 0);
                     } };
  Object.defineProperty(window, "speechSynthesis", { value: synthese, configurable: true });
  window.SpeechSynthesisUtterance = function (texte) { this.text = texte; };
  window.SpeechRecognition = window.webkitSpeechRecognition = function () {
    window.__ecoute = this;
    this.start = () => {};
    this.abort = () => { this.onerror({ error: "aborted" }); this.onend(); };
  };
})();
"""


def ouvrir(page, serveur, voix=()):
    page.add_init_script(FAUX_NAVIGATEUR % json.dumps(list(voix), ensure_ascii=False))
    page.goto(serveur.url)
    expect(page.locator(".carte-cas")).to_have_count(3)
    expect(page.locator("#voix")).to_contain_text("Alfred, votre assistant de test")  # la salutation est affichée


def voix_choisie(page) -> str | None:
    return page.evaluate("import('/js/voix.js').then((m) => m.Parole.voix && m.Parole.voix.name)")


def dire(page, texte):
    page.evaluate("(texte) => import('/js/voix.js').then((m) => m.Parole.dire(texte, { important: true }))", texte)


def dit(page) -> list:
    return page.evaluate("window.__dit")


def hors_ligne(page, coupe=True):
    page.evaluate("(enLigne) => Object.defineProperty(navigator, 'onLine', { get: () => enLigne, configurable: true })", not coupe)


@pytest.mark.parametrize("voix, attendue", [
    # Edge : ses voix « Online (Natural) » sont les seules qui ne font pas robot sous Windows
    (LOCALES + [(DENISE, "fr-FR"), (ELOISE, "fr-FR"), (HENRI, "fr-FR"), (SYLVIE, "fr-CA")], HENRI),
    (LOCALES + [(DENISE, "fr-FR"), (SYLVIE, "fr-CA")], DENISE),
    # Chrome sous Windows : les voix de Google se coupent en route, Alfred garde une voix de l'ordinateur
    (LOCALES + [(GOOGLE, "fr-FR")], PAUL),
    ([(GOOGLE, "fr-FR"), ("Amélie", "fr-CA")], "Amélie"),  # même avec un autre accent, une voix qui va au bout de ses phrases
    # Mac : rien ne change
    ([("Amélie", "fr-CA"), ("Thomas", "fr-FR"), (GOOGLE, "fr-FR")], "Thomas"),
    ([(GOOGLE, "fr-FR"), (HORTENSE, "fr-FR")], HORTENSE),  # même listée en premier, la voix de Google passe après
    ([(GOOGLE, "fr-FR")], GOOGLE),  # la seule voix française : mieux que rien
    ([], None),
])
def test_voix_choisie_par_defaut(alfred, pw_page, voix, attendue):  # noqa: F811
    ouvrir(pw_page, alfred, voix)
    assert voix_choisie(pw_page) == attendue


def test_voix_choisie_dans_les_reglages_gardee(alfred, pw_page):  # noqa: F811
    """Le choix fait dans les réglages passe avant la préférence d'Alfred."""
    voix = LOCALES + [(HENRI, "fr-FR")]
    ouvrir(pw_page, alfred, voix)
    pw_page.evaluate("(nom) => localStorage.setItem('alfred.voix-nom', nom)", JULIE)
    pw_page.reload()
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    assert voix_choisie(pw_page) == JULIE


def test_voix_google_ecartee_meme_choisie_avant(alfred, pw_page):  # noqa: F811
    """Dans Chrome, une voix « Google » s'arrête après la première phrase ou au bout de 15 secondes, sans erreur, et
    Alfred reste muet ensuite. Il ne la propose donc plus dès qu'une autre voix française existe, même choisie avant."""
    ouvrir(pw_page, alfred, LOCALES + [(GOOGLE, "fr-FR")])
    pw_page.evaluate("(nom) => localStorage.setItem('alfred.voix-nom', nom)", GOOGLE)
    pw_page.reload()
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    assert voix_choisie(pw_page) == PAUL
    pw_page.click("#bouton-reglages")
    assert pw_page.locator("#reglage-voix option").all_inner_texts() == [f"{nom} (fr-FR)" for nom in (HORTENSE, JULIE, PAUL)]


def test_salutation_dite_par_la_page_au_premier_geste(alfred, pw_page, monkeypatch):  # noqa: F811
    """Sans voix système (Windows), c'est la page qui salue : au premier clic, car un navigateur ne parle pas avant."""
    monkeypatch.setenv("ALFRED_MAITRE", "Smail")
    alfred.saluer_dans_la_page = True  # posé par le lanceur quand l'ordinateur n'a pas de voix système
    ouvrir(pw_page, alfred, LOCALES + [(HENRI, "fr-FR")])
    assert dit(pw_page) == []  # rien avant le premier geste
    pw_page.mouse.click(5, 5)
    phrases = dit(pw_page)
    assert len(phrases) == 1 and phrases[0]["voix"] == HENRI
    assert phrases[0]["texte"].endswith("Smail. Ici Alfred, votre assistant de test. Quel cas de test dois-je exécuter ?")
    pw_page.mouse.click(5, 5)
    pw_page.keyboard.press("Shift")
    assert len(dit(pw_page)) == 1  # une seule fois
    pw_page.reload()  # la page rechargée ne salue pas une seconde fois
    expect(pw_page.locator(".carte-cas")).to_have_count(3)
    pw_page.mouse.click(5, 5)
    assert dit(pw_page) == []


def test_salutation_attend_un_geste_que_le_navigateur_compte(alfred, pw_page):  # noqa: F811
    """Touche Échap, doigt qui se pose sur un écran tactile : le navigateur refuse encore de parler. Alfred attend le geste suivant."""
    alfred.saluer_dans_la_page = True
    pw_page.add_init_script("window.__geste = { hasBeenActive: false };"
                            "Object.defineProperty(navigator, 'userActivation', { get: () => window.__geste, configurable: true });")
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    pw_page.keyboard.press("Escape")
    assert dit(pw_page) == []
    pw_page.evaluate("window.__geste.hasBeenActive = true")
    pw_page.keyboard.press("Shift")
    assert len(dit(pw_page)) == 1


def test_pas_de_salutation_par_la_page_quand_le_mac_a_parle(alfred, pw_page):  # noqa: F811
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    pw_page.mouse.click(5, 5)
    pw_page.keyboard.press("Shift")
    assert dit(pw_page) == []


def test_statut_demande_la_salutation_une_seule_fois(alfred):  # noqa: F811
    assert request(alfred, "GET", "/api/status")[1]["saluer"] is False
    alfred.saluer_dans_la_page = True
    assert request(alfred, "GET", "/api/status")[1]["saluer"] is True
    assert request(alfred, "GET", "/api/status")[1]["saluer"] is False


@pytest.mark.parametrize("commande_say, reglage, silencieux, attendu", [
    (None, "", False, True),              # Windows ou Linux : pas de voix système, la page salue
    (None, "off", False, False),          # voix coupée dans le fichier .env
    (None, "", True, False),              # python -m alfred --silencieux
    ("/usr/bin/say", "", False, False),   # Mac : la voix du système a déjà salué
])
def test_qui_dit_la_salutation(monkeypatch, commande_say, reglage, silencieux, attendu):
    monkeypatch.setattr(maitre.shutil, "which", lambda commande: commande_say)
    monkeypatch.setenv("ALFRED_VOIX", reglage)
    assert maitre.salutation_par_la_page(silencieux) is attendu


def test_micro_sans_resultat_alfred_le_dit(alfred, pw_page):  # noqa: F811
    """La reconnaissance vocale s'arrête parfois sans rien renvoyer, ni phrase ni erreur : Alfred ne reste pas muet."""
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    pw_page.click("#bouton-micro")
    pw_page.evaluate("window.__ecoute.onend()")
    expect(pw_page.locator("#voix")).to_have_text("Je n'ai rien entendu. Appuyez sur le micro, puis parlez.")
    assert [d["texte"] for d in dit(pw_page)] == ["Je n'ai rien entendu. Appuyez sur le micro, puis parlez."]


def test_micro_arrete_par_un_second_clic_sans_message(alfred, pw_page):  # noqa: F811
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    avant = pw_page.inner_text("#voix")
    pw_page.click("#bouton-micro")
    pw_page.click("#bouton-micro")  # l'utilisateur renonce : ce n'est pas une panne
    pw_page.wait_for_timeout(400)
    assert pw_page.inner_text("#voix") == avant and dit(pw_page) == []


def test_micro_phrase_entendue_puis_fin_sans_message_en_trop(alfred, pw_page):  # noqa: F811
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    pw_page.click("#bouton-micro")
    pw_page.evaluate("const s = window.__ecoute; s.onresult({ results: [[{ transcript: 'qui es-tu' }]] }); s.onend();")
    expect(pw_page.locator("#voix")).to_contain_text("Je suis Alfred, le majordome de l'agent de test")
    assert len(dit(pw_page)) == 1


@pytest.mark.parametrize("erreur, sans_internet, message", [
    ("network", False, "La reconnaissance vocale de ce navigateur ne répond pas. Écrivez votre phrase à la place."),
    ("network", True, "La reconnaissance vocale de ce navigateur a besoin d'Internet."),
    ("audio-capture", False, "Aucun micro trouvé sur cet ordinateur. Écrivez votre phrase à la place."),
    ("service-not-allowed", False, "Ce navigateur n'autorise pas la reconnaissance vocale. Écrivez votre phrase à la place."),
])
def test_micro_en_panne_alfred_dit_pourquoi(alfred, pw_page, erreur, sans_internet, message):  # noqa: F811
    ouvrir(pw_page, alfred, [("Thomas", "fr-FR")])
    hors_ligne(pw_page, sans_internet)
    pw_page.click("#bouton-micro")
    pw_page.evaluate("(erreur) => { const s = window.__ecoute; s.onerror({ error: erreur }); s.onend(); }", erreur)
    expect(pw_page.locator("#voix")).to_have_text(message)
    assert [d["texte"] for d in dit(pw_page)] == [message]  # une seule phrase : pas de « rien entendu » en plus


def test_voix_en_ligne_en_panne_alfred_reprend_avec_une_voix_de_l_ordinateur(alfred, pw_page):  # noqa: F811
    """Une voix « Natural » d'Edge vient d'Internet. Si elle ne répond pas, Alfred ne reste pas muet."""
    ouvrir(pw_page, alfred, LOCALES + [(HENRI, "fr-FR")])
    pw_page.evaluate("window.__panne = 'network'")
    dire(pw_page, "Bonjour.")
    pw_page.wait_for_function("() => window.__dit.length === 2")
    assert dit(pw_page) == [{"texte": "Bonjour.", "voix": HENRI}, {"texte": "Bonjour.", "voix": PAUL}]
    dire(pw_page, "Encore.")  # la panne est retenue : la phrase suivante ne repasse pas par la voix en panne
    pw_page.wait_for_timeout(200)
    assert dit(pw_page)[2:] == [{"texte": "Encore.", "voix": PAUL}]
    pw_page.click("#bouton-reglages")  # les réglages disent pourquoi la voix a changé
    expect(pw_page.locator("#reglage-voix-note")).to_have_text(
        "La voix en ligne ne répond pas : Alfred parle avec une voix de l'ordinateur.")
    pw_page.evaluate("window.__panne = null; window.dispatchEvent(new Event('online'))")  # Internet revient
    expect(pw_page.locator("#reglage-voix-note")).to_be_hidden()
    dire(pw_page, "Me revoilà.")
    assert dit(pw_page)[3:] == [{"texte": "Me revoilà.", "voix": HENRI}]


def test_voix_choisie_a_la_main_reessayee_apres_une_panne(alfred, pw_page):  # noqa: F811
    ouvrir(pw_page, alfred, LOCALES + [(DENISE, "fr-FR"), (HENRI, "fr-FR")])
    pw_page.evaluate("window.__panne = 'network'")
    dire(pw_page, "Bonjour.")
    pw_page.wait_for_function("() => window.__dit.length === 2")
    pw_page.evaluate("window.__panne = null")
    pw_page.click("#bouton-reglages")
    pw_page.select_option("#reglage-voix", DENISE)
    pw_page.click("#reglage-essai")
    assert dit(pw_page)[-1]["voix"] == DENISE


def test_phrase_coupee_la_voix_naturelle_reste(alfred, pw_page):  # noqa: F811
    """Une phrase coupée par la suivante remonte aussi une erreur : ce n'est pas une panne de la voix."""
    ouvrir(pw_page, alfred, LOCALES + [(HENRI, "fr-FR")])
    pw_page.evaluate("window.__panne = 'interrupted'")
    dire(pw_page, "Bonjour.")
    pw_page.wait_for_timeout(200)
    dire(pw_page, "Encore.")
    pw_page.wait_for_timeout(200)
    assert [d["voix"] for d in dit(pw_page)] == [HENRI, HENRI]


def test_voix_de_l_ordinateur_en_panne_pas_de_nouvel_essai(alfred, pw_page):  # noqa: F811
    """Si la voix de l'ordinateur elle-même ne marche pas, Alfred ne répète pas la phrase sans fin."""
    ouvrir(pw_page, alfred, LOCALES)
    pw_page.evaluate("window.__panneGenerale = 'synthesis-failed'")
    dire(pw_page, "Bonjour.")
    pw_page.wait_for_timeout(300)
    assert dit(pw_page) == [{"texte": "Bonjour.", "voix": PAUL}]


def test_sans_internet_voix_de_l_ordinateur(alfred, pw_page):  # noqa: F811
    ouvrir(pw_page, alfred, LOCALES + [(HENRI, "fr-FR")])
    hors_ligne(pw_page)
    dire(pw_page, "Bonjour.")
    hors_ligne(pw_page, False)
    dire(pw_page, "Encore.")
    assert [d["voix"] for d in dit(pw_page)] == [PAUL, HENRI]


CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
CONSEIL_EDGE = "Ces voix sont celles de Windows. Microsoft Edge en a de plus naturelles : ouvrir Alfred dans Edge."


@pytest.mark.parametrize("plateforme, navigateur, voix, conseil", [
    ("Win32", CHROME, LOCALES + [(GOOGLE, "fr-FR")], CONSEIL_EDGE),          # Chrome sous Windows : que des voix robot
    ("Win32", CHROME + " Edg/143.0.0.0", LOCALES + [(HENRI, "fr-FR")], ""),  # Edge : les voix naturelles sont là
    ("Win32", CHROME + " Edg/143.0.0.0", LOCALES, ""),                       # Edge sans ses voix en ligne : rien à conseiller
    ("MacIntel", CHROME.replace("Windows NT 10.0; Win64; x64", "Macintosh; Intel Mac OS X 10_15_7"), [("Thomas", "fr-FR")], ""),
])
def test_reglages_conseillent_edge_pour_une_voix_naturelle(alfred, pw_page, plateforme, navigateur, voix, conseil):  # noqa: F811
    pw_page.add_init_script(f"Object.defineProperty(navigator, 'platform', {{ get: () => '{plateforme}' }});"
                            f"Object.defineProperty(navigator, 'userAgent', {{ get: () => '{navigateur}' }});")
    ouvrir(pw_page, alfred, voix)
    pw_page.click("#bouton-reglages")
    expect(pw_page.locator("#reglage-voix")).to_be_visible()
    note = pw_page.locator("#reglage-voix-note")
    if conseil:
        expect(note).to_have_text(conseil)
        lien = note.locator("a")  # un clic suffit : Windows ouvre Edge sur la page d'Alfred
        expect(lien).to_have_text("ouvrir Alfred dans Edge")
        assert lien.get_attribute("href") == "microsoft-edge:" + alfred.url
    else:
        expect(note).to_be_hidden()


def test_terminal_annonce_que_la_page_saluera(monkeypatch):
    monkeypatch.setattr(maitre.shutil, "which", lambda commande: None)
    monkeypatch.delenv("ALFRED_VOIX", raising=False)
    assert maitre.saluer_a_voix_haute("Bonjour.") == "pas de voix système ici : la page le dira à voix haute à votre premier clic"
