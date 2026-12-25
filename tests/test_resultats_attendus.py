"""Les résultats attendus d'un cas de test, lus et numérotés par le programme.

Avant, le programme ne lisait du cas que son titre et son adresse : le reste partait au modèle, qui choisissait
quoi vérifier. Un « Réussi » demandait une vérification vraie, n'importe laquelle. Le programme lit maintenant
chaque ligne de « Résultats attendus », et ce que le testeur y a écrit entre guillemets.
"""

from agent.testcase import Attendu, parse_test_case, resultats_attendus

CAS = """# CT-11 Commande complète
URL : https://www.saucedemo.com/
Priorité : haute

## Préconditions
- L'utilisateur « standard_user » existe

## Étapes
1. Saisir « standard_user » dans le champ Username
2. Cliquer sur le bouton « Login »

## Résultats attendus
- La page « Products » s'affiche
- L'URL ne contient pas « login »
* Le panier contient "Sauce Labs Backpack" et “Sauce Labs Bike Light”
1. Le total est de 32,39 $
2) Le champ Code postal est vide

## Notes
- « Hors section » ne compte pas
"""


def test_les_lignes_sont_lues_et_numerotees():
    attendus = resultats_attendus(CAS)
    assert [(a.numero, a.texte) for a in attendus] == [
        (1, "La page « Products » s'affiche"),
        (2, "L'URL ne contient pas « login »"),
        (3, "Le panier contient \"Sauce Labs Backpack\" et “Sauce Labs Bike Light”"),
        (4, "Le total est de 32,39 $"),
        (5, "Le champ Code postal est vide"),
    ]
    assert parse_test_case(CAS).attendus == attendus


def test_les_textes_entre_guillemets_sont_ceux_du_testeur():
    """Guillemets français, droits ou anglais : ce qui est dedans est ce que la page doit montrer (ou ne pas montrer)."""
    attendus = resultats_attendus(CAS)
    assert [a.litteraux for a in attendus] == [("Products",), ("login",), ("Sauce Labs Backpack", "Sauce Labs Bike Light"), (), ()]
    imbriques = resultats_attendus("## Résultats attendus\n- « Résultats pour « clavier » : 3 produits » s'affiche\n")
    assert imbriques[0].litteraux == ("Résultats pour « clavier » : 3 produits",)
    vides = resultats_attendus("## Résultats attendus\n- Le champ affiche « » puis «   »\n")
    assert vides[0].litteraux == ()
    deux_fois = resultats_attendus("## Résultats attendus\n- Le bouton « OK » s'affiche, puis « OK » est grisé\n")
    assert deux_fois[0].litteraux == ("OK",)  # le même texte cité deux fois ne se cherche qu'une fois


def test_les_nombres_d_une_ligne_sont_retenus():
    """« Le total est de $36.00 » : sans guillemets, c'est le nombre que la page doit montrer. Ceux qui sont entre
    guillemets font déjà partie du texte du testeur."""
    lignes = {
        "Le total est de $36.00": ("36.00",),
        "Le total est de 32,39 $": ("32,39",),
        "Le panier contient 3 articles": ("3",),
        "L'historique contient les deux calculs, avec les résultats 42 et 12": ("42", "12"),
        "Le solde du compte (Balance) est toujours de 300": ("300",),
        "Le récapitulatif affiche « Total: $32.39 » sur 2 lignes": ("2",),
        "Le champ Code postal est vide": (),
        "La page « Products » s'affiche": (),
    }
    for ligne, nombres in lignes.items():
        assert resultats_attendus(f"## Résultats attendus\n- {ligne}\n")[0].nombres == nombres, ligne


def test_une_ligne_qui_attend_une_absence_est_reconnue():
    """« ne s'affiche pas », « ne contient plus », « aucun » : le résultat attendu est une absence.
    Les mots entre guillemets ne comptent pas : « Aucune commande » peut être le message attendu."""
    lignes = {
        "Le texte « Products » ne s'affiche plus": True,
        "L'URL ne contient pas « inventory »": True,
        "Le produit « Sauce Labs Onesie », non ajouté, ne s'affiche pas": True,
        "La page des comptes ne s'affiche pas : le texte « Accounts Overview » est absent": True,
        "Aucun message d'erreur : le texte « is required » ne s'affiche pas": True,
        "Le message « Erreur » n'apparaît jamais": True,
        "Le message « Erreur » a disparu": True,
        "Le produit « Lampe » est retiré du panier": True,
        "« Aucune commande pour l'instant » s'affiche": False,
        "Le message « Le mot de passe ne correspond pas » s'affiche": False,
        "Le tableau n'affiche que des utilisateurs dont le rôle est « ESS »": False,
        "La page « Products » s'affiche": False,
        "Le panier contient « Sauce Labs Backpack »": False,
    }
    for ligne, negatif in lignes.items():
        assert resultats_attendus(f"## Résultats attendus\n- {ligne}\n")[0].negatif is negatif, ligne


def test_les_titres_de_section_acceptes():
    for titre in ("## Résultats attendus", "## Résultat attendu", "##Résultats attendus :", "### Resultats attendus",
                  "## RÉSULTATS ATTENDUS", "## Résultats"):
        assert [a.texte for a in resultats_attendus(f"# CT\n{titre}\n- Le message « OK » s'affiche\n")] == \
            ["Le message « OK » s'affiche"], titre
    assert resultats_attendus("# CT\nURL : https://exemple.fr\n\n## Étapes\n1. Ouvrir la page\n") == []
    # Une autre section qui commence par le même mot n'est pas celle des résultats attendus
    assert resultats_attendus("# CT\n## Résultats obtenus hier\n- Le message « OK » s'affiche\n") == []
    assert resultats_attendus("") == []


def test_une_ligne_sans_puce_et_une_ligne_qui_continue():
    """Un résultat écrit sans puce compte ; une ligne en retrait continue le résultat du dessus."""
    texte = ("## Résultats attendus\nLa page « Products » s'affiche\n\n- Le message « Bravo » s'affiche,\n"
             "  avec le bouton « Suite »\n- [ ] Le panier est vide\n")
    assert [(a.numero, a.texte, a.litteraux) for a in resultats_attendus(texte)] == [
        (1, "La page « Products » s'affiche", ("Products",)),
        (2, "Le message « Bravo » s'affiche, avec le bouton « Suite »", ("Bravo", "Suite")),
        (3, "Le panier est vide", ()),
    ]


def test_les_alors_d_un_scenario_gherkin_sont_les_resultats():
    """Dans un scénario Gherkin, les lignes « Alors », et les « Et » ou « Mais » qui les suivent, sont les résultats."""
    scenario = """# US-01 Connexion : Connexion réussie
URL : https://www.saucedemo.com/

## User story
En tant que client

## Scénario Gherkin
Étant donné que je suis sur la page de connexion
Et que le champ "Username" est vide
Quand je saisis "standard_user" dans le champ "Username"
Et que je clique sur "Login"
Alors la page "Products" s'affiche
Et l'URL contient "inventory"
Mais le message "Epic sadface" ne s'affiche pas
Quand je clique sur "Logout"
Et que je confirme la déconnexion
Alors le bouton "Login" s'affiche
"""
    attendus = resultats_attendus(scenario)
    assert [(a.numero, a.texte, a.litteraux, a.negatif) for a in attendus] == [
        (1, "la page \"Products\" s'affiche", ("Products",), False),
        (2, "l'URL contient \"inventory\"", ("inventory",), False),
        (3, "le message \"Epic sadface\" ne s'affiche pas", ("Epic sadface",), True),
        (4, "le bouton \"Login\" s'affiche", ("Login",), False),
    ]
    anglais = "## Scénario Gherkin\nGiven I am logged in\nWhen I open the cart\nThen the text \"Your Cart\" is displayed\nAnd the URL contains \"cart\"\n"
    assert [a.litteraux for a in resultats_attendus(anglais)] == [("Your Cart",), ("cart",)]


def test_un_attendu_se_dit_en_une_ligne_courte():
    long = Attendu(3, "Le récapitulatif indique " + "« un texte très long » " * 12, ("un texte très long",))
    assert long.court().startswith("3 (Le récapitulatif indique « un texte très long »") and long.court().endswith("…)")
    assert len(long.court()) <= 100
    assert Attendu(1, "La page « Products » s'affiche", ("Products",)).court() == "1 (La page « Products » s'affiche)"
