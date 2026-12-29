"""Ce qui prouve un résultat attendu.

Une vérification vraie ne suffit pas : il faut qu'elle porte sur le résultat. Le programme le vérifie lui-même
quand le testeur a écrit un texte entre guillemets (ce texte doit être celui que la vérification cherche). Sinon,
le modèle dit quel résultat il vérifie (champ « resultat »), et le rapport le montre comme une déclaration.
"""

from dataclasses import dataclass

import pytest

from agent import couverture
from agent.actions import Action
from agent.browser import ActionResult
from agent.runner import Step
from agent.testcase import resultats_attendus


@dataclass
class Element:
    nom: str

    def label(self):
        return self.nom


def attendu(ligne):
    return resultats_attendus(f"## Résultats attendus\n- {ligne}\n")[0]


def etape(action, vrai=True, numero=5, element=None, par_ia=False, **args):
    return Step(numero, Action(action, args), ActionResult(True, "détail de la vérification", Element(element) if element else None,
                                                           check=vrai, by_ai=par_ia))


PAGE = attendu("La page « Products » s'affiche")
ABSENT = attendu("Le texte « Products » ne s'affiche plus")
VIDE = attendu("Le champ Code postal est vide")
CASE = attendu("La case « Je souhaite recevoir la lettre » est cochée")


# --- Le texte du testeur, vérifié par le programme -----------------------------------------------


@pytest.mark.parametrize("verification", [
    etape("check_text", text="Products"),
    etape("check_text", text="products"),  # la vérification ignore la casse, la preuve aussi
    etape("check_text", text="  Products  "),
    etape("check_text", text="Products", titre=True),
    etape("check_count", text="Products", count=1),
    etape("check_order", texts=["Swag Labs", "Products"]),
    etape("check_value", ref=3, value="Products", element="Titre"),
    etape("check_visual", expected="Le titre Products est affiché en haut de la page", par_ia=True),
])
def test_le_texte_entre_guillemets_verifie_prouve_le_resultat(verification):
    """Aucun champ « resultat » n'est nécessaire : c'est le texte du testeur qui a été cherché, et trouvé."""
    assert couverture.preuve(PAGE, verification) == couverture.TEXTE


def test_une_partie_du_texte_ne_prouve_rien():
    """Presque tout le texte n'est pas le texte. Sur une page qui affiche « Votre message a bien été envoyer », chercher
    « Votre message a bien été envoy » passe : cela ne prouve pas « Votre message a bien été envoyé »."""
    envoi = attendu("« Votre message a bien été envoyé » s'affiche")
    assert couverture.preuve(envoi, etape("check_text", text="Votre message a bien été envoy")) is None
    assert couverture.preuve(envoi, etape("check_text", text="Votre message a bien été envoyé")) == couverture.TEXTE
    message = attendu("Le message « Epic sadface: Username and password do not match any user in this service » s'affiche")
    presque_tout = etape("check_text", text="Username and password do not match any user in this service")
    assert couverture.preuve(message, presque_tout) is None  # le modèle a laissé le début : c'est le texte entier qu'il faut chercher
    assert couverture.preuve(message, etape("check_text", text="do not match")) is None
    assert couverture.preuve(message, etape("check_text", text="user")) is None
    plus_large = etape("check_text", text="Erreur : Epic sadface: Username and password do not match any user in this service.")
    assert couverture.preuve(message, plus_large) == couverture.TEXTE
    assert couverture.preuve(attendu("Le total est « 12 »"), etape("check_text", text="1")) is None
    assert couverture.preuve(attendu("Le bouton « Menu » s'affiche"), etape("check_text", text="Men")) is None  # trois lettres


@pytest.mark.parametrize("ligne, cherche, retrouve", [
    # Un texte court n'est pas retrouvé au milieu d'un mot ou d'un nombre
    ("Le compteur affiche « 2 »", "Panier (2)", True),
    ("Le compteur affiche « 2 »", "2 articles", True),
    ("Le compteur affiche « 2 »", "12 articles", False),
    ("Le compteur affiche « 2 »", "Total : 2,50 €", False),
    ("Le total est « 23.90 »", "Sous-total : $ 23.90", True),
    ("Le total est « 23.90 »", "Sous-total : $ 123.90", False),
    ("Le total est « 23.90 »", "Sous-total : $ 23.905", False),
    ("Le bouton « OK » s'affiche", "OK", True),
    ("Le bouton « OK » s'affiche", "Cliquez sur OK.", True),
    ("Le bouton « OK » s'affiche", "BOOK NOW", False),
    ("La réponse « Oui » s'affiche", "Louis", False),
    ("La page « Produit » s'affiche", "Produits", False),  # le cas écrit « Produit » : c'est ce texte qu'il faut chercher
    # Un texte qui commence ou finit par un signe se retrouve où qu'il soit
    ("L'URL contient « /login »", "https://site.test/login?retour=1", True),
    ("L'option « Emballage cadeau (+2 €) » s'affiche", "Option : Emballage cadeau (+2 €), au choix", True),
    ("Le prix « 12 € » s'affiche", "Prix : 12 € TTC", True),
    ("Le prix « 12 € » s'affiche", "Prix : 112 € TTC", False),
    ("L'URL contient « tri= »", "https://site.test/produits?tri=prix", True),  # un signe à la fin : la suite est libre
])
def test_un_texte_se_retrouve_en_entier_pas_au_milieu_d_un_mot(ligne, cherche, retrouve):
    action = "check_url" if "URL" in ligne else "check_text"
    args = {"contains": cherche} if action == "check_url" else {"text": cherche}
    assert (couverture.preuve(attendu(ligne), etape(action, **args)) == couverture.TEXTE) is retrouve


def test_le_debut_commun_a_plusieurs_textes_n_en_prouve_aucun():
    """« Sauce Labs » est le début de tous les produits : le chercher ne dit pas lequel est dans le panier."""
    sac = attendu("Le panier contient « Sauce Labs Backpack »")
    assert couverture.preuve(sac, etape("check_text", text="Sauce Labs")) is None
    assert couverture.preuve(sac, etape("check_text", text="Labs Backpack")) is None  # les deux tiers : pas assez
    assert couverture.preuve(sac, etape("check_text", text="Sauce Labs Backpack")) == couverture.TEXTE
    maillot = attendu("Le panier contient « Sauce Labs Bolt T-Shirt »")
    assert couverture.preuve(maillot, etape("check_text", text="Sauce Labs Bolt")) is None


@pytest.mark.parametrize("hors_sujet", [
    etape("check_url", contains="index"),
    etape("check_text", text="Swag Labs"),
    etape("check_state", ref=2, state="enabled", element="Login"),
    etape("check_value", ref=3, value="^Prod.*$", regex=True, element="Titre"),  # un motif n'est pas le texte du testeur
    etape("check_url", contains="index", resultat=1),  # le modèle dit « résultat 1 » : cela ne suffit pas
    etape("check_text", text="Swag Labs", resultat=1),
])
def test_une_verification_hors_sujet_ne_prouve_rien(hors_sujet):
    """Vraie, mais elle ne cherche pas ce que le testeur a écrit : le résultat reste à prouver, quoi qu'en dise le modèle."""
    assert couverture.preuve(PAGE, hors_sujet) is None


def test_une_verification_fausse_ou_qui_n_en_est_pas_une_ne_prouve_rien():
    assert couverture.preuve(PAGE, etape("check_text", vrai=False, text="Products")) is None
    assert couverture.preuve(PAGE, etape("fill", vrai=None, ref=1, text="Products")) is None
    assert couverture.preuve(PAGE, etape("wait", vrai=None, seconds=5, text="Products")) is None
    assert couverture.preuve(PAGE, Step(3, None, ActionResult(False, "Réponse illisible"))) is None


# --- Présence et absence --------------------------------------------------------------------------


def test_une_absence_ne_prouve_pas_un_affichage():
    """Le cas attend que « Products » s'affiche. Vérifier qu'il n'y est pas, c'est constater le défaut, pas le résultat."""
    assert couverture.preuve(PAGE, etape("check_text", text="Products", absent=True)) is None
    assert couverture.preuve(PAGE, etape("check_text", text="Products", absent=True, resultat=1)) is None
    assert couverture.preuve(PAGE, etape("check_count", text="Products", count=0)) is None
    assert couverture.preuve(attendu("L'URL contient « inventory »"), etape("check_url", contains="inventory", absent=True)) is None


def test_un_affichage_ne_prouve_pas_une_absence():
    assert couverture.preuve(ABSENT, etape("check_text", text="Products", absent=True)) == couverture.TEXTE
    assert couverture.preuve(ABSENT, etape("check_count", text="Products", count=0)) == couverture.TEXTE
    assert couverture.preuve(ABSENT, etape("check_text", text="Products")) is None
    assert couverture.preuve(ABSENT, etape("check_count", text="Products", count=2)) is None
    url = attendu("L'utilisateur reste sur la page de connexion : l'URL ne contient pas « inventory »")
    assert couverture.preuve(url, etape("check_url", contains="inventory", absent=True)) == couverture.TEXTE
    assert couverture.preuve(url, etape("check_url", contains="inventory")) is None


def test_une_ligne_qui_attend_les_deux_accepte_les_deux():
    """« L'URL contient « /login » et ne contient pas « /secure » » : le programme ne sait pas lequel est lequel."""
    mixte = attendu("L'utilisateur reste sur la page de connexion : l'URL contient « /login » et ne contient pas « /secure »")
    assert couverture.preuve(mixte, etape("check_url", contains="/login")) == couverture.TEXTE
    assert couverture.preuve(mixte, etape("check_url", contains="/secure", absent=True)) == couverture.TEXTE


# --- Le texte de la page et son adresse -----------------------------------------------------------


def test_une_adresse_se_prouve_par_l_adresse_et_un_texte_par_un_texte():
    """« L'URL contient « cart » » : le bouton « Add to cart » de la page ne prouve rien sur l'adresse, et inversement."""
    url = attendu("Le panier s'affiche : l'URL contient « cart »")
    assert couverture.preuve(url, etape("check_url", contains="cart")) == couverture.TEXTE
    assert couverture.preuve(url, etape("check_text", text="Add to cart")) is None
    assert couverture.preuve(url, etape("check_count", text="cart", count=6)) is None
    assert couverture.preuve(PAGE, etape("check_url", contains="products")) is None
    adresse = attendu("L'adresse de la page contient « checkout-complete »")
    assert couverture.preuve(adresse, etape("check_url", contains="checkout-complete")) == couverture.TEXTE
    hors_sujet = etape("check_text", text="Add to cart", resultat=1)
    assert couverture.objection(url, hors_sujet) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas parle de l'adresse de la page.")
    assert couverture.conseil(url, hors_sujet) == "Utilise check_url."
    # Une ligne qui parle des deux : le programme ne sait pas quel texte est celui de l'adresse
    deux = attendu("La page « Products » s'affiche et l'URL contient « inventory »")
    assert couverture.preuve(deux, etape("check_text", text="Products")) == couverture.TEXTE
    assert couverture.preuve(deux, etape("check_url", contains="inventory")) == couverture.TEXTE


# --- Ce que le modèle déclare ---------------------------------------------------------------------


def test_sans_texte_entre_guillemets_le_modele_declare_le_resultat():
    """« Le champ Code postal est vide » : rien à recouper. Le modèle dit quel résultat il vérifie, et c'est noté tel quel."""
    assert couverture.preuve(VIDE, etape("check_value", ref=4, value="", element="Code postal", resultat=1)) == couverture.DECLAREE
    assert couverture.preuve(VIDE, etape("check_visual", expected="Le champ est vide", par_ia=True, resultat=1)) == couverture.DECLAREE
    assert couverture.preuve(VIDE, etape("check_value", ref=4, value="", element="Code postal")) is None  # sans le dire : rien
    assert couverture.preuve(VIDE, etape("check_value", ref=4, value="", element="Code postal", resultat=2)) is None


def test_la_phrase_du_testeur_soumise_a_oracle_prouve_sa_ligne():
    """Le modèle donne à Oracle le résultat attendu tel que le cas l'écrit : le programme reconnaît la phrase du testeur,
    sans « resultat ». Cela reste un avis d'IA sur une capture, et le rapport le dit."""
    images = attendu("Chaque produit a sa propre image")
    vu = etape("check_visual", numero=5, expected="Chaque produit a sa propre image", par_ia=True)
    assert couverture.preuve(images, vu) == couverture.TEXTE
    assert couverture.preuve(images, etape("check_visual", expected="  chaque produit a sa propre image. ", par_ia=True)) == couverture.TEXTE
    assert couverture.preuve(images, etape("check_visual", expected="Sur la page : chaque produit a sa propre image", par_ia=True)) \
        == couverture.TEXTE
    assert couverture.preuve(images, etape("check_visual", expected="Les images sont jolies", par_ia=True)) is None
    assert couverture.preuve(images, etape("check_visual", expected="Chaque produit", par_ia=True)) is None  # un bout de la phrase
    avec_point = attendu("Chaque produit a sa propre image.")  # le point final du testeur ne compte pas
    assert couverture.preuve(avec_point, etape("check_visual", expected="Chaque produit a sa propre image", par_ia=True)) == couverture.TEXTE
    # Un texte de la page n'est pas la phrase du testeur : hors d'Oracle, une ligne sans guillemets se déclare
    assert couverture.preuve(images, etape("check_text", text="Chaque produit a sa propre image")) is None
    (ligne,) = couverture.bilan([images], [vu])
    assert (ligne.etat, ligne.par_ia, couverture.sur_avis(ligne)) == (couverture.VERIFIE, True, True)
    assert couverture.libelle(ligne) == "Avis d'Oracle sur la capture, à confirmer (étape 5)"
    # Une ligne trop courte pour être reconnue à coup sûr se déclare
    assert couverture.preuve(attendu("Tout va"), etape("check_visual", expected="Tout va bien sur la page", par_ia=True)) is None


def test_oracle_juge_une_phrase_entiere_presence_ou_absence():
    """Une vérification du programme constate une présence ou une absence. Oracle, lui, juge la phrase : pour une ligne
    qui attend une absence, son avis conforme compte, sans option « absent »."""
    plus_la = attendu("Le logo « Swag Labs » ne s'affiche plus")
    assert couverture.preuve(plus_la, etape("check_visual", expected="Le logo Swag Labs ne s'affiche plus", par_ia=True)) == couverture.TEXTE
    assert couverture.preuve(plus_la, etape("check_text", text="Swag Labs")) is None  # le programme, lui, a constaté sa présence
    adresse = attendu("L'URL contient « inventory »")
    assert couverture.preuve(adresse, etape("check_visual", expected="La barre d'adresse montre inventory", par_ia=True)) == couverture.TEXTE


def test_un_nombre_attendu_doit_etre_dans_la_verification_declaree():
    """« Le panier contient 3 articles » : pas de guillemets, mais un nombre. Une vérification déclarée qui ne cherche
    pas ce nombre ne prouve pas la ligne : le titre de la page ne dit rien du panier."""
    panier = attendu("Le panier contient 3 articles")
    assert couverture.preuve(panier, etape("check_text", text="Boutique Démo", resultat=1)) is None
    assert couverture.preuve(panier, etape("check_text", text="Panier (3)", resultat=1)) == couverture.NOMBRE
    assert couverture.preuve(panier, etape("check_count", text="Retirer", count=3, resultat=1)) == couverture.NOMBRE
    assert couverture.preuve(panier, etape("check_count", text="Retirer", count=13, resultat=1)) is None
    assert couverture.preuve(panier, etape("check_text", text="Panier (13)", resultat=1)) is None  # 13 n'est pas 3
    assert couverture.preuve(panier, etape("check_text", text="Panier (3)")) is None  # un nombre seul ne rattache rien
    assert couverture.objection(panier, etape("check_text", text="Boutique Démo", resultat=1)) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas y attend 3.")
    assert couverture.conseil(panier, etape("check_text", text="Boutique Démo", resultat=1)) == "Vérifie cette valeur."
    total = attendu("Le total est de 32,39 $")
    assert couverture.preuve(total, etape("check_text", text="Total: $32.39", resultat=1)) == couverture.NOMBRE  # virgule ou point
    assert couverture.preuve(total, etape("check_value", ref=2, value="32,39", element="Total", resultat=1)) == couverture.NOMBRE
    assert couverture.preuve(total, etape("check_text", text="Total: $132.39", resultat=1)) is None
    deux = attendu("L'historique contient les deux calculs, avec les résultats 42 et 12")
    assert couverture.preuve(deux, etape("check_text", text="6 × 7 = 42", resultat=1)) == couverture.NOMBRE
    assert "le cas y attend 42 ou 12" in couverture.objection(deux, etape("check_text", text="Historique", resultat=1))
    # Deux preuves pour la même ligne : la plus forte est retenue
    etapes = [etape("check_state", numero=3, ref=2, state="enabled", element="Commander", resultat=1),
              etape("check_text", numero=4, text="Panier (3)", resultat=1)]
    assert [(ligne.etapes, ligne.preuve) for ligne in couverture.bilan([panier], etapes)] == [([3, 4], couverture.NOMBRE)]
    # L'état d'un élément et un format n'ont pas de valeur à recouper : la déclaration tient, sans plus
    assert couverture.preuve(panier, etape("check_state", ref=2, state="enabled", element="Commander", resultat=1)) == couverture.DECLAREE
    assert couverture.preuve(total, etape("check_value", ref=2, value=r"^\d+,\d\d$", regex=True, element="Total", resultat=1)) \
        == couverture.DECLAREE


def test_un_element_qui_porte_le_nom_ecrit_par_le_testeur():
    """« La case « Je souhaite recevoir la lettre » est cochée » : l'état d'un élément se déclare, et le programme
    vérifie que c'est bien l'élément nommé par le testeur."""
    cochee = etape("check_state", ref=2, state="checked", element="Je souhaite recevoir la lettre", resultat=1)
    assert couverture.preuve(CASE, cochee) == couverture.ELEMENT
    assert couverture.preuve(CASE, etape("check_state", ref=2, state="checked", element="Je souhaite recevoir la lettre")) is None
    assert couverture.preuve(CASE, etape("check_state", ref=7, state="checked", element="Conditions générales", resultat=1)) is None
    champ = attendu("Le champ « First Name » contient « Alfred »")
    assert couverture.preuve(champ, etape("check_value", ref=3, value="Alfred", element="First Name")) == couverture.TEXTE
    # Le bon champ, mais une autre valeur que celle du testeur : le nom du champ est retrouvé, « Alfred » ne l'est pas
    autre_valeur = etape("check_value", numero=4, ref=3, value="Bob", element="First Name", resultat=1)
    (ligne,) = couverture.bilan([champ], [autre_valeur])
    assert (ligne.etat, ligne.manque) == (couverture.NON_VERIFIE, ("Alfred",))
    # Un champ dont le nom ressemble de loin n'est pas celui du testeur : « Nom » n'est pas « Prénom »
    nom = attendu("Le champ « Nom » est vide")
    assert couverture.preuve(nom, etape("check_value", ref=3, value="", element="Prénom", resultat=1)) is None
    assert couverture.preuve(nom, etape("check_value", ref=3, value="", element="Nom", resultat=1)) == couverture.ELEMENT
    assert "le cas y attend « Nom »" in couverture.objection(nom, etape("check_value", ref=3, value="", element="Prénom", resultat=1))
    # Quand le seul texte entre guillemets est le nom du champ, sa valeur se déclare : « est vide », un format
    vide = attendu("Le champ « Code postal » est vide")
    assert couverture.preuve(vide, etape("check_value", ref=4, value="", element="Code postal *", resultat=1)) == couverture.ELEMENT
    code = attendu("Le champ « Code promo » suit le format PROMO-XXXX")
    motif = etape("check_value", ref=4, value="^PROMO-[0-9A-F]{4}$", regex=True, element="Code promo", resultat=1)
    assert couverture.preuve(code, motif) == couverture.ELEMENT


def test_un_element_present_ne_prouve_pas_une_absence():
    """« Le créneau « Lundi 10 h » ne s'affiche plus » : vérifier l'état de l'élément qui porte ce nom, c'est constater
    qu'il est toujours là."""
    absent = attendu("Le créneau « Lundi 10 h » ne s'affiche plus dans la liste")
    toujours_la = etape("check_state", ref=1, state="enabled", element="Lundi 10 h", resultat=1)
    assert couverture.preuve(absent, toujours_la) is None
    assert couverture.objection(absent, toujours_la) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas attend l'absence de « Lundi 10 h », "
        "et cet élément est là.")
    assert couverture.conseil(absent, toujours_la) == "Utilise check_text avec \"absent\": true."
    assert couverture.preuve(absent, etape("check_value", ref=1, value="on", regex=True, element="Lundi 10 h", resultat=1)) is None
    assert couverture.preuve(absent, etape("check_text", text="Lundi 10 h", absent=True)) == couverture.TEXTE
    # Une ligne qui attend à la fois une présence et une absence : l'élément nommé peut être celui qui doit rester
    mixte = attendu("La case « Lettre » reste affichée et « Erreur » ne s'affiche pas")
    assert couverture.preuve(mixte, etape("check_state", ref=2, state="enabled", element="Lettre", resultat=1)) == couverture.ELEMENT
    # Une ligne négative qui parle d'un état se prouve par cet état : l'élément est là, c'est son état qui a changé
    libre = attendu("Le bouton « Continuer » n'est plus grisé")
    assert couverture.preuve(libre, etape("check_state", ref=2, state="enabled", element="Continuer", resultat=1)) == couverture.ELEMENT


def test_un_etat_que_le_programme_ne_mesure_pas_se_declare_autrement():
    """La ligne parle d'un état, mais ce n'est pas l'état d'un élément que le modèle vérifie : Oracle regarde l'écran,
    ou un texte le dit. Rien à contredire : la déclaration tient, et le rapport dit que c'est la parole de l'IA."""
    grise = attendu("Le bouton de paiement est grisé")
    assert couverture.preuve(grise, etape("check_visual", expected="Le bouton Payer apparaît en gris clair", par_ia=True, resultat=1)) \
        == couverture.DECLAREE
    assert couverture.preuve(grise, etape("check_text", text="Paiement indisponible", resultat=1)) == couverture.DECLAREE


@pytest.mark.parametrize("ligne, etat, prouve", [
    ("La case « Lettre » est cochée", "checked", True),
    ("La case « Lettre » est cochée", "unchecked", False),
    ("La case « Lettre » est décochée", "unchecked", True),
    ("La case « Lettre » est décochée", "checked", False),
    ("La case « Lettre » n'est pas cochée", "unchecked", True),
    ("La case « Lettre » n'est pas cochée", "checked", False),
    ("Le bouton « Lettre » est grisé", "disabled", True),
    ("Le bouton « Lettre » est grisé", "enabled", False),
    ("Le bouton « Lettre » est désactivé", "enabled", False),
    ("Le bouton « Lettre » est actif", "enabled", True),
    ("Le bouton « Lettre » est actif", "disabled", False),
    ("Le bouton « Lettre » est grisé tant que la case est vide, puis il devient actif", "enabled", True),
    ("Le bouton « Lettre » est grisé tant que la case est vide, puis il devient actif", "disabled", True),
    ("Le bouton « Lettre » s'affiche", "enabled", True),  # la ligne ne dit rien de l'état : la déclaration tient
    # Un état d'une autre nature ne dit rien de celui que la ligne attend : actif n'est pas coché
    ("La case « Lettre » est cochée", "enabled", False),
    ("La case « Lettre » est cochée", "disabled", False),
    ("La case « Lettre » est décochée", "enabled", False),
    ("Le bouton « Lettre » est grisé", "checked", False),
    ("Le bouton « Lettre » est actif", "unchecked", False),
    ("La case « Lettre » est cochée et active", "enabled", True),
    ("La case « Lettre » est cochée et active", "checked", True),
    # Un état nié est l'état contraire
    ("Le bouton « Lettre » n'est pas grisé", "enabled", True),
    ("Le bouton « Lettre » n'est pas grisé", "disabled", False),
    ("Le bouton « Lettre » n'est plus désactivé", "enabled", True),
    ("Le bouton « Lettre » n'est plus désactivé", "disabled", False),
    ("La case « Lettre » n'est pas décochée", "checked", True),
    ("La case « Lettre » n'est pas décochée", "unchecked", False),
    ("La case « Lettre » n'est plus cochée", "unchecked", True),
    ("La case « Lettre » n'est plus cochée", "checked", False),
])
def test_l_etat_verifie_ne_contredit_pas_la_ligne(ligne, etat, prouve):
    """Le cas attend une case cochée : vérifier qu'elle est décochée, même si c'est vrai, ne prouve pas le résultat."""
    verification = etape("check_state", ref=2, state=etat, element="Lettre", resultat=1)
    assert (couverture.preuve(attendu(ligne), verification) is not None) is prouve


# --- Pourquoi une vérification rattachée ne prouve rien : dit au modèle, et dans le rapport -------


def test_l_objection_dit_ce_qui_manque():
    """Un constat, pour le lecteur du rapport comme pour le modèle."""
    assert couverture.objection(PAGE, etape("check_url", contains="index", resultat=1)) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas y attend « Products ».")
    assert couverture.objection(PAGE, etape("check_text", text="Products", absent=True, resultat=1)) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas attend que « Products » soit là, "
        "pas son absence.")
    assert couverture.objection(ABSENT, etape("check_text", text="Products", resultat=1)) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas attend l'absence de « Products ».")
    assert couverture.objection(CASE, etape("check_state", ref=2, state="unchecked", element="Je souhaite recevoir la lettre",
                                            resultat=1)) == (
        "Cette vérification est vraie, mais elle ne prouve pas le résultat 1 : le cas n'attend pas cet état (décoché).")
    deux = attendu("Le panier contient « Sac » et « Lampe »")
    assert "le cas y attend « Sac » ou « Lampe »" in couverture.objection(deux, etape("check_url", contains="cart", resultat=1))


def test_le_conseil_est_pour_le_modele_seul():
    """Quoi faire ensuite : une consigne, que le modèle lit dans son historique et que le rapport ne reprend pas."""
    assert couverture.conseil(PAGE, etape("check_url", contains="index", resultat=1)) == "Vérifie ce texte, tel que le cas l'écrit."
    assert couverture.conseil(ABSENT, etape("check_text", text="Products", resultat=1)) == "Ajoute \"absent\": true."
    # Rien à conseiller de plus : le constat dit déjà quoi changer
    assert couverture.conseil(PAGE, etape("check_text", text="Products", absent=True, resultat=1)) == ""
    assert couverture.conseil(CASE, etape("check_state", ref=2, state="unchecked", element="Je souhaite recevoir la lettre",
                                          resultat=1)) == ""
    # Et rien du tout quand il n'y a pas d'objection
    assert couverture.conseil(PAGE, etape("check_text", text="Products", resultat=1)) == ""
    assert couverture.conseil(PAGE, etape("check_url", contains="index")) == ""


def test_pas_d_objection_quand_il_n_y_a_rien_a_redire():
    assert couverture.objection(PAGE, etape("check_text", text="Products", resultat=1)) is None  # elle prouve
    assert couverture.objection(PAGE, etape("check_url", contains="index")) is None  # le modèle n'a rien prétendu
    assert couverture.objection(PAGE, etape("check_url", contains="index", resultat=2)) is None  # un autre résultat
    assert couverture.objection(PAGE, etape("check_text", vrai=False, text="Products", resultat=1)) is None  # fausse : un échec
    # Fausse, sur un autre texte que celui du cas : ce n'est plus un échec du résultat (voir test_verdict_des_echecs.py)
    assert couverture.objection(PAGE, etape("check_text", vrai=False, text="Autre", resultat=1)) == (
        "Cette vérification a échoué, mais elle ne dit rien du résultat 1 : le cas y attend « Products ».")
    assert couverture.objection(VIDE, etape("check_value", ref=4, value="", element="Code postal", resultat=1)) is None


# --- Le bilan : un état par résultat attendu ------------------------------------------------------

TROIS = resultats_attendus("## Résultats attendus\n- La page « Products » s'affiche\n- L'URL contient « inventory »\n"
                           "- Le champ Code postal est vide\n")


def test_le_bilan_dit_ce_qui_est_prouve_et_par_quoi():
    etapes = [etape("fill", vrai=None, numero=2, ref=1, text="x"),
              etape("check_text", numero=3, text="Products"),
              etape("check_text", numero=4, text="Products", titre=True),
              etape("check_value", numero=6, ref=4, value="", element="Code postal", resultat=3)]
    bilan = couverture.bilan(TROIS, etapes)
    assert [(ligne.attendu.numero, ligne.etat, ligne.etapes, ligne.preuve) for ligne in bilan] == [
        (1, couverture.VERIFIE, [3, 4], couverture.TEXTE),
        (2, couverture.NON_VERIFIE, [], None),
        (3, couverture.VERIFIE, [6], couverture.DECLAREE),
    ]
    assert [ligne.par_ia for ligne in bilan] == [False, False, False]
    # Un résultat que seul Oracle a jugé : c'est un avis d'IA, noté comme tel
    oracle = [etape("check_visual", numero=3, expected="Le titre Products est affiché", par_ia=True)]
    assert [(ligne.etat, ligne.par_ia) for ligne in couverture.bilan(TROIS[:1], oracle)] == [(couverture.VERIFIE, True)]
    mesure = oracle + [etape("check_text", numero=4, text="Products")]
    assert couverture.bilan(TROIS[:1], mesure)[0].par_ia is False  # une mesure du programme s'y ajoute
    assert [a.numero for a in couverture.manquants(TROIS, etapes)] == [2]
    assert couverture.manquants(TROIS, etapes + [etape("check_url", numero=7, contains="inventory")]) == []
    assert [a.numero for a in couverture.manquants(TROIS, [])] == [1, 2, 3]
    assert couverture.bilan([], etapes) == [] and couverture.manquants([], etapes) == []


def test_une_verification_fausse_met_son_resultat_en_echec():
    """Le texte du testeur a été cherché et n'y est pas : ce résultat est en échec, même vérifié plus tard."""
    etapes = [etape("check_text", vrai=False, numero=3, text="Products"),
              etape("check_text", numero=5, text="Products"),
              etape("check_value", vrai=False, numero=6, ref=4, value="", element="Code postal", resultat=3),
              etape("check_text", vrai=False, numero=7, text="Sans rapport")]
    bilan = couverture.bilan(TROIS, etapes)
    assert [(ligne.attendu.numero, ligne.etat, ligne.etapes) for ligne in bilan] == [
        (1, couverture.EN_ECHEC, [3]), (2, couverture.NON_VERIFIE, []), (3, couverture.EN_ECHEC, [6])]
    assert [a.numero for a in couverture.manquants(TROIS, etapes)] == [2]  # un échec n'est pas un oubli
    # « Products est absent » trouvé faux : le texte est donc là. Ce n'est pas un échec du résultat « s'affiche »
    present = [etape("check_text", vrai=False, numero=3, text="Products", absent=True)]
    assert couverture.bilan(TROIS[:1], present)[0].etat == couverture.NON_VERIFIE


def test_la_preuve_la_plus_forte_est_retenue():
    """Le texte du testeur vérifié par le programme pèse plus qu'une déclaration du modèle."""
    champ = resultats_attendus("## Résultats attendus\n- Le champ « First Name » contient « Alfred »\n")
    etapes = [etape("check_state", numero=3, ref=3, state="enabled", element="First Name", resultat=1),
              etape("check_value", numero=4, ref=3, value="Alfred", element="First Name")]
    assert [(ligne.etat, ligne.etapes, ligne.preuve) for ligne in couverture.bilan(champ, etapes)] == [
        (couverture.VERIFIE, [3, 4], couverture.TEXTE)]
    case = [CASE]
    declaree = etape("check_state", numero=3, ref=2, state="checked", element="Je souhaite recevoir la lettre", resultat=1)
    assert couverture.bilan(case, [declaree])[0].preuve == couverture.ELEMENT
    lue = etape("check_text", numero=4, text="Je souhaite recevoir la lettre")
    assert [(ligne.etapes, ligne.preuve) for ligne in couverture.bilan(case, [declaree, lue])] == [([3, 4], couverture.TEXTE)]


# --- Une ligne qui cite plusieurs textes : chacun doit être retrouvé -------------------------------

DEUX_PRODUITS = resultats_attendus("## Résultats attendus\n- Le panier contient « Sauce Labs Backpack » et « Sauce Labs Bolt T-Shirt »\n")


def test_un_texte_retrouve_sur_deux_ne_prouve_pas_la_ligne():
    """La moitié d'un résultat n'est pas le résultat : le second produit peut manquer au panier."""
    un = [etape("check_text", numero=3, text="Sauce Labs Backpack")]
    (ligne,) = couverture.bilan(DEUX_PRODUITS, un)
    assert (ligne.etat, ligne.etapes, ligne.preuve, ligne.manque) == (couverture.NON_VERIFIE, [3], None, ("Sauce Labs Bolt T-Shirt",))
    assert [a.numero for a in couverture.manquants(DEUX_PRODUITS, un)] == [1]
    assert couverture.libelle(ligne) == "En partie (étape 3) : aucune vérification ne retrouve « Sauce Labs Bolt T-Shirt »"
    deux = un + [etape("check_text", numero=4, text="Sauce Labs Bolt T-Shirt")]
    (ligne,) = couverture.bilan(DEUX_PRODUITS, deux)
    assert (ligne.etat, ligne.etapes, ligne.preuve, ligne.manque) == (couverture.VERIFIE, [3, 4], couverture.TEXTE, ())
    # Le dire ne change rien : « resultat » ne remplace pas le second texte
    declare = [etape("check_text", numero=3, text="Sauce Labs Backpack", resultat=1)]
    assert couverture.bilan(DEUX_PRODUITS, declare)[0].etat == couverture.NON_VERIFIE
    assert couverture.bilan(DEUX_PRODUITS, [])[0].manque == ()  # rien de fait : rien n'est « en partie »


def test_une_seule_verification_peut_retrouver_tous_les_textes():
    ordre = resultats_attendus("## Résultats attendus\n- Après le tri, l'ordre est : « Lampe de vélo », « T-shirt », puis « Sac à dos »\n")
    (ligne,) = couverture.bilan(ordre, [etape("check_order", numero=4, texts=["Lampe de vélo", "T-shirt", "Sac à dos"])])
    assert (ligne.etat, ligne.etapes, ligne.manque) == (couverture.VERIFIE, [4], ())
    (ligne,) = couverture.bilan(ordre, [etape("check_order", numero=4, texts=["Lampe de vélo", "T-shirt"])])
    assert (ligne.etat, ligne.manque) == (couverture.NON_VERIFIE, ("Sac à dos",))
    role = resultats_attendus("## Résultats attendus\n- La liste « Rôle » indique « ESS », et « Rôle : ESS » s'affiche\n")
    assert couverture.bilan(role, [etape("check_text", numero=6, text="Rôle : ESS")])[0].etat == couverture.VERIFIE


def test_le_nom_de_l_element_verifie_compte_pour_un_texte_de_la_ligne():
    """« Le champ « First Name » contient « Alfred » » : la vérification cherche « Alfred » dans le champ qui s'appelle
    « First Name ». Les deux textes du testeur sont recoupés par le programme, sans rien demander au modèle."""
    champ = resultats_attendus("## Résultats attendus\n- Le champ « First Name » contient « Alfred »\n")
    (ligne,) = couverture.bilan(champ, [etape("check_value", numero=4, ref=3, value="Alfred", element="First Name")])
    assert (ligne.etat, ligne.preuve, ligne.manque) == (couverture.VERIFIE, couverture.TEXTE, ())
    # « Alfred » retrouvé dans un autre champ : le nom du champ n'est pas recoupé
    (ligne,) = couverture.bilan(champ, [etape("check_value", numero=4, ref=3, value="Alfred", element="Last Name")])
    assert (ligne.etat, ligne.manque) == (couverture.NON_VERIFIE, ("First Name",))
    # Le bon champ, sans sa valeur : l'état d'un champ ne dit pas ce qu'il contient
    (ligne,) = couverture.bilan(champ, [etape("check_state", numero=3, ref=3, state="enabled", element="First Name", resultat=1)])
    assert (ligne.etat, ligne.etapes, ligne.manque) == (couverture.NON_VERIFIE, [3], ("Alfred",))
    option = resultats_attendus("## Résultats attendus\n- L'option « Emballage cadeau (+2 €) » est cochée, et le message "
                                "« Emballage cadeau : 2 € de plus » s'affiche\n")
    etapes = [etape("check_state", numero=8, ref=5, state="checked", element="Emballage cadeau (+2 €)", resultat=1),
              etape("check_text", numero=9, text="Emballage cadeau : 2 € de plus")]
    (ligne,) = couverture.bilan(option, etapes)
    assert (ligne.etat, ligne.etapes, ligne.preuve) == (couverture.VERIFIE, [8, 9], couverture.ELEMENT)
    assert couverture.bilan(option, etapes[1:])[0].manque == ("Emballage cadeau (+2 €)",)
    # La case nommée, mais sans dire que c'est pour ce résultat : son nom n'est pas rattaché à la ligne
    sans_le_dire = [etape("check_state", numero=8, ref=5, state="checked", element="Emballage cadeau (+2 €)"), etapes[1]]
    assert couverture.bilan(option, sans_le_dire)[0].manque == ("Emballage cadeau (+2 €)",)


def test_un_texte_du_decor_doit_aussi_etre_retrouve():
    """« La liste « User Role » indique « ESS » » : « ESS » lu ailleurs dans la page ne dit pas que c'est dans cette liste.
    Une vérification de plus retrouve le nom de la liste."""
    liste = resultats_attendus("## Résultats attendus\n- La liste « User Role » indique « ESS »\n")
    ess = [etape("check_text", numero=5, text="ESS")]
    assert couverture.bilan(liste, ess)[0].manque == ("User Role",)
    assert couverture.bilan(liste, ess + [etape("check_text", numero=6, text="User Role")])[0].etat == couverture.VERIFIE


def test_une_ligne_qui_attend_une_presence_et_une_absence_demande_les_deux():
    mixte = resultats_attendus("## Résultats attendus\n- L'utilisateur reste sur la page de connexion : l'URL contient « /login » "
                               "et ne contient pas « /secure »\n")
    login = [etape("check_url", numero=4, contains="/login")]
    assert couverture.bilan(mixte, login)[0].manque == ("/secure",)
    (ligne,) = couverture.bilan(mixte, login + [etape("check_url", numero=5, contains="/secure", absent=True)])
    assert (ligne.etat, ligne.etapes) == (couverture.VERIFIE, [4, 5])


def test_un_texte_faux_met_toute_la_ligne_en_echec():
    etapes = [etape("check_text", numero=3, text="Sauce Labs Backpack"),
              etape("check_text", vrai=False, numero=4, text="Sauce Labs Bolt T-Shirt")]
    (ligne,) = couverture.bilan(DEUX_PRODUITS, etapes)
    assert (ligne.etat, ligne.etapes, ligne.manque) == (couverture.EN_ECHEC, [4], ())


def test_une_partie_jugee_par_oracle_seul_reste_un_avis():
    logo = resultats_attendus("## Résultats attendus\n- Le logo « Swag Labs » s'affiche à côté du titre « Products »\n")
    etapes = [etape("check_visual", numero=3, expected="Le logo Swag Labs est à côté du titre", par_ia=True),
              etape("check_text", numero=4, text="Products", titre=True)]
    (ligne,) = couverture.bilan(logo, etapes)
    assert (ligne.etat, ligne.par_ia) == (couverture.VERIFIE, True)  # « Swag Labs » ne tient qu'à l'avis d'Oracle
    assert couverture.sur_avis(ligne)
    assert couverture.libelle(ligne) == "Avis d'Oracle sur la capture, à confirmer (étapes 3 et 4)"
    assert couverture.bilan(logo, etapes + [etape("check_text", numero=5, text="Swag Labs")])[0].par_ia is False


def test_le_numero_vise():
    assert couverture.numero_vise(etape("check_text", text="x", resultat=2)) == 2
    assert couverture.numero_vise(etape("check_text", text="x")) is None
    assert couverture.numero_vise(Step(3, None, ActionResult(False, "Réponse illisible"))) is None
    # Un parcours en mémoire retouché à la main peut porter n'importe quoi : seul un entier est un numéro
    assert couverture.numero_vise(etape("check_text", text="x", resultat="2")) is None
    assert couverture.numero_vise(etape("check_text", text="x", resultat=True)) is None
    assert couverture.inconnu(TROIS, etape("check_text", text="x", resultat="2")) is None
    assert couverture.inconnu(TROIS, etape("check_text", text="x", resultat=4)) == (
        "Résultat attendu n° 4 inconnu : ce cas en a 3, numérotés de 1 à 3.")
    assert couverture.inconnu(TROIS, etape("check_text", text="x", resultat=3)) is None
    assert couverture.inconnu(TROIS, etape("check_text", text="x")) is None
    assert couverture.inconnu([], etape("check_text", text="x", resultat=1)) is None  # un cas sans résultats : rien à redire
