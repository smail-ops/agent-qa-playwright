"""Solutions en cas de pépin : ce que le programme propose quand un test n'a pas pu conclure, ou a échoué.

Un test bloqué donnait son résumé (« Nombre maximal d'actions atteint (20). ») et laissait le testeur trouver quoi
changer. Ici, le programme reconnaît les pépins qu'il connaît, sans aucun appel à l'IA, et dit pour chacun ce qui
s'est passé (le constat) et ce qu'il propose. Pour les autres, il reprend le conseil du diagnostic de l'IA, déjà
rédigé pour la fiche d'anomalie.

Les règles du jeu :

- le programme propose, le testeur applique : rien ne se relance tout seul ;
- une solution « applicable » ne change qu'un réglage de la relance (actions, pause, fenêtre, mémoire, Oracle,
  moteur). Elle ne touche ni au cas de test, ni au fichier .env ;
- élargir le terrain du cas (un site de plus) reste un geste du testeur : la ligne est donnée à copier, sans bouton ;
- une solution déjà appliquée dans une suite de relances n'est pas proposée une seconde fois (deja).
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from . import blancs, bornes, couverture, oracle, site
from .anomalie import expected_results
from .coffre import variable as variable_du_secret
from .testcase import resultats_attendus

if TYPE_CHECKING:
    from .runner import RunResult

MOTEURS = {"gemini": "Gemini", "claude": "Claude"}
CLES = {"gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}
NAVIGATEURS = {"chromium": "Chromium", "firefox": "Firefox", "webkit": "WebKit"}
MAX_ACTIONS = 80  # une relance « avec plus d'actions » ne dépasse pas ce nombre : au-delà, c'est le cas qu'il faut revoir
PAUSE_S = 2.0  # la pause proposée quand des actions échouent de suite
MAX_CONSTAT = 220  # caractères : un constat tient en deux lignes, même s'il cite une longue erreur
MAX_SITES = 3  # sites refusés cités au plus

REVOIR = ("Regarder les dernières étapes du rapport : si l'agent répète la même action, préciser cette étape dans le cas ; "
          "sinon, découper le cas en deux.")
AUTRE_MODELE = "Choisir un autre modèle dans les réglages, puis relancer."
A_L_ECRAN = "Relancer en montrant la fenêtre du navigateur, pour voir où l'agent bute."
CONNEXION = "Vérifier la connexion (Wi-Fi, partage de connexion, VPN) avant de relancer."
DANS_LE_NAVIGATEUR = "Vérifier que l'adresse s'ouvre dans votre navigateur"
AJOUTER_SITE = ("Si le test passe bien par ce site (connexion d'entreprise, paiement), ajouter cette ligne au cas, puis "
                "relancer. Sinon, ne rien ajouter : c'est la page qui l'y envoyait.")

_LIMITE = re.compile(r"Nombre maximal d'actions atteint \((\d+)\)\.")
_ERREURS = re.compile(r"(\d+) erreurs de suite : l'agent s'arrête\.")
_SANS_VERIFICATION = "sans aucune vérification : test non concluant."
_NON_VERIFIES = re.compile(r"Résultats? attendus? non vérifiés? : ")  # le début de runner.non_verifies
_ECHEC_CONTREDIT = "Test non concluant : l'IA conclut à un échec"  # le début de runner.echec_contredit
MODELE_PLUS_FORT = "Choisir un modèle plus fort dans les réglages, puis relancer."
_INSTALLER = re.compile(r"playwright install (chromium|firefox|webkit)\b")


@dataclass(frozen=True)
class Solution:
    """Un pépin et ce qu'on propose d'en faire.

    relance : None, c'est au testeur d'agir (rien à appliquer) ; un dictionnaire, les réglages à changer pour relancer
    le même cas ({} : le relancer tel quel). a_copier : une ligne à ajouter au cas, une commande à lancer.
    source : « programme » (pépin reconnu sans appel à l'IA) ou « ia » (le conseil de son diagnostic).
    """

    code: str
    constat: str
    proposition: str
    relance: dict | None = None
    a_copier: str = ""
    source: str = "programme"

    @property
    def applicable(self) -> bool:
        return self.relance is not None

    def to_dict(self) -> dict:
        """Pour la page et resultat.json. Les réglages de la relance n'y sont pas : le serveur les garde."""
        return {"code": self.code, "constat": phrase(self.constat), "proposition": phrase(self.proposition),
                "applicable": self.applicable, "a_copier": self.a_copier, "source": self.source}


def proposer(run: RunResult, *, deja: Iterable[str] = (), moteurs: Iterable[str] = ()) -> list[Solution]:
    """Les solutions pour ce test, dans l'ordre où les proposer. Un test réussi, ou arrêté par le testeur : aucune.

    deja : les solutions déjà appliquées dans cette suite de relances. moteurs : ceux qui ont une clé d'API.
    """
    if run.status == "PASS" or run.interruption == "arret":
        return []
    deja, moteurs = set(deja), list(moteurs)
    reglages = dict(getattr(run, "reglages", None) or {})
    trouvees = _reconnues(run, reglages, moteurs, deja)
    conseil = _conseil(run)
    if run.status == "BLOQUE" and not trouvees and not conseil and not _reconnues(run, reglages, moteurs, set()):
        trouvees = _regarder(reglages, deja)  # rien de reconnu, et pas d'avis de l'IA : au moins, regarder
    coffre = getattr(run, "coffre", None)
    if coffre is None:
        return trouvees + conseil
    # Une erreur peut citer ce que l'agent tapait : les mots de passe du cas restent cachés, comme dans le rapport
    return [replace(solution, constat=coffre.hide(solution.constat), proposition=coffre.hide(solution.proposition))
            for solution in trouvees + conseil]


def phrase(texte: str) -> str:
    """Le texte sur une ligne, terminé par un point s'il n'a pas de ponctuation finale (un titre de diagnostic)."""
    texte = " ".join(str(texte or "").split())
    return texte if not texte or texte[-1] in ".!?…:" else texte + "."


def _reconnues(run: RunResult, reglages: dict, moteurs: list[str], deja: set[str]) -> list[Solution]:
    trouvees: list[Solution] = []
    if run.status == "BLOQUE":  # un échec, lui, vient d'une vérification : le relancer autrement redonnerait le même
        trouvees += _blancs(run) + _repere(run) + _session(run) + _secret(run) + _site_injoignable(run, deja)
        trouvees += _actions(run, deja) + _modele(run, moteurs, deja)
        trouvees += _erreurs(run, reglages, moteurs, deja) + _sans_verification(run, deja)
        trouvees += _non_verifies(run, moteurs, deja) + _echec_contredit(run, moteurs, deja)
    return trouvees + _oracle(run, deja) + _terrain(run)


def _noms(run: RunResult) -> tuple[str, str, str]:
    """Le moteur en sujet, après « de » et après « avec » : « Gemini », « de Gemini », « avec Gemini »."""
    nom = MOTEURS.get(run.provider)
    return (nom, f"de {nom}", f"avec {nom}") if nom else ("Le modèle", "du modèle", "avec le modèle")


def _autre(run: RunResult, moteurs: list[str], deja: set[str], constat: str, raison: str = "") -> list[Solution]:
    """Relancer avec l'autre moteur, s'il a une clé et n'a pas déjà été essayé. raison : la suite de la phrase."""
    autre = next((nom for nom in moteurs if nom in MOTEURS and nom != run.provider), None)
    if autre is None or "autre_moteur" in deja:
        return []
    return [Solution("autre_moteur", constat, f"Relancer avec {MOTEURS[autre]}{raison}.", {"provider": autre})]


def _court(texte: str) -> str:
    texte = " ".join(texte.split())
    return texte if len(texte) <= MAX_CONSTAT else texte[:MAX_CONSTAT - 1].rstrip() + "…"


def _session(run: RunResult) -> list[Solution]:
    if run.interruption != "session":
        return []
    nom = run.case.session
    return [Solution("session", f"La session « {nom} » n'est pas enregistrée.",
                     f"Lancer d'abord le cas qui contient la ligne « Enregistrer la session : {nom} », puis relancer celui-ci.")]


def _blancs(run: RunResult) -> list[Solution]:
    """Le cas contient des blancs entre chevrons (« <mot de passe> ») : au testeur de le compléter."""
    if run.interruption != "blancs":
        return []
    return [Solution("blancs", blancs.constat(blancs.trouver(run.case.text)),
                     "Ouvrir le cas, remplacer chaque blanc par sa vraie valeur (un libellé, une donnée de test), puis le "
                     "relancer. Pour un mot de passe, écrire {secret:NOM}.")]


def _repere(run: RunResult) -> list[Solution]:
    """L'agent a voulu taper un repère (« [mot de passe] ») que rien ne remplace : le cas ne donne pas la valeur."""
    if run.interruption != "repere":
        return []
    return [Solution("repere", "Le cas ne donne pas la valeur que l'agent devait saisir.",
                     "Écrire cette valeur dans l'étape du cas : {secret:NOM} pour un mot de passe (Alfred demandera sa "
                     "valeur), le texte entre guillemets pour une donnée de test. Puis relancer le cas.")]


def _secret(run: RunResult) -> list[Solution]:
    """Le cas écrit {secret:NOM}, et la variable ALFRED_SECRET_NOM n'a pas de valeur : au testeur de la donner."""
    manquants = list(getattr(getattr(run, "coffre", None), "manquants", None) or [])
    if not manquants:
        return []
    noms = [variable_du_secret(nom) for nom in manquants]
    if len(noms) == 1:
        return [Solution("secret", f"La variable {noms[0]} n'a pas de valeur.",
                         f"Ajouter la ligne {noms[0]}=… dans le fichier .env, relancer Alfred, puis relancer le cas.",
                         a_copier=f"{noms[0]}=")]
    liste = ", ".join(noms[:-1]) + f" et {noms[-1]}"
    return [Solution("secret", f"Les variables {liste} n'ont pas de valeur.",
                     "Ajouter une ligne pour chacune dans le fichier .env (NOM=…), relancer Alfred, puis relancer le cas.",
                     a_copier="\n".join(f"{nom}=" for nom in noms))]


def _site_injoignable(run: RunResult, deja: set[str]) -> list[Solution]:
    """Le site ne s'est pas ouvert (site.py). Le modèle n'y est pour rien : ni pause, ni fenêtre, ni autre moteur."""
    if run.interruption != "site":
        return []
    url, panne = run.case.url, getattr(run, "panne", None) or "autre"
    nom = site.hote(url)
    if panne == "refus" and site.local(url):
        return [Solution("site_local", f"Rien ne répond à l'adresse {url} : l'application n'est pas démarrée sur cet ordinateur, "
                         "ou elle écoute un autre port.", "Démarrer l'application, ou corriger le port dans l'adresse, puis relancer.")]
    if panne == "refus":
        return [Solution("site_arrete", f"{nom} refuse la connexion : le site est arrêté, ou l'adresse n'est pas la bonne.",
                         f"{DANS_LE_NAVIGATEUR}. Si oui, relancer ; sinon, corriger l'adresse du cas ou attendre que le site revienne.")]
    if panne == "nom":
        return [Solution("site_introuvable", f"Le nom « {urlsplit(url).hostname or nom} » est introuvable.",
                         "Vérifier l'orthographe de l'adresse. Si le site est interne (recette), connecter le VPN ou le réseau de "
                         "l'entreprise, puis relancer.")]
    if panne == "hors_ligne":
        return [Solution("connexion", "Cet ordinateur n'a pas de connexion à Internet.", CONNEXION)]
    if panne == "delai":
        constat = f"{nom} n'a pas répondu dans le délai."
        if "relancer" not in deja:
            return [Solution("relancer", constat, "Relancer : le site était peut-être lent à ce moment-là.", {})]
        return [Solution("site_lent", constat, f"{DANS_LE_NAVIGATEUR}. Si le site est interne (recette), connecter le VPN, puis relancer.")]
    if panne == "certificat":
        return [Solution("certificat", f"Le navigateur refuse le certificat de sécurité de {nom}.",
                         "Sur un environnement de recette, le certificat est souvent auto-signé ou expiré : demander un certificat "
                         "valide à l'équipe, ou l'adresse en http si elle existe.")]
    if panne == "https" and url.lower().startswith("https://"):
        return [Solution("essayer_http", f"{nom} ne répond pas en https à cette adresse.",
                         "Essayer la même adresse en http, dans le champ « Site à tester », puis relancer.", None, "http://" + url[8:])]
    return [Solution("site_injoignable", run.summary or "Le site ne s'est pas ouvert.", f"{DANS_LE_NAVIGATEUR}, puis relancer.")]


def _actions(run: RunResult, deja: set[str]) -> list[Solution]:
    trouve = _LIMITE.search(run.summary or "")
    if not trouve:
        return []
    limite = int(trouve.group(1))
    if "plus_d_actions" in deja:
        return [Solution("cas_trop_long", f"Même avec {limite} actions, le test ne conclut pas.", REVOIR)]
    constat = f"Le test s'est arrêté à la limite de {limite} actions, sans avoir conclu."
    if limite >= MAX_ACTIONS:
        return [Solution("cas_trop_long", constat, REVOIR)]
    plus = min(limite * 2, MAX_ACTIONS)
    return [Solution("plus_d_actions", constat, f"Relancer avec {plus} actions.", {"max_steps": plus})]


def _modele(run: RunResult, moteurs: list[str], deja: set[str]) -> list[Solution]:
    """Le modèle n'a pas répondu : quota, refus, ou panne (clé, crédit, modèle inconnu, réseau, délai, surcharge)."""
    sujet, de, avec = _noms(run)
    genre = run.interruption
    if genre == "quota_jour":
        constat = f"Le quota {de} est épuisé : attendre quelques minutes ne suffira pas."
        return _autre(run, moteurs, deja, constat) or [
            Solution("quota_jour", constat, "Choisir un autre modèle dans les réglages, ou reprendre demain.")]
    if genre == "quota":
        constat = f"Le quota par minute {de} est resté dépassé, malgré les pauses."
        if "relancer" not in deja:
            return [Solution("relancer", constat, "Relancer : si le quota le demande encore, l'agent patientera.", {})]
        return [Solution("patienter", constat,
                         "Attendre quelques minutes avant de relancer, ou choisir un autre modèle dans les réglages.")]
    if genre == "refus":
        constat = f"{sujet} a décliné la demande (filtre de sécurité) : il la déclinerait encore."
        return _autre(run, moteurs, deja, constat) or [Solution("autre_modele", constat, AUTRE_MODELE)]
    if genre != "modele":
        return []
    panne = getattr(run, "panne", None) or "autre"
    if panne == "cle":
        cle = CLES.get(run.provider, "de la clé d'API")
        premiere = Solution("cle", f"{sujet} refuse la clé d'API.", f"Vérifier la ligne {cle} du fichier .env, puis relancer Alfred.")
    elif panne == "credit":
        premiere = Solution("credit", f"Le crédit du compte {MOTEURS.get(run.provider, 'du modèle')} est épuisé.",
                            "Recharger le compte, ou choisir un autre moteur.")
    elif panne == "modele_inconnu":
        premiere = Solution("autre_modele", f"{sujet} ne connaît pas le modèle « {run.model} ».", AUTRE_MODELE)
    else:
        constat = {"reseau": f"La connexion {avec} a été coupée.", "delai": f"{sujet} a mis trop de temps à répondre.",
                   "surcharge": f"Le service {de} est surchargé."}.get(panne, f"{sujet} n'a pas pu répondre.")
        if "relancer" not in deja:
            premiere = Solution("relancer", constat, "Relancer.", {})
        elif panne == "reseau":
            premiere = Solution("connexion", constat, CONNEXION)
        else:
            premiere = Solution("plus_tard", constat, "Relancer plus tard, ou choisir un autre modèle dans les réglages.")
    # Le réseau coupé manquerait aussi à l'autre moteur : il n'est proposé que pour les autres pannes
    return [premiere] + ([] if panne == "reseau" else _autre(run, moteurs, deja, premiere.constat))


def _erreurs(run: RunResult, reglages: dict, moteurs: list[str], deja: set[str]) -> list[Solution]:
    trouve = _ERREURS.search(run.summary or "")
    if not trouve:
        return []
    nombre = int(trouve.group(1))
    dernieres = [step for step in run.steps if not step.result.ok][-nombre:]
    if dernieres and all(step.action is None for step in dernieres):  # pas d'action : la réponse du modèle était illisible
        constat = f"Le modèle a répondu {nombre} fois de suite dans une forme illisible."
        return _autre(run, moteurs, deja, constat) or [Solution("autre_modele", constat, AUTRE_MODELE)]
    # La même action demandée chaque fois, avec les mêmes arguments : le modèle tourne en rond. Vu sur un vrai cas le
    # 25/12/2026 : trois « select » identiques en échec avec un modèle, le cas réussi à la relance avec un autre.
    repetee = len(dernieres) > 1 and all(step.action is not None for step in dernieres) and len(
        {(step.action.name, json.dumps(step.action.args, sort_keys=True, default=str)) for step in dernieres}) == 1
    constat = f"L'agent a répété {nombre} fois la même action, qui échoue." if repetee else f"{nombre} actions de suite ont échoué."
    if dernieres:
        constat = _court(f"{constat} Dernière erreur : {dernieres[-1].result.detail}")
    autre = _autre(run, moteurs, deja, constat, " : un autre modèle peut s'y prendre autrement")
    trouvees = []
    if run.memory_replayed and reglages.get("use_memory", True) and "sans_memoire" not in deja:
        trouvees.append(Solution("sans_memoire", constat, "Relancer sans la mémoire : le parcours enregistré ne correspond "
                                 "peut-être plus à la page.", {"use_memory": False}))
    if repetee:  # un autre modèle d'abord : c'est ce qui a le plus de chances d'en sortir
        trouvees += autre
    if float(reglages.get("pause_s") or 0) < PAUSE_S and "avec_pause" not in deja:
        trouvees.append(Solution("avec_pause", constat, f"Relancer avec une pause de {PAUSE_S:g} secondes entre les actions : "
                                 "la page a peut-être besoin de temps.", {"pause_s": PAUSE_S}))
    if not reglages.get("headed") and "a_l_ecran" not in deja:
        trouvees.append(Solution("a_l_ecran", constat, A_L_ECRAN, {"headed": True}))
    if not repetee:
        trouvees += autre
    elif not autre:  # pas d'autre moteur avec une clé, ou déjà essayé : le changement de modèle se fait à la main
        trouvees.append(Solution("autre_modele", constat, "Choisir un autre modèle dans les réglages, puis relancer : celui-ci "
                                 "répète la même action."))
    return trouvees or [Solution("revoir_le_cas", constat, "Regarder l'étape en cause dans le rapport : l'élément visé n'existe "
                                 "peut-être plus, ou porte un autre nom. Préciser cette étape dans le cas.")]


def _sans_verification(run: RunResult, deja: set[str]) -> list[Solution]:
    if _SANS_VERIFICATION not in (run.summary or ""):
        return []
    if not expected_results(run.case.text):
        return [Solution("resultat_attendu", "Le modèle a conclu sans rien vérifier : le cas n'a aucun résultat attendu.",
                         "Ajouter au cas un résultat attendu vérifiable (un texte affiché, une adresse, un nombre), puis relancer.")]
    constat = "Le modèle a conclu sans faire aucune vérification."
    if "relancer" not in deja:
        return [Solution("relancer", constat, "Relancer.", {})]
    return [Solution("autre_modele", constat, MODELE_PLUS_FORT)]


def _non_verifies(run: RunResult, moteurs: list[str], deja: set[str]) -> list[Solution]:
    """Le modèle a conclu « réussi » sans prouver chaque résultat attendu (couverture.py) : le verdict l'a refusé."""
    if not _NON_VERIFIES.match(run.summary or ""):
        return []
    attendus = getattr(run, "attendus", None)  # tels que l'agent les a lus ; sinon, relus dans le cas
    manque = couverture.manquants(list(attendus) if attendus is not None else resultats_attendus(run.case.text), run.steps,
                                  getattr(run, "texte_lu", "") or "")
    combien = "un résultat attendu" if len(manque) <= 1 else f"{len(manque)} résultats attendus"
    constat = f"Le modèle a conclu sans prouver {combien} du cas."
    trouvees = [] if "relancer" in deja else [Solution("relancer", constat, "Relancer.", {})]
    trouvees += _autre(run, moteurs, deja, constat)
    if not trouvees:
        trouvees.append(Solution("autre_modele", constat, MODELE_PLUS_FORT))
    if any(not attendu.litteraux for attendu in manque):  # rien à recouper dans la ligne : tout tient à la parole du modèle
        ces = "ce résultat" if len(manque) == 1 else "un de ces résultats"
        trouvees.append(Solution("citer_le_texte", constat, f"Si {ces} se lit dans un texte de la page, l'écrire entre "
                                 "guillemets dans le cas : le programme le recoupera lui-même."))
    return trouvees


def _echec_contredit(run: RunResult, moteurs: list[str], deja: set[str]) -> list[Solution]:
    """L'IA conclut à un échec alors que tout ce que le cas attend est prouvé : le programme ne sait pas qui a raison.
    Si c'est l'IA, il manque un résultat attendu au cas ; au testeur de regarder, et de l'ajouter."""
    if not (run.summary or "").startswith(_ECHEC_CONTREDIT):
        return []
    constat = "L'IA dit avoir vu un problème que le cas ne vérifie pas."
    trouvees = [Solution("a_trancher", constat, "Regarder la dernière capture du rapport. Si l'IA a raison, ajouter au cas le "
                         "résultat attendu qui manque, puis relancer : l'échec sera alors prouvé.")]
    avis = _autre(run, moteurs, deja, constat, " pour avoir un second avis")
    if not avis and "relancer" not in deja:
        avis = [Solution("relancer", constat, "Relancer pour avoir un second avis.", {})]
    return trouvees + avis


def _oracle(run: RunResult, deja: set[str]) -> list[Solution]:
    details = {step.result.detail for step in run.steps}
    trouvees = []
    if oracle.INTERDIT in details and "avec_oracle" not in deja:
        trouvees.append(Solution(
            "avec_oracle", f"Un résultat de ce cas se vérifie à l'œil, et {oracle.NOM} était interdit pour ce test.",
            f"Relancer avec {oracle.NOM} : une capture d'écran partira à l'IA à chaque vérification visuelle, données "
            "personnelles cachées.", {"oracle": True}))
    if oracle.LIMITE in details:
        trouvees.append(Solution("oracle_limite", f"{oracle.NOM} a regardé l'écran {oracle.MAX_REGARDS} fois, la limite pour un test.",
                                 f"Découper le cas : au plus {oracle.MAX_REGARDS} vérifications visuelles par test."))
    return trouvees


def _terrain(run: RunResult) -> list[Solution]:
    """Une action refusée à la porte d'un site que le cas ne nomme pas : la ligne qui l'y ferait entrer, à copier."""
    sites: list[str] = []
    for step in run.steps:
        refuse = bornes.site_refuse(step.result.detail)
        if refuse and refuse not in sites:
            sites.append(refuse)
    return [Solution("ajouter_site", f"L'agent s'est arrêté à la porte de {nom} : ce site n'est pas écrit dans le cas.", AJOUTER_SITE,
                     None, f"Le test passe aussi par {'http' if ':' in nom else 'https'}://{nom}") for nom in sites[:MAX_SITES]]


def _conseil(run: RunResult) -> list[Solution]:
    """Le conseil du diagnostic de l'IA, s'il y en a un : il était rédigé, mais restait dans la fiche d'anomalie."""
    diagnostic = getattr(run, "diagnosis", None) or {}
    conseil = str(diagnostic.get("suggestion") or "").strip()
    if not conseil:
        return []
    return [Solution("conseil", str(diagnostic.get("titre") or "").strip(), conseil, None, "", "ia")]


def _regarder(reglages: dict, deja: set[str]) -> list[Solution]:
    if reglages.get("headed") or "a_l_ecran" in deja:
        return []
    return [Solution("a_l_ecran", "Le test n'a pas pu conclure, sans cause que le programme reconnaisse.", A_L_ECRAN, {"headed": True})]


def pour_une_panne(message: str, navigateur: str = "chromium", deja: Iterable[str] = ()) -> list[Solution]:
    """La mission n'a pas pu se dérouler (une erreur de Python, pas un verdict) : navigateur absent, ou autre chose."""
    message = message or ""
    trouve = _INSTALLER.search(message)
    if trouve or "Executable doesn't exist" in message:
        nom = trouve.group(1) if trouve else navigateur
        return [Solution("navigateur_absent", f"Le navigateur {NAVIGATEURS.get(nom, nom)} n'est pas installé pour Playwright.",
                         "Lancer cette commande dans le terminal, puis relancer la mission.", None,
                         f"python -m playwright install {nom}")]
    if "relancer" in set(deja):
        return []
    return [Solution("relancer", "Une erreur inattendue a interrompu la mission.",
                     "Relancer. Si l'erreur revient, le détail affiché dit où chercher.", {})]


def commande(arguments: list[str], relance: dict) -> str:
    """La ligne de commande qui applique une solution : celle du testeur, avec le réglage changé."""
    mots = list(arguments)

    def poser(option: str, valeur: str | None = None) -> None:
        """Met l'option (et sa valeur) à la place de l'ancienne, sinon à la fin."""
        nouveaux = [option] if valeur is None else [option, valeur]
        for position, mot in enumerate(mots):
            if mot == option:
                mots[position:position + len(nouveaux)] = nouveaux
                return
            if valeur is not None and mot.startswith(option + "="):
                mots[position:position + 1] = nouveaux
                return
        mots.extend(nouveaux)

    def retirer(option: str, avec_valeur: bool = False) -> None:
        position = 0
        while position < len(mots):
            if mots[position] == option:
                del mots[position:position + (2 if avec_valeur else 1)]
            elif avec_valeur and mots[position].startswith(option + "="):
                del mots[position]
            else:
                position += 1

    if "max_steps" in relance:
        poser("--max-steps", str(relance["max_steps"]))
    if "provider" in relance:
        poser("--provider", relance["provider"])
        retirer("--model", avec_valeur=True)  # le modèle nommé était celui de l'autre moteur
    if relance.get("use_memory") is False:
        poser("--sans-memoire")
    if "pause_s" in relance:
        poser("--pause", f"{relance['pause_s']:g}")
    if relance.get("headed"):
        poser("--headed")
    if relance.get("oracle"):
        retirer("--sans-oracle")
    return " ".join(["python", "-m", "agent"] + [f'"{mot}"' if re.search(r"\s", mot) else mot for mot in mots])
