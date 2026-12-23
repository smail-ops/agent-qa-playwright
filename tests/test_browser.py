"""Observation de la page et exécution des actions sur le site de démo."""

from agent import browser
from agent.actions import Action
from agent.browser import execute, observe


def test_observation_page_de_connexion(pw_page, demo_url):
    pw_page.goto(f"{demo_url}/index.html")
    obs = observe(pw_page)
    selectors = [e.selector for e in obs.elements]
    assert selectors == ["#user-name", "#password", '[data-test="login-button"]']
    assert obs.elements[2].text == "Connexion"
    assert "[1] input" in obs.to_prompt()
    assert "Boutique Démo" in obs.title


def test_elements_identiques_numerotes(pw_page, demo_url):
    """Trois boutons « Ajouter au panier » : le script devra préciser lequel avec nth."""
    pw_page.goto(f"{demo_url}/inventory.html")
    buttons = [e for e in observe(pw_page).elements if e.tag == "button"]
    assert [b.selector for b in buttons] == ['button:has-text("Ajouter au panier")'] * 3
    assert [b.nth for b in buttons] == [0, 1, 2]
    assert buttons[1].xpath == '(//button[contains(normalize-space(.), "Ajouter au panier")])[2]'


def test_chaque_xpath_designe_le_bon_element(pw_page, demo_url):
    """Le XPath calculé pour Selenium doit désigner exactement l'élément observé."""
    for page_name in ("index.html", "inventory.html"):
        pw_page.goto(f"{demo_url}/{page_name}")
        for element in observe(pw_page).elements:
            located = pw_page.locator(f"xpath={element.xpath}")
            assert located.count() == 1, element.xpath
            assert located.get_attribute("data-agent-ref") == str(element.ref)


def test_xpath_avec_guillemets(pw_page):
    """Un texte contenant les deux types de guillemets passe par concat()."""
    pw_page.set_content("""<button>Dire "oui" et l'écrire</button>""")
    element = observe(pw_page).elements[0]
    assert element.xpath.startswith("//button[contains(normalize-space(.), concat(")
    assert pw_page.locator(f"xpath={element.xpath}").count() == 1


def test_saisie_clic_et_verifications(pw_page, demo_url):
    pw_page.goto(f"{demo_url}/index.html")
    obs = observe(pw_page)
    assert execute(pw_page, Action("fill", {"ref": 1, "text": "standard_user"}), obs).ok
    assert execute(pw_page, Action("fill", {"ref": 2, "text": "secret_sauce"}), obs).ok
    click = execute(pw_page, Action("click", {"ref": 3}), obs)
    assert click.ok and click.element.selector == '[data-test="login-button"]'

    assert execute(pw_page, Action("check_url", {"contains": "inventory"}), None).check is True
    assert execute(pw_page, Action("check_text", {"text": "produits"}), None).check is True  # casse ignorée
    assert execute(pw_page, Action("check_text", {"text": "Paiement validé"}), None).check is False


def test_texte_cache_non_pris_en_compte(pw_page, demo_url):
    """Le message d'erreur existe dans le HTML mais il est caché : la vérification doit échouer."""
    pw_page.goto(f"{demo_url}/index.html")
    result = execute(pw_page, Action("check_text", {"text": "mot de passe incorrect"}), None)
    assert result.check is False


def test_reference_inconnue(pw_page, demo_url):
    pw_page.goto(f"{demo_url}/index.html")
    result = execute(pw_page, Action("click", {"ref": 42}), observe(pw_page))
    assert not result.ok and "[42]" in result.detail


def test_verifications_negatives(pw_page, demo_url):
    """Avec « absent », la vérification réussit si le texte ou l'URL n'apparaissent pas."""
    pw_page.goto(f"{demo_url}/index.html")
    hidden_error = execute(pw_page, Action("check_text", {"text": "mot de passe incorrect", "absent": True}), None)
    assert hidden_error.check is True  # message caché : il compte comme absent
    assert execute(pw_page, Action("check_url", {"contains": "inventory", "absent": True}), None).check is True

    visible = execute(pw_page, Action("check_text", {"text": "Boutique", "absent": True}), None)
    assert visible.check is False and "devrait être absent" in visible.detail


# --- Vérifications plus riches : ordre, nombre, valeur, état ----------------------------

def element_ref(observation, selector):
    return next(e.ref for e in observation.elements if e.selector == selector)


def test_verification_de_l_ordre(pw_page, demo_url, monkeypatch):
    """Après le tri « Prix croissant », la lampe passe avant le t-shirt, puis le sac."""
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)  # un échec attendu ne fait pas attendre 3 s
    pw_page.goto(f"{demo_url}/inventory.html")
    tri = Action("check_order", {"texts": ["Lampe de vélo", "T-shirt", "Sac à dos"]})
    avant = execute(pw_page, tri, None)
    assert avant.check is False and avant.detail == "Ordre non respecté : « Sac à dos » n'apparaît pas après « T-shirt »"

    obs = observe(pw_page)
    assert execute(pw_page, Action("select", {"ref": element_ref(obs, '[data-test="sort"]'), "value": "Prix croissant"}), obs).ok
    apres = execute(pw_page, tri, None)
    assert apres.check is True and apres.detail == "Ordre respecté : « Lampe de vélo », puis « T-shirt », puis « Sac à dos »"
    absent = execute(pw_page, Action("check_order", {"texts": ["Lampe de vélo", "Casque"]}), None)
    assert absent.check is False and "« Casque » absent de la page" in absent.detail


def test_verification_du_nombre(pw_page, demo_url, monkeypatch):
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    pw_page.goto(f"{demo_url}/inventory.html")
    assert execute(pw_page, Action("check_count", {"text": "ajouter au panier", "count": 3}), None).check is True
    obs = observe(pw_page)
    execute(pw_page, Action("click", {"ref": element_ref(obs, 'button:has-text("Ajouter au panier")')}), obs)
    assert execute(pw_page, Action("check_count", {"text": "Retirer", "count": 1}), None).check is True
    faux = execute(pw_page, Action("check_count", {"text": "Ajouter au panier", "count": 3}), None)
    assert faux.check is False and faux.detail == "« Ajouter au panier » apparaît 2 fois au lieu de 3"
    assert execute(pw_page, Action("check_count", {"text": "Paiement", "count": 0}), None).check is True


def test_verification_de_la_valeur(pw_page, demo_url, monkeypatch):
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    pw_page.goto(f"{demo_url}/index.html")
    obs = observe(pw_page)
    execute(pw_page, Action("fill", {"ref": 1, "text": "standard_user"}), obs)
    execute(pw_page, Action("fill", {"ref": 2, "text": "secret_sauce"}), obs)
    ok = execute(pw_page, Action("check_value", {"ref": 1, "value": "standard_user"}), obs)
    assert ok.check is True and ok.detail == "« Identifiant » contient « standard_user »"
    ko = execute(pw_page, Action("check_value", {"ref": 1, "value": "autre"}), obs)
    assert ko.check is False and ko.detail == "« Identifiant » contient « standard_user » au lieu de « autre »"
    secret = execute(pw_page, Action("check_value", {"ref": 2, "value": "mauvais"}), obs)
    assert secret.check is False and "secret_sauce" not in secret.detail and "mauvais" not in secret.detail

    pw_page.goto(f"{demo_url}/commande.html")
    obs = observe(pw_page)
    liste = element_ref(obs, '[data-test="livraison"]')
    execute(pw_page, Action("select", {"ref": liste, "value": "relais"}), obs)
    par_libelle = execute(pw_page, Action("check_value", {"ref": liste, "value": "Point relais"}), obs)
    assert par_libelle.check is True and par_libelle.value == "relais"  # valeur réelle de l'option, pour les tests générés
    assert execute(pw_page, Action("check_value", {"ref": liste, "value": "relais"}), obs).check is True
    assert execute(pw_page, Action("check_value", {"ref": element_ref(obs, "#prenom"), "value": ""}), obs).detail == "« Prénom » est vide"


def test_verification_de_l_etat(pw_page, demo_url, monkeypatch):
    """Le bouton « Continuer » reste grisé tant que les conditions ne sont pas acceptées."""
    monkeypatch.setattr(browser, "CHECK_TIMEOUT_MS", 300)
    pw_page.goto(f"{demo_url}/commande.html")
    obs = observe(pw_page)
    bouton, cgu = element_ref(obs, '[data-test="continuer"]'), element_ref(obs, '[data-test="cgu"]')

    def etat(ref, state):
        return execute(pw_page, Action("check_state", {"ref": ref, "state": state}), obs)

    assert etat(bouton, "disabled").check is True
    actif = etat(bouton, "enabled")
    assert actif.check is False and actif.detail == "« Continuer » n'est pas actif"
    assert etat(cgu, "unchecked").check is True
    execute(pw_page, Action("click", {"ref": cgu}), obs)
    assert etat(cgu, "checked").check is True
    assert etat(bouton, "enabled").detail == "« Continuer » est actif"


def test_verification_attend_le_changement(pw_page):
    """Comme expect de Playwright, la vérification laisse à la page le temps de changer."""
    pw_page.set_content("""
        <button id="envoyer" disabled>Envoyer</button>
        <ul id="liste"><li>B</li><li>A</li></ul>
        <script>
          setTimeout(() => { document.getElementById('envoyer').disabled = false; }, 300);
          setTimeout(() => { document.getElementById('liste').innerHTML = '<li>A</li><li>B</li>'; }, 900);
        </script>""")
    obs = observe(pw_page)
    assert execute(pw_page, Action("check_state", {"ref": 1, "state": "enabled"}), obs).check is True
    assert execute(pw_page, Action("check_order", {"texts": ["A", "B"]}), None).check is True


def test_nom_lu_dans_le_label(pw_page, demo_url):
    """Le texte du <label> associé aide le modèle à reconnaître le champ, sans le contenu de la liste."""
    pw_page.goto(f"{demo_url}/inventory.html")
    tri = next(e for e in observe(pw_page).elements if e.tag == "select")
    assert tri.attrs["label"] == "Trier" and tri.label() == "Trier" and 'label="Trier"' in tri.describe()
    pw_page.goto(f"{demo_url}/commande.html")
    cgu = next(e for e in observe(pw_page).elements if e.type == "checkbox")
    assert cgu.label() == "J'accepte les conditions générales de vente"


def test_case_transparente_observee(pw_page):
    """Une case à cocher transparente posée sur un habillage reste visible pour l'agent."""
    pw_page.set_content("""
        <label style="position: relative; display: inline-block; width: 120px; height: 24px">
          <input type="checkbox" id="newsletter" style="opacity: 0; position: absolute; inset: 0">
          <span>Newsletter</span>
        </label>
        <a href="#" style="opacity: 0">Lien caché</a>""")
    selectors = [e.selector for e in observe(pw_page).elements]
    assert selectors == ["#newsletter"]


def test_longue_page_texte_a_l_ecran(pw_page):
    """Au-delà de l'extrait, le texte à l'écran suit le défilement : de longs filtres ne cachent plus les prix."""
    marques = "".join(f"<label style='display:block'><input type=checkbox> Marque de test {i:03}</label>" for i in range(90))
    prix = "".join(f"<div style='height:200px'>Outil {i} {i},50 €</div>" for i in range(1, 7))
    pw_page.set_content(f"<div style='display:flex'><div>{marques}</div><div>{prix}</div></div>"
                        "<div style='height:3000px'></div><p>Mentions en bas de page</p>")
    prompt = observe(pw_page).to_prompt()
    assert all(f"{i},50 €" in prompt for i in range(1, 7))
    assert "Mentions en bas de page" not in prompt
    pw_page.mouse.wheel(0, 20000)
    pw_page.wait_for_function("window.scrollY > 2000")
    assert "Mentions en bas de page" in observe(pw_page).to_prompt()


def test_page_courte_texte_inchange(pw_page):
    """Une page courte n'envoie que son texte, une seule fois."""
    pw_page.set_content("<h1>Accueil</h1><p>Bienvenue</p>")
    prompt = observe(pw_page).to_prompt()
    assert prompt.count("Bienvenue") == 1 and "à l'écran" not in prompt


# Le style des « custom controls » de Bootstrap 4 : le vrai bouton radio, invisible, est glissé sous son libellé,
# qui dessine le bouton (::before) et reçoit le clic à sa place (::after). C'est le panier de sweetshop.netlify.app.
OPTIONS_DESSINEES = """
    <style>
      .option { position: relative; display: block; min-height: 1.5rem; padding-left: 1.5rem; }
      .option input { position: absolute; left: 0; z-index: -1; width: 1rem; height: 1.25rem; opacity: 0; }
      .option label { position: relative; }
      .option label::before, .option label::after { position: absolute; top: .25rem; left: -1.5rem; width: 1rem; height: 1rem; content: ""; }
      .option label::before { pointer-events: none; border: 1px solid #888; border-radius: 50%; }
    </style>
    <div class="option"><input type="radio" name="livraison" id="retrait" value="0" checked><label for="retrait">Retrait en boutique</label></div>
    <div class="option"><input type="radio" name="livraison" id="standard" value="1.99"><label for="standard">Livraison standard (1,99 €)</label></div>
    <p id="total">Total : 3,50 €</p>
    <script>
      document.querySelectorAll('input[name=livraison]').forEach((option) => option.addEventListener('click', () => {
        document.getElementById('total').textContent = 'Total : ' + (3.5 + Number(option.value)).toFixed(2).replace('.', ',') + ' €';
      }));
    </script>"""


def test_option_dessinee_par_son_libelle(pw_page):
    """Playwright refuse de cliquer sur un bouton radio caché sous son libellé : « label intercepts pointer events ».
    Alfred clique alors sur le libellé, là où clique un utilisateur. Sans cela, il se bloquait après trois essais."""
    pw_page.set_content(OPTIONS_DESSINEES)
    obs = observe(pw_page)
    option = next(e for e in obs.elements if e.attrs["label"] == "Livraison standard (1,99 €)")
    result = execute(pw_page, Action("click", {"ref": option.ref}), obs)
    assert result.ok, result.detail
    assert pw_page.is_checked("#standard") and pw_page.inner_text("#total") == "Total : 5,49 €"
    # Le rapport, la mémoire et le récit parlent toujours de l'option ; les tests générés cliquent sur le libellé
    assert result.element is option and result.detail == f"Clic sur {option.describe()}, par son libellé"
    libelle = result.via
    assert (libelle.tag, libelle.text, libelle.selector, libelle.nth) == ("label", "Livraison standard (1,99 €)", 'label[for="standard"]', None)
    assert libelle.xpath == '//label[@for="standard"]' and pw_page.locator(f"xpath={libelle.xpath}").count() == 1
    assert libelle.playwright == "get_by_text('Livraison standard (1,99 €)', exact=True)"


def test_case_dessinee_dans_son_libelle(pw_page):
    """La case est dans son libellé, réduite à un point : le dessin d'à côté reçoit le clic."""
    pw_page.set_content("""
        <style>
          .cachee { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
          .dessin { display: inline-block; width: 16px; height: 16px; border: 1px solid #888; vertical-align: middle; }
        </style>
        <label><input type="checkbox" class="cachee"><span class="dessin"></span> Recevoir la lettre</label>
        <label><input type="checkbox" class="cachee"><span class="dessin"></span> Recevoir la lettre et les offres</label>""")
    obs = observe(pw_page)
    result = execute(pw_page, Action("click", {"ref": 2}), obs)
    assert result.ok, result.detail
    assert [case.is_checked() for case in pw_page.locator("input").all()] == [False, True]
    libelle = result.via  # deux libellés contiennent « Recevoir la lettre et les offres » ? Non, un seul : pas de rang
    assert (libelle.selector, libelle.nth) == ('label:has-text("Recevoir la lettre et les offres")', None)
    assert libelle.xpath == '//label[contains(normalize-space(.), "Recevoir la lettre et les offres")]'
    premier = execute(pw_page, Action("click", {"ref": 1}), obs).via  # « Recevoir la lettre » est dans les deux libellés
    assert (premier.selector, premier.nth) == ('label:has-text("Recevoir la lettre")', 0)
    assert premier.xpath == '(//label[contains(normalize-space(.), "Recevoir la lettre")])[1]'
    assert pw_page.locator(f"xpath={premier.xpath}").inner_text().strip() == "Recevoir la lettre"


def test_bouton_radio_ordinaire_clique_directement(pw_page):
    pw_page.set_content('<label><input type="radio" name="mode" value="a"> Avion</label>'
                        '<input type="radio" name="mode" id="train"><label for="train">Train</label>')
    obs = observe(pw_page)
    for ref in (1, 2):
        result = execute(pw_page, Action("click", {"ref": ref}), obs)
        assert result.ok and result.via is None and result.detail == f"Clic sur {obs.find(ref).describe()}"
    assert pw_page.is_checked("#train")


def test_libelle_avec_un_lien_pas_de_detour(pw_page):
    """Un clic au milieu de ce libellé ouvrirait les conditions générales : Alfred ne s'y risque pas, et dit ce qui gêne."""
    pw_page.set_content("""
        <style>.option { position: relative; padding-left: 1.5rem; } .option input { position: absolute; left: 0; z-index: -1; opacity: 0; }
          .option label { position: relative; } .option label::after { position: absolute; left: -1.5rem; width: 1rem; height: 1rem; content: ""; }</style>
        <div class="option"><input type="checkbox" id="cgv"><label for="cgv">J'accepte les <a href="#cgv">conditions générales</a></label></div>""")
    obs = observe(pw_page)
    case = next(e for e in obs.elements if e.type == "checkbox")
    result = execute(pw_page, Action("click", {"ref": case.ref}), obs, timeout_ms=1000)
    assert not result.ok and result.via is None and not pw_page.is_checked("#cgv")
    assert result.detail == ("Erreur Playwright : Locator.click: Timeout 1000ms exceeded. Cause : "
                             """`<label for="cgv">…</label>` intercepts pointer events (un autre élément reçoit le clic à sa place).""")


def test_detour_reserve_aux_cases_que_leur_libelle_recouvre(pw_page):
    """Un champ sous un libellé flottant, une case sous une bulle d'aide : pas de détour, l'erreur dit ce qui gêne."""
    pw_page.set_content("""
        <div style="position: relative; height: 40px"><input id="nom" style="width: 200px; height: 30px">
          <label for="nom" style="position: absolute; left: 0; top: 0; width: 200px; height: 30px">Nom</label></div>
        <div style="position: relative"><input type="radio" id="express"><label for="express">Express</label>
          <div id="bulle" style="position: absolute; left: 0; top: 0; width: 24px; height: 24px"></div></div>""")
    obs = observe(pw_page)
    ref = {e.attrs.get("id"): e.ref for e in obs.elements}
    champ = execute(pw_page, Action("click", {"ref": ref["nom"]}), obs, timeout_ms=1000)
    assert not champ.ok and champ.via is None and '`<label for="nom">Nom</label>` intercepts pointer events' in champ.detail
    case = execute(pw_page, Action("click", {"ref": ref["express"]}), obs, timeout_ms=1000)
    assert not case.ok and case.via is None and '`<div id="bulle"></div>` intercepts pointer events' in case.detail
    assert not pw_page.is_checked("#express")


def test_erreur_playwright_avec_sa_cause(pw_page):
    """« Timeout 5000ms exceeded » ne dit pas quoi faire. Le journal de Playwright, si : ce qu'il attendait encore."""
    pw_page.set_content("""
        <button id="payer">Payer</button> <button id="suite" disabled>Suite</button> <input id="code" value="A1" readonly>
        <div id="voile" style="position: fixed; top: 0; left: 0; width: 80px; height: 40px">Chargement d'une `page`</div>""")
    obs = observe(pw_page)
    ref = {e.attrs.get("id"): e.ref for e in obs.elements}

    def erreur(action):
        result = execute(pw_page, action, obs, timeout_ms=1000)
        assert not result.ok
        return result.detail

    assert erreur(Action("click", {"ref": ref["payer"]})) == (
        "Erreur Playwright : Locator.click: Timeout 1000ms exceeded. Cause : "
        """`<div id="voile">Chargement d'une 'page'</div>` intercepts pointer events (un autre élément reçoit le clic à sa place).""")
    assert erreur(Action("click", {"ref": ref["suite"]})) == (
        "Erreur Playwright : Locator.click: Timeout 1000ms exceeded. Cause : element is not enabled (l'élément est désactivé).")
    assert erreur(Action("fill", {"ref": ref["code"], "text": "B2"})) == (
        "Erreur Playwright : Locator.fill: Timeout 1000ms exceeded. Cause : element is not editable (l'élément ne se modifie pas).")
