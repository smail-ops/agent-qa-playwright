"""Synthèse d'une campagne pour le chef de projet : peut-on livrer ?

Le rapport d'un cas parle au testeur. Cette page parle à celui qui décide : elle
relit les resultat.json du dossier des rapports, retient le dernier verdict de
chaque cas et propose un feu, vert, orange ou rouge.

Tout est calculé par des règles fixes, sans IA : la page ne coûte rien et donne
le même résultat à chaque fois.

Dès deux jours de tests, la page regarde aussi plusieurs missions d'un coup : les
cas joués par jour (colonnes), les cas dont le verdict change (un carré par passage)
et, dans « Effort », les cas les plus longs (barres). Chaque dessin a ses chiffres
en tableau, et la version texte ne contient que ces tableaux.

- Feu rouge : au moins un point à traiter avant de livrer. C'est un échec que
  l'IA attribue à l'application avec une gravité bloquante ou majeure, un échec
  que personne n'a encore analysé, ou un cas de priorité haute qui n'est pas réussi.
- Feu orange : pas de point bloquant connu, mais tout n'est pas validé (anomalie
  mineure, échec à vérifier, cas non testé, à relancer ou pas encore joué). Ce n'est
  pas un feu vert : une personne doit regarder ces points avant de livrer.
- Feu vert : tous les cas joués sont réussis.

La gravité et la cause d'un échec viennent du diagnostic de l'IA (voir anomalie.py) :
la page le dit, et la décision reste humaine. La priorité, elle, est écrite par le
testeur dans le cas (ligne « Priorité : haute », voir testcase.py).

Exemples :
    python -m agent.synthese
    python -m agent.synthese --cas cas_de_test/boutique --titre "Boutique v1.2"
    python -m agent.synthese --depuis 2026-12-20 --jusqua 2026-12-22

La page est écrite dans rapports/synthese.html, avec sa version texte (synthese.md).
Le code de sortie suit le feu : 0 vert, 1 rouge, 2 orange (3 : erreur, ou rien à
synthétiser). Une chaîne de livraison peut donc s'arrêter dessus.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from statistics import median
from typing import NamedTuple
from urllib.parse import urlsplit

from .bilan import RAPPORTS, Execution, _jour, _ordre, dans_la_periode, duree, lire_executions, retenue
from .smoke import META_SECURITE, PASSAGE, STYLE_RAPPORT, carre  # même présentation que les autres rapports
from .testcase import TestCase, parse_test_case
from .user_stories import feature_cases

SORTIE = "synthese.html"  # dans le dossier des rapports, sauf --sortie

VERT, ORANGE, ROUGE, AUCUN = "vert", "orange", "rouge", "aucun"
CODES = {VERT: 0, ROUGE: 1, ORANGE: 2}  # code de sortie de la commande

# L'état d'un cas dans la synthèse
REUSSI = "réussi"
BLOQUANT = "à traiter avant de livrer"
MINEUR = "anomalie mineure"
A_VERIFIER = "échec à vérifier"
NON_TESTE = "non testé"
A_RELANCER = "à relancer"
PAS_JOUE = "pas encore joué"

# Ce qui a changé depuis le passage précédent du même cas, avant la période
REGRESSION, CORRIGE, PERSISTE, NOUVEAU = "régression", "corrigé", "toujours pas réussi", "nouveau"

# L'état d'une exigence, ou d'un site, d'après ses cas
VALIDEE, EN_ECHEC, A_CONFIRMER = "validée", "en échec", "à confirmer"
SANS_EXIGENCE = "Sans exigence"

# Pourquoi un cas est à traiter avant de livrer : (singulier, pluriel), dans l'ordre de la page
MOTIFS = {
    "bloquante": ("anomalie bloquante", "anomalies bloquantes"),
    "majeure": ("anomalie majeure", "anomalies majeures"),
    "inconnue": ("échec pas encore analysé", "échecs pas encore analysés"),
    "priorite": ("cas de priorité haute non réussi", "cas de priorité haute non réussis"),
}
RESERVES = {
    MINEUR: ("anomalie mineure", "anomalies mineures"),
    A_VERIFIER: ("échec à vérifier : le test ou l'environnement serait en cause, selon l'IA",
                 "échecs à vérifier : le test ou l'environnement serait en cause, selon l'IA"),
    NON_TESTE: ("cas non testé", "cas non testés"),
    A_RELANCER: ("cas à relancer", "cas à relancer"),
    PAS_JOUE: ("cas pas encore joué", "cas pas encore joués"),
}
_CODE = re.compile(r"\s*[A-Z]{2,}-\d+\b")

# Plusieurs missions, dans le temps (section « Dans le temps » et cas les plus longs de la section « Effort »)
JOURS = 10  # derniers jours de tests montrés
PASSAGES = 8  # derniers verdicts d'un cas regardés : son verdict change-t-il, et quelle est sa durée habituelle
LONGS = 5  # cas les plus longs montrés
QUESTIONS = 10  # questions posées une par une au PO ; au-delà, la page renvoie à ses tableaux
NOMS = 5  # cas nommés dans une question qui en regroupe plusieurs


@dataclass
class Ligne:
    """Un cas dans la synthèse : son dernier verdict de la période, et ce qu'il veut dire pour la livraison."""

    titre: str
    etat: str
    motif: str = ""  # pour un cas à traiter avant de livrer : une clé de MOTIFS
    execution: Execution | None = None  # None : le cas est prévu, mais n'a pas été joué sur la période
    priorite: str = ""
    exigence: str = ""
    url: str = ""
    precedent: Execution | None = None  # son dernier verdict avant la période
    evolution: str = ""  # régression, corrigé, toujours pas réussi, nouveau ; vide s'il reste réussi
    depuis: datetime | None = None  # pour un cas non réussi : le début de la série de passages sans réussite
    # Tous ses passages jusqu'à celui de la période, du plus ancien au plus récent (vide s'il n'y a pas été joué)
    passages: list[Execution] = field(default_factory=list)


class Jour(NamedTuple):
    """Un jour de tests : les cas joués ce jour-là, comptés une fois chacun, selon leur dernier verdict du jour."""

    jour: date
    reussis: int
    echecs: int
    bloques: int


@dataclass
class Synthese:
    lignes: list[Ligne] = field(default_factory=list)
    niveau: str = AUCUN
    phrase: str = ""
    reserves: list[str] = field(default_factory=list)  # ce qui n'est pas réussi, compté par nature
    depuis: date | None = None  # premier et dernier jour de la période
    jusqua: date | None = None
    executions: int = 0  # l'effort de la période : toutes ses exécutions, même remplacées par un passage plus récent
    duree_s: float = 0.0
    appels: int = 0
    modeles: list[str] = field(default_factory=list)
    jours: list[Jour] = field(default_factory=list)  # les derniers jours de tests, jusqu'à la fin de la période


class Groupe(NamedTuple):
    """Une exigence, ou un site, et l'état de ses cas."""

    nom: str
    cas: int
    reussis: int
    etat: str


def cle(titre: str) -> str:
    """Deux exécutions sont celles du même cas si leur titre est le même, à la casse et aux espaces près."""
    return " ".join(titre.split()).casefold()


def classer(execution: Execution | None, priorite: str = "") -> tuple[str, str]:
    """L'état d'un cas d'après son dernier verdict, et le motif s'il est à traiter avant de livrer."""
    if execution is None:
        etat, motif = PAS_JOUE, ""
    elif execution.interrompue:
        etat, motif = A_RELANCER, ""
    elif execution.statut == "PASS":
        return REUSSI, ""
    elif execution.statut == "BLOQUE":
        etat, motif = NON_TESTE, ""
    else:
        avis = execution.diagnostic or {}
        nature, gravite = avis.get("nature"), avis.get("gravite")
        if nature in ("test", "environnement"):
            etat, motif = A_VERIFIER, ""
        elif nature == "bug" and gravite == "mineure":
            etat, motif = MINEUR, ""
        else:  # sans avis exploitable sur la gravité, un échec bloque jusqu'à son analyse
            etat, motif = BLOQUANT, gravite if nature == "bug" and gravite in ("bloquante", "majeure") else "inconnue"
    if etat != BLOQUANT and priorite == "haute":
        return BLOQUANT, "priorite"
    return etat, motif


def _compte(nombre: int, formes: tuple[str, str]) -> str:
    return f"{nombre} {formes[0] if nombre == 1 else formes[1]}"


def decider(lignes: list[Ligne]) -> tuple[str, str, list[str]]:
    """Le feu proposé, sa phrase et les réserves : ce qui n'est pas réussi, compté par nature."""
    if not any(ligne.execution is not None for ligne in lignes):
        return AUCUN, "Aucun cas joué sur cette période.", []
    reserves = [_compte(nombre, formes) for motif, formes in MOTIFS.items()
                if (nombre := sum(1 for ligne in lignes if ligne.etat == BLOQUANT and ligne.motif == motif))]
    reserves += [_compte(nombre, formes) for etat, formes in RESERVES.items()
                 if (nombre := sum(1 for ligne in lignes if ligne.etat == etat))]
    bloquants = sum(1 for ligne in lignes if ligne.etat == BLOQUANT)
    reussis = sum(1 for ligne in lignes if ligne.etat == REUSSI)
    if bloquants:
        return ROUGE, f"{_compte(bloquants, ('point', 'points'))} à traiter avant de livrer.", reserves
    if reussis == len(lignes):
        phrase = "Le cas joué est réussi." if reussis == 1 else f"Les {reussis} cas joués sont réussis."
        return VERT, phrase, reserves
    restants = len(lignes) - reussis
    accord = "n'est pas validé" if restants == 1 else "ne sont pas validés"
    return ORANGE, f"Pas de point bloquant connu, mais {restants} cas sur {len(lignes)} {accord}.", reserves


def _tri(titre: str) -> tuple:
    """Ordre de la page : les cas qui ont un code d'abord, CT-2 avant CT-10."""
    morceaux = [(0, int(m), "") if m.isdigit() else (1, 0, m.casefold()) for m in re.split(r"(\d+)", titre) if m]
    return _CODE.match(titre) is None, morceaux


def _evolution(passages: list[Execution], derniere: Execution | None, debut: date) -> tuple[Execution | None, str, datetime | None]:
    """Le verdict précédent du cas (avant la période), ce qui a changé, et depuis quand il n'est plus réussi."""
    if derniere is None or derniere.interrompue:
        return None, "", None
    verdicts = sorted((e for e in passages if not e.interrompue and e.debut is not None), key=_ordre)
    avant = [e for e in verdicts if e.debut.date() < debut]
    precedent = avant[-1] if avant else None
    reussi = derniere.statut == "PASS"
    if precedent is None:
        evolution = NOUVEAU
    elif precedent.statut == "PASS":
        evolution = "" if reussi else REGRESSION
    else:
        evolution = CORRIGE if reussi else PERSISTE
    serie = None
    if not reussi:
        serie = derniere.debut
        for passage in reversed([e for e in verdicts if _ordre(e) < _ordre(derniere)]):
            if passage.statut == "PASS":
                break
            serie = passage.debut
    return precedent, evolution, serie


def _jours(executions: list[Execution]) -> list[Jour]:
    """Les derniers jours de tests. Un cas rejoué dans la journée compte une fois, avec son dernier verdict du jour."""
    par_jour: dict[date, dict[str, list[Execution]]] = {}
    for execution in executions:
        par_jour.setdefault(execution.debut.date(), {}).setdefault(cle(execution.titre), []).append(execution)
    jours = []
    for jour in sorted(par_jour)[-JOURS:]:
        verdicts = [retenue(passages).statut for passages in par_jour[jour].values()]
        jours.append(Jour(jour, verdicts.count("PASS"), verdicts.count("FAIL"), verdicts.count("BLOQUE")))
    return jours


def synthetiser(executions: list[Execution], *, depuis: date | None = None, jusqua: date | None = None,
                prevus: list[TestCase] | None = None) -> Synthese:
    """La synthèse d'une période : une ligne par cas, avec son dernier verdict.

    Sans période, c'est le dernier jour où des tests ont tourné. prevus : les cas du périmètre (un dossier de
    cas) ; ceux qui n'ont pas été joués apparaissent alors, et les exécutions des autres cas sont ignorées.
    """
    connus = {cle(cas.title): cas for cas in prevus} if prevus is not None else None
    perimetre = [e for e in executions if e.titre and (connus is None or cle(e.titre) in connus)]
    jours = [e.debut.date() for e in perimetre if e.debut is not None and (jusqua is None or e.debut.date() <= jusqua)]
    if depuis is None and jours:
        depuis = max(jours)
    def joue(execution: Execution) -> bool:  # pendant la période
        return depuis is not None and dans_la_periode(execution, depuis, jusqua)

    periode = [e for e in perimetre if joue(e)]
    par_cas: dict[str, list[Execution]] = {}
    for execution in perimetre:
        par_cas.setdefault(cle(execution.titre), []).append(execution)

    lignes = []
    for nom in (connus if connus is not None else par_cas):
        passages = par_cas.get(nom, [])
        derniere = retenue([e for e in passages if joue(e)])
        if derniere is None and connus is None:
            continue  # ce cas n'a pas tourné sur la période
        prevu = connus[nom] if connus is not None else None  # avec un périmètre, le cas d'aujourd'hui fait foi
        priorite = (prevu.priorite or "") if prevu else derniere.priorite
        etat, motif = classer(derniere, priorite)
        precedent, evolution, serie = _evolution(passages, derniere, depuis) if depuis else (None, "", None)
        avant = sorted((e for e in passages if _ordre(e) <= _ordre(derniere)), key=_ordre) if derniere else []
        lignes.append(Ligne(titre=prevu.title if prevu else derniere.titre, etat=etat, motif=motif, execution=derniere,
                            priorite=priorite, exigence=(prevu.exigence or "") if prevu else derniere.exigence,
                            url=prevu.url if prevu else derniere.url, precedent=precedent, evolution=evolution,
                            depuis=serie, passages=avant))
    lignes.sort(key=lambda ligne: _tri(ligne.titre))
    niveau, phrase, reserves = decider(lignes)
    fin = jusqua or max((e.debut.date() for e in periode), default=None)
    connues = [e for e in perimetre if e.debut is not None and (fin is None or e.debut.date() <= fin)]
    return Synthese(lignes=lignes, niveau=niveau, phrase=phrase, reserves=reserves, depuis=depuis, jusqua=fin,
                    executions=len(periode), duree_s=round(sum(e.duree_s for e in periode), 1),
                    appels=sum(e.appels for e in periode),
                    modeles=list(dict.fromkeys(e.modele for e in periode if e.modele)),
                    jours=_jours(connues) if periode else [])


def derniers_verdicts(ligne: Ligne) -> list[Execution]:
    """Les derniers passages du cas qui ont donné un verdict : un arrêt demandé ou un quota épuisé n'en est pas un."""
    return [e for e in ligne.passages if not e.interrompue][-PASSAGES:]


def changements(ligne: Ligne) -> int:
    """Combien de fois le verdict du cas a changé d'un passage au suivant, sur ses derniers passages."""
    verdicts = [e.statut for e in derniers_verdicts(ligne)]
    return sum(1 for avant, apres in zip(verdicts, verdicts[1:]) if avant != apres)


def instables(lignes: list[Ligne]) -> list[Ligne]:
    """Les cas dont le verdict a changé au moins deux fois : un seul changement est une régression ou une correction."""
    return sorted((ligne for ligne in lignes if changements(ligne) >= 2), key=lambda ligne: -changements(ligne))


def plus_longs(lignes: list[Ligne]) -> list[tuple[Ligne, float, int]]:
    """Les cas les plus longs : (cas, durée habituelle en secondes, appels à l'IA habituels), médianes des derniers passages."""
    habitudes = []
    for ligne in lignes:
        mesures = [e for e in derniers_verdicts(ligne) if e.duree_s > 0]  # 0 : un vieux résultat sans durée, pas une mesure
        if mesures:
            habitudes.append((ligne, median(e.duree_s for e in mesures), round(median(e.appels for e in mesures))))
    return sorted(habitudes, key=lambda h: -h[1])[:LONGS]


def _groupes(lignes: list[Ligne], nom_de) -> list[Groupe]:
    membres: dict[str, list[Ligne]] = {}
    for ligne in lignes:
        membres.setdefault(nom_de(ligne), []).append(ligne)
    groupes = []
    for nom, cas in membres.items():
        reussis = sum(1 for ligne in cas if ligne.etat == REUSSI)
        # « en échec » : un vrai FAIL que rien n'attribue au test ou à l'environnement
        echec = any(ligne.etat in (BLOQUANT, MINEUR) and ligne.execution is not None and not ligne.execution.interrompue
                    and ligne.execution.statut == "FAIL" for ligne in cas)
        groupes.append(Groupe(nom, len(cas), reussis, EN_ECHEC if echec else VALIDEE if reussis == len(cas) else A_CONFIRMER))
    return groupes


def par_exigence(lignes: list[Ligne]) -> list[Groupe]:
    """L'état de chaque exigence d'après ses cas. Vide si aucun cas ne nomme son exigence."""
    if not any(ligne.exigence for ligne in lignes):
        return []
    groupes = _groupes(lignes, lambda ligne: ligne.exigence or SANS_EXIGENCE)
    return sorted(groupes, key=lambda groupe: (groupe.nom == SANS_EXIGENCE, _tri(groupe.nom)))


def par_site(lignes: list[Ligne]) -> list[Groupe]:
    """L'état de chaque site testé. Vide s'il n'y en a qu'un."""
    groupes = _groupes(lignes, lambda ligne: urlsplit(ligne.url).netloc or "Adresse inconnue")
    return sorted(groupes, key=lambda groupe: groupe.nom.casefold()) if len(groupes) > 1 else []


# --- La page -------------------------------------------------------------------------------------

FEUX = {VERT: ("Feu vert", "🟢", "OK"), ORANGE: ("Feu orange", "🟠", "reserves"), ROUGE: ("Feu rouge", "🔴", "KO"),
        AUCUN: ("Pas de décision", "⚪", "neutre")}  # libellé, signe en Markdown, classe de couleur en HTML
ETATS_GROUPE = {VALIDEE: "✅ Validée", EN_ECHEC: "❌ En échec", A_CONFIRMER: "⚠️ À confirmer"}
# Les quatre chiffres de la page : libellé, états comptés, classe de couleur, puis singulier et pluriel pour la barre
CHIFFRES = (("Réussis", (REUSSI,), "OK", "réussi", "réussis"),
            ("À traiter avant de livrer", (BLOQUANT,), "KO", "à traiter avant de livrer", "à traiter avant de livrer"),
            ("Sous réserve", (MINEUR, A_VERIFIER), "reserves", "sous réserve", "sous réserve"),
            ("Non testés", (NON_TESTE, A_RELANCER, PAS_JOUE), "neutre", "non testé", "non testés"))
LIRE = (
    "Feu rouge : au moins un point à traiter avant de livrer. C'est un échec que l'IA attribue à l'application avec une "
    "gravité bloquante ou majeure, un échec que personne n'a encore analysé, ou un cas de priorité haute qui n'est pas réussi.",
    "Feu orange : pas de point bloquant connu, mais tout n'est pas validé (anomalie mineure, échec à vérifier, cas non "
    "testé). Une personne doit regarder ces points avant de livrer.",
    "Feu vert : tous les cas joués sont réussis. Cela ne prouve pas l'absence de défaut ailleurs : la page ne parle que "
    "des cas joués.",
    "Un échec est constaté par le programme, sur une vérification réelle. Sa gravité et sa cause sont des avis de l'IA : "
    "un testeur doit les confirmer avant la décision.",
    "La priorité d'un cas est écrite par le testeur dans le cas (ligne « Priorité : haute »).",
    "Pour chaque cas, seul son dernier passage de la période compte.",
)


class Lien(NamedTuple):
    texte: str
    adresse: str


def _court(texte: str, limite: int = 200) -> str:
    texte = " ".join(str(texte).split())
    return texte if len(texte) <= limite else texte[: limite - 1].rstrip() + "…"


def _code(titre: str) -> str:
    trouve = _CODE.match(titre)
    return trouve.group(0).strip() if trouve else ""


def _noms(lignes: list[Ligne]) -> dict[str, str]:
    """Le nom court de chaque cas : son code (CT-02), ou son titre s'il n'en a pas ou le partage (scénarios d'une user story)."""
    codes = [_code(ligne.titre) for ligne in lignes]
    return {ligne.titre: code if code and codes.count(code) == 1 else ligne.titre for ligne, code in zip(lignes, codes)}


def _constat(ligne: Ligne) -> str:
    """Ce qui s'est passé, en une phrase : le titre de l'anomalie, la vérification en échec, ou la conclusion."""
    execution = ligne.execution
    if execution is None:
        return "Pas encore joué sur cette période."
    if execution.interrompue:
        return _court(f"Exécution interrompue : {execution.conclusion}")
    if execution.statut == "FAIL":
        avis = execution.diagnostic or {}
        return _court(avis.get("titre") or (execution.echecs[0] if execution.echecs else execution.conclusion)
                      or "Échec sans détail.")
    return _court(execution.conclusion or "Non testé, sans détail.")


def _pourquoi(ligne: Ligne) -> str:
    libelle = MOTIFS[ligne.motif][0].capitalize()
    return f"{libelle}, selon l'IA" if ligne.motif in ("bloquante", "majeure") else libelle


def _etat(ligne: Ligne) -> str:
    """Pour le tableau « à vérifier » : ce que le testeur doit regarder."""
    if ligne.etat == A_VERIFIER:
        cause = "l'environnement" if (ligne.execution.diagnostic or {}).get("nature") == "environnement" else "le test"
        return f"Échec à vérifier : {cause}, selon l'IA"
    return ligne.etat.capitalize()


def _depuis_quand(ligne: Ligne) -> str:
    if ligne.evolution == REGRESSION:
        return f"Régression : réussi le {ligne.precedent.debut:%d/%m}"
    if ligne.evolution == PERSISTE and ligne.depuis is not None:
        return f"Depuis le {ligne.depuis:%d/%m}"
    return "Premier passage" if ligne.evolution == NOUVEAU else ""


def _detail(ligne: Ligne, liens: str) -> Lien | str:
    """Le lien vers la fiche d'anomalie du passage, sinon vers son rapport."""
    execution = ligne.execution
    if execution is None:
        return ""
    if execution.anomalie:
        return Lien("fiche d'anomalie", f"{liens}{execution.dossier}/{execution.anomalie}")
    return Lien("rapport", f"{liens}{execution.dossier}/{execution.page or 'rapport.md'}")


def _cas(ligne: Ligne) -> str:
    return f"{ligne.titre} (priorité haute)" if ligne.priorite == "haute" else ligne.titre


def periode(bilan: Synthese) -> str:
    if bilan.depuis is None:
        return "Aucune exécution"
    if bilan.jusqua is None or bilan.jusqua == bilan.depuis:
        return f"Exécutions du {bilan.depuis:%d/%m/%Y}"
    return f"Exécutions du {bilan.depuis:%d/%m/%Y} au {bilan.jusqua:%d/%m/%Y}"


def chiffres(bilan: Synthese) -> list[tuple[str, int, str, str]]:
    """Réussis, à traiter avant de livrer, sous réserve, non testés : (libellé, nombre, classe, nombre en toutes lettres)."""
    resultat = []
    for libelle, etats, classe, un, plusieurs in CHIFFRES:
        nombre = sum(1 for ligne in bilan.lignes if ligne.etat in etats)
        resultat.append((libelle, nombre, classe, f"{nombre} {un if nombre == 1 else plusieurs}"))
    return resultat


def _changements(lignes: list[Ligne]) -> list[str]:
    """Régressions, corrections, cas toujours pas réussis et nouveaux cas, en une ligne chacun."""
    courts = _noms(lignes)

    def noms(evolution, avec_date=False):
        return [courts[ligne.titre] + (f" (depuis le {ligne.depuis:%d/%m})" if avec_date and ligne.depuis else "")
                for ligne in lignes if ligne.evolution == evolution]

    lignes_page = []
    for trouves, formes in ((noms(REGRESSION), ("régression", "régressions")), (noms(CORRIGE), ("cas corrigé", "cas corrigés")),
                            (noms(PERSISTE, True), ("cas toujours pas réussi", "cas toujours pas réussis")),
                            (noms(NOUVEAU), ("nouveau cas", "nouveaux cas"))):
        if trouves:
            lignes_page.append(f"{_compte(len(trouves), formes)} : {', '.join(trouves)}")
    return lignes_page


def _depuis_le(ligne: Ligne) -> str:
    """Depuis quand le cas n'est plus réussi, en une phrase, pour une question au PO."""
    if ligne.evolution == REGRESSION:
        return f" Ce cas réussissait le {ligne.precedent.debut:%d/%m}."
    if ligne.evolution == PERSISTE and ligne.depuis is not None:
        return f" Ce cas n'est pas réussi depuis le {ligne.depuis:%d/%m}."
    return ""


def _plusieurs(lignes: list[Ligne]) -> str:
    """Les titres de quelques cas : les cinq premiers, puis « et 3 autres »."""
    titres = [ligne.titre for ligne in lignes[:NOMS]]
    reste = len(lignes) - len(titres)
    return ", ".join(titres) + (f" et {reste} autre{'s' if reste > 1 else ''}" if reste else "")


class Question(NamedTuple):
    """Une question pour le PO, et les cas dont elle parle (aucun pour une question générale)."""

    texte: str
    lignes: tuple = ()


def questions_detaillees(lignes: list[Ligne]) -> list[Question]:
    """Ce que le PO doit trancher, par des règles fixes : une question par point ouvert, ce qui bloque d'abord.

    La page constate, le PO décide : une anomalie connue peut partir en livraison, un cas non testé peut attendre.
    Les échecs à vérifier et les cas non testés sont regroupés en une question chacun.
    """
    une_par_une = []
    for ligne in lignes:
        if ligne.etat != BLOQUANT:
            continue
        constat = _constat(ligne).rstrip(".")
        if ligne.motif in ("bloquante", "majeure"):
            texte = (f"{ligne.titre} : {MOTIFS[ligne.motif][0]} « {constat} ».{_depuis_le(ligne)} "
                     "On corrige avant de livrer, ou on livre avec cette anomalie connue ?")
        elif ligne.motif == "inconnue":
            texte = (f"{ligne.titre} : échec pas encore analysé (« {constat} »).{_depuis_le(ligne)} "
                     "Qui l'analyse avant la décision ?")
        else:  # un cas de priorité haute qui n'est pas réussi : non testé, pas joué, anomalie mineure...
            texte = (f"{ligne.titre}, de priorité haute, n'est pas réussi (« {constat} »).{_depuis_le(ligne)} "
                     "La livraison peut-elle partir sans ce cas ?")
        une_par_une.append(Question(texte, (ligne,)))
    une_par_une += [Question(f"{ligne.titre} : anomalie mineure « {_constat(ligne).rstrip('.')} ».{_depuis_le(ligne)} "
                             "Acceptable pour cette livraison ?", (ligne,)) for ligne in lignes if ligne.etat == MINEUR]
    une_par_une += [Question(f"{ligne.titre} est réussi, mais son verdict a changé {changements(ligne)} fois sur ses {PASSAGES} "
                             "derniers passages. Se fie-t-on à ce résultat ?", (ligne,))
                    for ligne in instables(lignes) if ligne.etat == REUSSI]
    reste = len(une_par_une) - QUESTIONS
    posees = une_par_une[:QUESTIONS]
    if reste > 0:
        posees.append(Question(f"Et {reste} autre{'s' if reste > 1 else ''} point{'s' if reste > 1 else ''} du même genre : "
                               "voir les tableaux de la page."))
    a_verifier = [ligne for ligne in lignes if ligne.etat == A_VERIFIER]
    if a_verifier:
        posees.append(Question(f"{_compte(len(a_verifier), ('échec', 'échecs'))} à vérifier par le testeur : "
                               f"{_plusieurs(a_verifier)}. Attend-on son avis avant de décider ?", tuple(a_verifier)))
    non_testes = [ligne for ligne in lignes if ligne.etat in (NON_TESTE, A_RELANCER, PAS_JOUE)]
    if non_testes:
        seul = len(non_testes) == 1
        posees.append(Question(f"{_compte(len(non_testes), ('cas non testé', 'cas non testés'))} : {_plusieurs(non_testes)}. "
                               f"On livre sans {'lui' if seul else 'eux'}, ou on attend {'son' if seul else 'leur'} passage ?",
                               tuple(non_testes)))
    if not posees and lignes:  # tout est réussi : reste ce que la page ne peut pas savoir
        posees.append(Question("Le cas joué est réussi. Couvre-t-il tout ce qui part dans cette livraison ?" if len(lignes) == 1
                               else f"Les {len(lignes)} cas joués sont réussis. Couvrent-ils tout ce qui part dans cette livraison ?"))
    return posees


def questions(lignes: list[Ligne]) -> list[str]:
    """Les questions pour le PO, en texte."""
    return [question.texte for question in questions_detaillees(lignes)]


def blocs(bilan: Synthese, *, titre: str = "", liens: str = "") -> list[tuple]:
    """Le contenu de la page, indépendant de sa forme : rendu_markdown et rendu_html l'écrivent chacun à leur façon.

    liens : chemin du dossier des rapports vu depuis la page (vide si elle y est rangée, sinon « ../rapports/ »).
    """
    lignes = bilan.lignes
    libelle = FEUX[bilan.niveau][0]
    nombre = _compte(len(lignes), ("cas", "cas"))
    page: list[tuple] = [
        ("titre", "Point de recette" + (f" : {titre}" if titre else "")),
        ("meta", f"{periode(bilan)} · {nombre} · page calculée sans IA, par des règles fixes"),
        ("section", "Décision proposée"),
        ("feu", bilan.niveau, libelle, bilan.phrase),
    ]
    if bilan.reserves:
        page.append(("liste", bilan.reserves))
    page.append(("note", "C'est une proposition : la décision reste humaine."))
    a_trancher = questions(lignes) if any(ligne.execution is not None for ligne in lignes) else []
    if a_trancher:
        page += [("section", "Questions pour le PO"), ("numeros", a_trancher)]
    page += [("section", "En chiffres"), ("chiffres", chiffres(bilan))]

    def detail(ligne: Ligne):
        return _detail(ligne, liens)

    def tableau(titre_section: str, etats: tuple, colonnes: dict) -> list[tuple]:
        """Une section et son tableau, une rangée par cas dans l'un de ces états. Rien si aucun cas n'y est."""
        choisies = [ligne for ligne in lignes if ligne.etat in etats]
        if not choisies:
            return []
        return [("section", titre_section),
                ("tableau", list(colonnes), [[valeur(ligne) for valeur in colonnes.values()] for ligne in choisies])]

    page += tableau("À traiter avant de livrer", (BLOQUANT,),
                    {"Cas": _cas, "Constat": _constat, "Pourquoi": _pourquoi, "Depuis quand": _depuis_quand, "Détail": detail})
    page += tableau("Anomalies mineures", (MINEUR,),
                    {"Cas": _cas, "Constat": _constat, "Depuis quand": _depuis_quand, "Détail": detail})
    page += tableau("À vérifier par le testeur", (A_VERIFIER, NON_TESTE, A_RELANCER),
                    {"Cas": _cas, "Ce qui s'est passé": _constat, "État": _etat, "Depuis quand": _depuis_quand,
                     "Détail": detail})
    pas_joues = [_cas(ligne) for ligne in lignes if ligne.etat == PAS_JOUE]
    if pas_joues:
        page += [("section", "Pas encore joués"), ("liste", pas_joues)]

    if any(ligne.execution is not None for ligne in lignes):
        page.append(("section", "Depuis le passage précédent"))
        if any(ligne.precedent is not None for ligne in lignes):
            page.append(("liste", _changements(lignes) or ["Rien n'a changé : les mêmes cas réussissent."]))
        else:
            page.append(("note", "Aucun passage plus ancien de ces cas : rien à comparer."))

    if len(bilan.jours) >= 2:  # une tendance demande au moins deux jours de tests
        page += [("section", "Dans le temps"), ("sous-section", "Les derniers jours de tests"),
                 ("note", "Chaque cas compte une fois par jour, avec son dernier verdict du jour."),
                 ("jours", [tuple(jour) for jour in bilan.jours])]
        changeants = instables(lignes)
        if changeants:
            page += [("sous-section", "Cas au verdict changeant"),
                     ("note", f"Un cas est listé ici quand son verdict a changé au moins deux fois sur ses {PASSAGES} derniers "
                              "passages : soit l'application a bougé, soit le cas est instable. À regarder avant de se fier "
                              "à son dernier verdict."),
                     ("passages", [(ligne.titre, [(e.statut, e.debut) for e in derniers_verdicts(ligne)], changements(ligne))
                                   for ligne in changeants])]
        else:
            page.append(("note", f"Aucun cas au verdict changeant : sur les {PASSAGES} derniers passages de chaque cas, le "
                                 "verdict a changé une fois au plus."))

    for nom, groupes in (("Par exigence", par_exigence(lignes)), ("Par site", par_site(lignes))):
        if groupes:
            mots = {etat: mot.replace("Validée", "Validé") if nom == "Par site" else mot
                    for etat, mot in ETATS_GROUPE.items()}  # une exigence est validée, un site est validé
            page += [("section", nom),
                     ("tableau", [nom.removeprefix("Par ").capitalize(), "Cas", "Réussis", "État"],
                      [[groupe.nom, str(groupe.cas), str(groupe.reussis), mots[groupe.etat]] for groupe in groupes])]
            break  # les exigences d'abord ; les sites seulement si aucun cas ne nomme son exigence

    if bilan.executions:
        effort = [_compte(bilan.executions, ("exécution", "exécutions")), f"{duree(bilan.duree_s)} de machine",
                  _compte(bilan.appels, ("appel à l'IA", "appels à l'IA")), *bilan.modeles]
        page += [("section", "Effort"), ("note", " · ".join(effort))]
        longs = plus_longs(lignes)
        if len(longs) >= 2:  # avec un seul cas, il n'y a rien à comparer
            page += [("sous-section", "Les cas les plus longs"),
                     ("note", f"Durée habituelle d'un cas : la médiane de ses {PASSAGES} derniers passages."),
                     ("durees", [(ligne.titre, secondes, appels) for ligne, secondes, appels in longs])]
    page += [("section", "Comment lire cette page"), ("liste", list(LIRE))]
    return page


GRAPHIQUES = ("jours", "passages", "durees")  # les blocs de la page qui se dessinent


def chiffres_de(genre: str, donnees: list) -> tuple[tuple, list[tuple]]:
    """Les chiffres d'un graphique, en tableau : la page Markdown n'a qu'eux, la page HTML les replie sous le dessin."""
    if genre == "jours":
        return (("Jour", "Cas joués", "Réussis", "Échecs", "Bloqués"),
                [(f"{jour:%d/%m}", reussis + echecs + bloques, reussis, echecs, bloques)
                 for jour, reussis, echecs, bloques in donnees])
    if genre == "durees":
        return ("Cas", "Durée habituelle", "Appels à l'IA"), [(titre, duree(secondes), appels) for titre, secondes, appels in donnees]
    return (("Cas", "Derniers passages, du plus ancien au plus récent", "Changements de verdict"),
            [(titre, " ".join(PASSAGE[statut][2] for statut, _ in passages), nombre) for titre, passages, nombre in donnees])


def _nombre(nombre: int, singulier: str, pluriel: str) -> str:
    """« 0 échec », « 1 échec », « 2 échecs » : en français, zéro ne prend pas le pluriel."""
    return f"{nombre} {singulier if nombre < 2 else pluriel}"


def _echelle(maximum: float) -> tuple[int, int]:
    """Le haut de l'axe et son pas : des repères ronds, six au plus."""
    pas = next(p * 10 ** rang for rang in range(9) for p in (1, 2, 5) if maximum / (p * 10 ** rang) <= 5)
    return max(-(-int(maximum) // pas), 1) * pas, pas


def colonnes(jours: list[tuple]) -> str:
    """Les cas joués par jour de tests : réussis en bas, puis échecs, puis bloqués. (jour, réussis, échecs, bloqués).

    En SVG, sans script. Le total est posé sur la colonne, le détail est au survol et dans le tableau replié dessous.
    """
    largeur, gauche, droite, haut, plein, epais = 960, 44, 16, 24, 150, 24
    bas = haut + plein
    sommet, pas = _echelle(max(reussis + echecs + bloques for _, reussis, echecs, bloques in jours))
    place = (largeur - gauche - droite) / len(jours)
    o = [f'<svg viewBox="0 0 {largeur} {bas + 26}" role="img" style="width:100%;height:auto;font-size:13px" '
         'aria-label="Cas joués par jour de tests, selon leur dernier verdict du jour">']
    for repere in range(0, sommet + 1, pas):
        y = bas - plein * repere / sommet
        o.append(f'<line class="grille" x1="{gauche}" x2="{largeur - droite}" y1="{y:.1f}" y2="{y:.1f}"/>'
                 f'<text class="discret" x="{gauche - 8}" y="{y + 4:.1f}" text-anchor="end">{repere}</text>')
    for rang, (jour, reussis, echecs, bloques) in enumerate(jours):
        centre = gauche + place * (rang + 0.5)
        x, total = centre - epais / 2, reussis + echecs + bloques
        detail = ", ".join((_nombre(total, "cas joué", "cas joués"), _nombre(reussis, "réussi", "réussis"),
                            _nombre(echecs, "échec", "échecs"), _nombre(bloques, "bloqué", "bloqués")))
        o.append(f'<g class="ligne"><title>{jour:%d/%m} : {detail}</title>'
                 f'<rect class="survol" x="{gauche + place * rang:.1f}" y="0" width="{place:.1f}" height="{bas + 26}"/>')
        segments = [(classe, nombre) for classe, nombre in (("ok", reussis), ("ko", echecs), ("reserves", bloques)) if nombre]
        pied = float(bas)
        for indice, (classe, nombre) in enumerate(segments):
            tete = pied - plein * nombre / sommet
            if indice:  # un écart de 2 unités sépare deux segments
                pied -= 2
            tete = min(tete, pied - 1)  # un seul cas sur deux cents reste visible : 1 unité au moins
            if indice < len(segments) - 1:
                o.append(f'<rect class="p-{classe}" x="{x:.1f}" y="{tete:.1f}" width="{epais}" height="{pied - tete:.1f}"/>')
            else:  # le haut de la colonne est arrondi, son pied reste droit
                r = min(4.0, pied - tete)
                o.append(f'<path class="p-{classe}" d="M{x:.1f},{pied:.1f} V{tete + r:.1f} Q{x:.1f},{tete:.1f} {x + r:.1f},{tete:.1f} '
                         f'H{x + epais - r:.1f} Q{x + epais:.1f},{tete:.1f} {x + epais:.1f},{tete + r:.1f} V{pied:.1f} Z"/>')
            pied = tete
        o.append(f'<text x="{centre:.1f}" y="{pied - 6:.1f}" text-anchor="middle">{total}</text>'
                 f'<text class="discret" x="{centre:.1f}" y="{bas + 18}" text-anchor="middle">{jour:%d/%m}</text></g>')
    return "".join(o) + "</svg>"


def barres(durees: list[tuple]) -> str:
    """Les cas les plus longs, une barre chacun, la durée au bout : (titre, secondes, appels à l'IA), le plus long d'abord."""
    e = html.escape
    largeur, gauche, droite, rang, haut, epais = 960, 330, 110, 24, 6, 14
    maximum = max(secondes for _, secondes, _ in durees)
    o = [f'<svg viewBox="0 0 {largeur} {haut * 2 + rang * len(durees)}" role="img" style="width:100%;height:auto;font-size:13px" '
         'aria-label="Durée habituelle des cas les plus longs">']
    for indice, (titre, secondes, appels) in enumerate(durees):
        y = haut + rang * indice
        fin = gauche + max((largeur - gauche - droite) * secondes / maximum, 2)
        r = min(4.0, fin - gauche)
        nom = titre if len(titre) <= 44 else titre[:43].rstrip() + "…"
        ia = e(_nombre(appels, "appel à l'IA", "appels à l'IA"))
        o.append(f'<g class="ligne"><title>{e(titre)} : {duree(secondes)}, {ia}</title>'
                 f'<rect class="survol" x="0" y="{y}" width="{largeur}" height="{rang}"/>'
                 f'<text x="{gauche - 12}" y="{y + 16}" text-anchor="end">{e(nom)}</text>'
                 f'<path class="aire-1" d="M{gauche:.1f},{y + 5:.1f} H{fin - r:.1f} Q{fin:.1f},{y + 5:.1f} {fin:.1f},{y + 5 + r:.1f} '
                 f'V{y + 5 + epais - r:.1f} Q{fin:.1f},{y + 5 + epais:.1f} {fin - r:.1f},{y + 5 + epais:.1f} H{gauche:.1f} Z"/>'
                 f'<text class="discret" x="{fin + 8:.1f}" y="{y + 16}">{duree(secondes)}</text></g>')
    return "".join(o) + "</svg>"


def _md(cellule) -> str:
    if isinstance(cellule, Lien):
        return f"[{cellule.texte}]({cellule.adresse})"
    return str(cellule).replace("|", "\\|")


def rendu_markdown(page: list[tuple]) -> str:
    """La page en Markdown : à coller dans un message, ou à relire dans un éditeur."""
    sortie: list[str] = []
    for genre, *contenu in page:
        if genre == "titre":
            sortie += [f"# {contenu[0]}", ""]
        elif genre == "section":
            sortie += [f"## {contenu[0]}", ""]
        elif genre == "feu":
            niveau, libelle, phrase = contenu
            sortie += [f"**{FEUX[niveau][1]} {libelle}.** {phrase}", ""]
        elif genre == "liste":
            sortie += [f"- {element}" for element in contenu[0]] + [""]
        elif genre == "numeros":
            sortie += [f"{rang}. {element}" for rang, element in enumerate(contenu[0], 1)] + [""]
        elif genre == "chiffres":
            sortie += ["| " + " | ".join(libelle for libelle, *_ in contenu[0]) + " |", "|---" * len(contenu[0]) + "|",
                       "| " + " | ".join(str(nombre) for _, nombre, *_ in contenu[0]) + " |", ""]
        elif genre == "sous-section":
            sortie += [f"### {contenu[0]}", ""]
        elif genre in GRAPHIQUES:  # un graphique de la page HTML : ici, ses chiffres en tableau
            entetes, rangees = chiffres_de(genre, contenu[0])
            sortie += ["| " + " | ".join(entetes) + " |", "|---" * len(entetes) + "|"]
            sortie += ["| " + " | ".join(_md(cellule) for cellule in rangee) + " |" for rangee in rangees] + [""]
        elif genre == "tableau":
            entetes, rangees = contenu
            sortie += ["| " + " | ".join(entetes) + " |", "|---" * len(entetes) + "|"]
            sortie += ["| " + " | ".join(_md(cellule) for cellule in rangee) + " |" for rangee in rangees] + [""]
        else:  # meta, note
            sortie += [contenu[0], ""]
    return "\n".join(sortie).rstrip() + "\n"


COURT = 24  # caractères : en dessous, les cellules d'une rangée tiennent sur une ligne du message


def rendu_texte(page: list[tuple]) -> str:
    """Le point en message à coller dans un mail ou une messagerie : aucun signe de mise en forme, aucun lien vers un
    fichier de cet ordinateur. La notice « Comment lire cette page » reste dans la page."""
    sortie: list[str] = []
    for position, (genre, *contenu) in enumerate(page):
        if genre == "section":
            if contenu[0] == "Comment lire cette page":
                break
            sortie += ["", contenu[0].upper()]
        elif genre == "sous-section":
            sortie += ([] if page[position - 1][0] == "section" else [""]) + [contenu[0]]
        elif genre == "feu":
            niveau, libelle, phrase = contenu
            sortie.append(f"{FEUX[niveau][1]} {libelle}. {phrase}")
        elif genre == "liste":
            sortie += [f"- {element}" for element in contenu[0]]
        elif genre == "numeros":
            sortie += [f"{rang}. {element}" for rang, element in enumerate(contenu[0], 1)]
        elif genre == "chiffres":
            sortie.append(" · ".join(f"{libelle} : {nombre}" for libelle, nombre, *_ in contenu[0]))
        elif genre == "jours":
            sortie += [f"- {jour:%d/%m} : " + ", ".join((
                _nombre(reussis + echecs + bloques, "cas joué", "cas joués"), _nombre(reussis, "réussi", "réussis"),
                _nombre(echecs, "échec", "échecs"), _nombre(bloques, "bloqué", "bloqués")))
                for jour, reussis, echecs, bloques in contenu[0]]
        elif genre == "passages":
            sortie += [f"- {titre} : {' '.join(PASSAGE[statut][2] for statut, _ in passages)} "
                       f"({_nombre(nombre, 'changement de verdict', 'changements de verdict')})" for titre, passages, nombre in contenu[0]]
        elif genre == "durees":
            sortie += [f"- {titre} : {duree(secondes)}, " + _nombre(appels, "appel à l'IA", "appels à l'IA")
                       for titre, secondes, appels in contenu[0]]
        elif genre == "tableau":
            entetes, rangees = contenu
            for rangee in rangees:
                cellules = [(entete, str(cellule)) for entete, cellule in zip(entetes[1:], rangee[1:])
                            if cellule and not isinstance(cellule, Lien)]
                if all(len(valeur) <= COURT for _, valeur in cellules):  # un tableau de chiffres : une ligne par rangée
                    sortie.append(" · ".join([f"- {rangee[0]}"] + [f"{entete} : {valeur}" for entete, valeur in cellules]))
                else:  # un tableau de cas : une fiche par cas
                    sortie += [f"- {rangee[0]}"] + [f"  {entete} : {valeur}" for entete, valeur in cellules]
        else:  # titre, meta, note
            sortie.append(contenu[0])
    return "\n".join(sortie).strip() + "\n"


_STYLE = STYLE_RAPPORT + """
.defile{overflow-x:auto}
.barre{display:flex;gap:2px;height:14px;margin:.9rem 0 0}
.barre span{border-radius:4px;min-width:6px}
.carte{border-left-width:5px}
.c-OK{border-left-color:var(--ok)}.c-KO{border-left-color:var(--ko)}.c-reserves{border-left-color:var(--reserves)}.c-neutre{border-left-color:var(--discret)}
.barre .OK{background:var(--plein-ok)}.barre .KO{background:var(--plein-ko)}.barre .reserves{background:var(--plein-reserves)}
h3{font-size:1rem;margin:1.2rem 0 .3rem}.defile svg{min-width:640px}summary{cursor:pointer;color:var(--discret);font-size:.9rem}
@media print{body{margin:0}a{color:inherit;text-decoration:none}}
"""


# La légende des colonnes : l'état est dit par un signe et un mot, jamais par la couleur seule
_LEGENDE = '<p class="legende">' + "".join(
    f'<span><i class="l-{classe}"></i>{PASSAGE[statut][2]} {PASSAGE[statut][0]}</span>'
    for statut, classe in (("PASS", "ok"), ("FAIL", "ko"), ("BLOQUE", "reserves"))) + "</p>"


def _html(cellule) -> str:
    if isinstance(cellule, Lien):
        return f'<a href="{html.escape(cellule.adresse)}">{html.escape(cellule.texte, quote=False)}</a>'
    return html.escape(str(cellule), quote=False)


def rendu_html(page: list[tuple]) -> str:
    """La page en HTML, autonome : rien à charger, elle s'ouvre, s'imprime et s'envoie telle quelle."""
    e = _html
    corps: list[str] = []
    titre = ""
    for genre, *contenu in page:
        if genre == "titre":
            titre = contenu[0]
            corps.append(f"<h1>{e(titre)}</h1>")
        elif genre == "meta":
            corps.append(f'<p class="meta">{e(contenu[0])}</p>')
        elif genre == "section":
            corps.append(f"<h2>{e(contenu[0])}</h2>")
        elif genre == "feu":
            niveau, libelle, phrase = contenu
            corps.append(f'<p><span class="verdict {FEUX[niveau][2]}">{e(libelle)}</span> {e(phrase)}</p>')
        elif genre == "liste":
            corps.append("<ul>" + "".join(f"<li>{e(element)}</li>" for element in contenu[0]) + "</ul>")
        elif genre == "numeros":
            corps.append("<ol>" + "".join(f"<li>{e(element)}</li>" for element in contenu[0]) + "</ol>")
        elif genre == "chiffres":
            cartes = "".join(f'<div class="carte c-{classe}"><b>{nombre}</b>{e(libelle)}</div>'
                             for libelle, nombre, classe, _ in contenu[0])
            segments = "".join(f'<span class="{classe}" style="flex:{nombre}" title="{e(libelle)} : {nombre}"></span>'
                               for libelle, nombre, classe, _ in contenu[0] if nombre)
            resume = ", ".join(lettres for *_, lettres in contenu[0])
            corps.append(f'<div class="indicateurs">{cartes}</div>'
                         f'<div class="barre" role="img" aria-label="{html.escape(resume)}">{segments}</div>')
        elif genre == "sous-section":
            corps.append(f"<h3>{e(contenu[0])}</h3>")
        elif genre == "passages":  # un carré par passage, à la place des signes de la page Markdown
            entetes, _ = chiffres_de(genre, contenu[0])
            rangees = "".join(
                f"<tr><td>{e(titre)}</td><td><span class=\"passages\">"
                + "".join(carre(statut, f"{quand:%d/%m à %H:%M}" if quand else "date inconnue") for statut, quand in passages)
                + f"</span></td><td>{nombre}</td></tr>" for titre, passages, nombre in contenu[0])
            corps.append('<div class="defile"><table><tr>' + "".join(f"<th>{e(entete)}</th>" for entete in entetes) + "</tr>"
                         + rangees + "</table></div>")
        elif genre in GRAPHIQUES:  # le dessin, puis ses chiffres en tableau, repliés
            entetes, rangees = chiffres_de(genre, contenu[0])
            dessin = _LEGENDE + colonnes(contenu[0]) if genre == "jours" else barres(contenu[0])
            dessin = dessin.replace("<svg ", '<div class="defile"><svg ', 1) + "</div>"
            corps.append(dessin + '<details><summary>Voir les chiffres</summary><div class="defile"><table><tr>'
                         + "".join(f"<th>{e(entete)}</th>" for entete in entetes) + "</tr>"
                         + "".join("<tr>" + "".join(f"<td>{e(cellule)}</td>" for cellule in rangee) + "</tr>"
                                   for rangee in rangees) + "</table></div></details>")
        elif genre == "tableau":
            entetes, rangees = contenu
            corps.append('<div class="defile"><table><tr>' + "".join(f"<th>{e(entete)}</th>" for entete in entetes) + "</tr>"
                         + "".join("<tr>" + "".join(f"<td>{e(cellule)}</td>" for cellule in rangee) + "</tr>"
                                   for rangee in rangees) + "</table></div>")
        else:  # note
            corps.append(f"<p>{e(contenu[0])}</p>")
    return (f'<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">{META_SECURITE}'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{e(titre)}</title><style>{_STYLE}</style></head><body>\n" + "\n".join(corps) + "\n</body></html>\n")


# --- La commande ---------------------------------------------------------------------------------


def cas_du_dossier(dossier: Path) -> list[TestCase]:
    """Les cas d'un dossier, sous-dossiers compris : fichiers Markdown, puis scénarios des fichiers Gherkin."""
    trouves: list[TestCase] = []
    for chemin in sorted(dossier.rglob("*.md")):
        try:
            trouves.append(parse_test_case(chemin.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
        except ValueError as exc:
            if str(exc).startswith("Priorité inconnue"):  # un vrai cas, mal noté : la décision en dépend, on le dit
                raise ValueError(f"{chemin.name} : {exc}") from None
            continue  # ni titre ni adresse : ce fichier n'est pas un cas de test
    for chemin in sorted(dossier.rglob("*.feature")):
        try:
            trouves += feature_cases(chemin.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return list({cle(cas.title): cas for cas in reversed(trouves)}.values())[::-1]  # un titre en double : le premier


def chemin_des_rapports(rapports: Path, sortie: Path) -> str:
    """Le dossier des rapports vu depuis une page : vide si elle y est rangée, sinon « ../rapports/ »."""
    try:
        relatif = Path(os.path.relpath(Path(rapports).resolve(), Path(sortie).resolve().parent)).as_posix()
        return "" if relatif == "." else f"{relatif}/"
    except ValueError:  # sous Windows, un autre lecteur : pas de chemin relatif
        return Path(rapports).resolve().as_uri() + "/"


def ecrire(bilan: Synthese, sortie: Path, *, rapports: Path, titre: str = "") -> tuple[Path, Path, Path]:
    """Écrit la page HTML et, à côté, sa version Markdown et le message à envoyer. Renvoie les trois chemins.

    Les liens de la page mènent aux rapports depuis l'endroit où elle est rangée."""
    page = blocs(bilan, titre=titre, liens=chemin_des_rapports(rapports, sortie))
    texte, message = sortie.with_suffix(".md"), sortie.with_suffix(".txt")
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(rendu_html(page), encoding="utf-8")
    texte.write_text(rendu_markdown(page), encoding="utf-8")
    message.write_text(rendu_texte(page), encoding="utf-8")
    return sortie, texte, message


def resume(bilan: Synthese, titre: str = "") -> list[str]:
    """La synthèse en quelques lignes, pour le terminal."""
    libelle, signe, _ = FEUX[bilan.niveau]
    return ["Point de recette" + (f" : {titre}" if titre else ""),
            f"{periode(bilan)}, {_compte(len(bilan.lignes), ('cas', 'cas'))}",
            f"{signe} {libelle}. {bilan.phrase}",
            *(f"  - {reserve}" for reserve in bilan.reserves),
            " · ".join(f"{nom} : {nombre}" for nom, nombre, *_ in chiffres(bilan))]


def _dire(texte: str) -> None:
    """print, même quand la sortie n'est pas en UTF-8 (redirigée vers un fichier, sous Windows)."""
    try:
        print(texte)
    except UnicodeEncodeError:
        codage = sys.stdout.encoding or "ascii"
        print(texte.encode(codage, "replace").decode(codage))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agent.synthese",
        description="Synthèse d'une campagne pour le chef de projet : un feu vert, orange ou rouge, et ce qu'il reste à traiter.",
    )
    parser.add_argument("--cas", help="dossier des cas du périmètre : ceux qui n'ont pas été joués apparaissent, les autres "
                                      "cas sont ignorés (par défaut : tous les cas joués sur la période)")
    parser.add_argument("--depuis", help="premier jour de la période (AAAA-MM-JJ ; par défaut : le dernier jour de tests)")
    parser.add_argument("--jusqua", help="dernier jour de la période, inclus (AAAA-MM-JJ)")
    parser.add_argument("--titre", default="", help="nom de la recette, repris en tête de page : \"Boutique v1.2\"")
    parser.add_argument("--rapports", default=str(RAPPORTS), help="dossier des rapports (rapports par défaut)")
    parser.add_argument("--sortie", help=f"fichier de la page ({SORTIE} dans le dossier des rapports par défaut)")
    parser.add_argument("--pdf", action="store_true", help="écrire aussi le point pour le PO en PDF, à joindre à un mail")
    args = parser.parse_args(argv)

    rapports = Path(args.rapports)
    try:
        depuis, jusqua = _jour(args.depuis, "--depuis"), _jour(args.jusqua, "--jusqua")
        if depuis and jusqua and depuis > jusqua:
            raise ValueError("la date de --depuis doit précéder celle de --jusqua.")
        prevus = cas_du_dossier(Path(args.cas)) if args.cas else None
        if args.cas and not prevus:
            raise ValueError(f"aucun cas de test dans {args.cas}.")
    except ValueError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 3

    bilan = synthetiser(lire_executions(rapports, code_obligatoire=False), depuis=depuis, jusqua=jusqua, prevus=prevus)
    if bilan.niveau == AUCUN:
        print(f"Erreur : {bilan.phrase} Lance d'abord des cas de test, ou élargis la période avec --depuis.", file=sys.stderr)
        return 3
    from . import point_po  # ici : point_po.py se sert de ce module

    try:
        page, texte, message = ecrire(bilan, Path(args.sortie) if args.sortie else rapports / SORTIE, rapports=rapports,
                                      titre=args.titre.strip())
        # Le point pour le PO, à côté de la page complète : la décision, les chiffres, la tendance et les captures
        po = point_po.ecrire(bilan, page.with_name(point_po.SORTIE), rapports=rapports, titre=args.titre.strip(), complete=page.name)
    except OSError as exc:
        print(f"Erreur : impossible d'écrire la page ({exc}).", file=sys.stderr)
        return 3
    _dire("\n".join(resume(bilan, args.titre.strip())))
    _dire(f"\nPage  : {page}\nTexte : {texte}\nMessage : {message}\nPoint pour le PO : {po}")
    if args.pdf:
        try:
            _dire(f"PDF à joindre : {point_po.pdf(po, po.with_name(point_po.PDF))}")
        except Exception as exc:  # navigateur absent ou impression impossible : la page, elle, est écrite
            ligne = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
            print(f"Erreur : le PDF n'a pas pu être écrit ({ligne}).", file=sys.stderr)
            return 3
    return CODES[bilan.niveau]


if __name__ == "__main__":
    sys.exit(main())
