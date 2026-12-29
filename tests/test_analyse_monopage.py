"""L'analyse d'une application monopage : ses écrans changent sans changer de page.

Vu en recette : sur une application dont les écrans sont des adresses en « # » (« #tickets », « #ticket/create »),
l'analyse ne relevait que la connexion et le premier écran. Pour elle, deux adresses qui ne différaient que par ce
qui suit le « # » étaient la même page, et elle lisait l'écran avant que l'application l'ait dessiné.

- une adresse en « # » qui ne désigne aucun élément de la page est un écran à part : l'analyse le visite ;
- une ancre vers un élément de la page (« #bas ») reste la même page ;
- l'analyse attend que l'écran soit dessiné avant de le relever.
"""

import pytest
from test_bornes import servir

from agent.analyse import _key, explore

MONOPAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Guichet</title></head><body>
<nav id="menu" hidden>
  <a href="#accueil">Accueil</a> <a href="#tickets">Tickets</a> <a href="#nouveau">Nouveau ticket</a>
  <a href="#aide">Aide</a> <a href="#bas">Bas de page</a> <a href="#deconnexion">Déconnexion</a>
</nav>
<main id="vue"></main>
<p id="bas">Pied de page</p>
<script>
const VUES = {
  connexion: '<h1>Connexion</h1><form id="f"><label>Identifiant <input id="u"></label>' +
             '<label>Mot de passe <input id="p" type="password"></label><button>Se connecter</button></form>',
  accueil: '<h1>Tableau de bord</h1><p>3 tickets ouverts</p>',
  tickets: '<h1>Tickets</h1><ul><li>Imprimante en panne</li></ul>',
  nouveau: '<h1>Nouveau ticket</h1><label>Titre <input id="titre"></label><button>Créer</button>',
  aide: '<h1>Aide</h1><p>Écrivez au support.</p>',
};
let connecte = false;
const DELAI_DE_CONNEXION = 0;  // le temps que met le serveur à répondre à la connexion
function afficher() {
  const route = location.hash.slice(1) || 'connexion';
  if (route === 'bas') return;  // une ancre : l'écran ne change pas
  if (route === 'deconnexion') connecte = false;
  const nom = connecte ? (VUES[route] ? route : 'accueil') : 'connexion';
  document.getElementById('menu').hidden = !connecte;
  document.getElementById('vue').innerHTML = '';
  // Une application monopage dessine son écran un peu après le changement d'adresse
  setTimeout(() => {
    document.getElementById('vue').innerHTML = VUES[nom];
    const f = document.getElementById('f');
    if (f) f.addEventListener('submit', (e) => { e.preventDefault(); setTimeout(() => { connecte = true; location.hash = '#accueil'; }, DELAI_DE_CONNEXION); });
  }, 300);
}
window.addEventListener('hashchange', afficher);
afficher();
</script></body></html>"""


@pytest.fixture
def monopage(tmp_path, request):
    """Le site, servi sur une adresse locale. Un test peut ralentir sa connexion : @pytest.mark.parametrize(..., indirect)."""
    delai = getattr(request, "param", 0)
    (tmp_path / "site").mkdir()
    page = MONOPAGE.replace("const DELAI_DE_CONNEXION = 0;", f"const DELAI_DE_CONNEXION = {delai};")
    (tmp_path / "site" / "index.html").write_text(page, encoding="utf-8")
    serveur, adresse = servir(tmp_path / "site")
    yield adresse
    serveur.shutdown()
    serveur.server_close()


def test_chaque_ecran_d_une_application_monopage_est_releve(pw_page, monopage):
    analyse = explore(pw_page, f"{monopage}/", "alfred", "mot-de-passe-de-test")
    assert [page.headings for page in analyse.pages] == [
        ["Connexion"], ["Tableau de bord"], ["Tickets"], ["Nouveau ticket"], ["Aide"]]
    assert [page.url for page in analyse.pages][1:] == [
        f"{monopage}/#accueil", f"{monopage}/#tickets", f"{monopage}/#nouveau", f"{monopage}/#aide"]
    assert analyse.logged_in is True
    assert analyse.login.startswith(f"Connexion avec le compte de test réussie : le site a ouvert {monopage}/#accueil.")
    # Le relevé d'un écran décrit bien cet écran, dessiné : son champ et son bouton
    nouveau = analyse.pages[3]
    assert any("Titre" in champ for champ in nouveau.fields) and "« Créer »" in nouveau.buttons
    # Les liens disent où ils mènent, écran compris : le modèle distingue « Tickets » de « Aide »
    assert "« Tickets » (/#tickets)" in analyse.pages[1].links and "« Aide » (/#aide)" in analyse.pages[1].links
    # « Déconnexion » n'a pas été suivie : les derniers écrans sont toujours ceux d'un utilisateur connecté
    assert "mot-de-passe-de-test" not in analyse.to_prompt()


@pytest.mark.parametrize("monopage", [1200], indirect=True)
def test_une_connexion_lente_n_est_pas_prise_pour_un_echec(pw_page, monopage):
    """Le formulaire reste affiché plus d'une seconde, le temps que le serveur réponde : avant, l'analyse concluait
    « la connexion a échoué » et ne relevait que les pages publiques."""
    analyse = explore(pw_page, f"{monopage}/", "alfred", "mot-de-passe-de-test")
    assert analyse.logged_in is True and analyse.pages[1].headings == ["Tableau de bord"]


def test_une_ancre_de_la_page_n_est_pas_un_ecran(pw_page, monopage):
    """« Bas de page » mène à un élément de la page (id « bas ») : la même page, déjà relevée."""
    analyse = explore(pw_page, f"{monopage}/", "alfred", "mot-de-passe-de-test", max_pages=10)
    assert len(analyse.pages) == 5  # connexion, tableau de bord, tickets, nouveau ticket, aide : pas un de plus
    assert not any(page.url.endswith("#bas") or page.url.endswith("#deconnexion") for page in analyse.pages)
    assert "« Bas de page » (/)" in analyse.pages[1].links  # le lien est relevé, sans devenir un écran


CLASSIQUE = {
    "index.html": '<title>Accueil</title><h1>Accueil</h1><a href="#contact">Contact</a> <a href="page2.html#haut">Suite</a>'
                  '<a href="page2.html">Suite, encore</a><p id="contact">Nous écrire</p>',
    "page2.html": '<title>Suite</title><h1 id="haut">Suite</h1><a href="index.html#contact">Retour au contact</a>',
}


def test_un_site_classique_n_est_pas_releve_en_double(pw_page, tmp_path):
    """Une ancre vers une autre page (« page2.html#haut ») désigne cette page : elle n'est relevée qu'une fois."""
    (tmp_path / "site").mkdir()
    for nom, contenu in CLASSIQUE.items():
        (tmp_path / "site" / nom).write_text(f"<!doctype html><meta charset='utf-8'>{contenu}", encoding="utf-8")
    serveur, adresse = servir(tmp_path / "site")
    try:
        analyse = explore(pw_page, f"{adresse}/index.html", max_pages=10)
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert [page.title for page in analyse.pages] == ["Accueil", "Suite"]


@pytest.mark.parametrize("une, autre, meme_page", [
    ("https://exemple.test/app/#tickets", "https://exemple.test/app/#aide", False),
    ("https://exemple.test/app/#/tickets/3", "https://exemple.test/app/#/tickets/4", False),
    ("https://exemple.test/app/", "https://exemple.test/app", True),
    ("https://exemple.test/app/#tickets", "https://exemple.test/app#tickets", True),
    ("https://exemple.test/app/#", "https://exemple.test/app", True),
])
def test_la_cle_d_une_page_garde_son_ecran(une, autre, meme_page):
    assert (_key(une) == _key(autre)) is meme_page
