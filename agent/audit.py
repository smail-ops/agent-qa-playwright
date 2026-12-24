"""Audit d'un site : performance, API, accessibilité, chaos, et comparaison avec l'audit précédent.

Alfred visite quelques pages du site et répond à cinq questions, au choix :

- front : les pages s'affichent-elles vite, sur ordinateur et sur un téléphone en réseau lent ?
- back : les lectures d'API de ces pages répondent-elles vite et régulièrement ?
- accessibilite : contrastes, textes d'images, étiquettes, clavier (une partie des critères du RGAA) ;
- chaos : que voit l'utilisateur quand une API tombe ? (coupures simulées dans le navigateur de test) ;
- visuel : l'aspect des pages a-t-il changé depuis l'audit précédent ?

Aucune IA : zéro token, des règles fixes. Dès le deuxième audit d'un site, le rapport dit ce qui a
été corrigé, ce qui est nouveau, ce qui est plus lent ou plus rapide.

Depuis l'interface d'Alfred : bouton « Audit d'un site ». En ligne de commande :

    python -m agent.audit http://localhost:8000
    python -m agent.audit https://site-de-recette --pages /,/produits --controles front,accessibilite
    python -m agent.audit https://site-de-recette --reference 20261222-101500
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import platform
import re
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

from . import controles as c
from .smoke import META_SECURITE, STYLE_RAPPORT, ArretDemande, evaluer_page, lancer_navigateur
from .tension import _chemin, meme_site, secondes

DOSSIER_AUDIT = Path("rapports") / "audit"
CONTROLES = {
    "front": "Performance des pages",
    "back": "Performance des API",
    "accessibilite": "Accessibilité",
    "chaos": "Résistance aux pannes",
    "visuel": "Aspect des pages",
}
CHARGEMENTS = 3         # chargements par page et par profil : la médiane efface les hasards du réseau
MAX_PAGES = 15
PAGES_CHAOS = 3
GRAVITES = ("Bloquante", "Majeure", "Mineure")
ACCORDS = {"Bloquante": ("bloquant", "bloquants"), "Majeure": ("majeur", "majeurs"), "Mineure": ("mineur", "mineurs")}
_ID = re.compile(r"\d{8}-\d{6}b*")


class Etat:
    """Ce que l'interface lit pendant l'audit."""

    def __init__(self):
        self.etape = "Repérage des pages"
        self.fait, self.total = 0, 0
        self.pages: list[dict] = []  # {page, problemes} des pages terminées


# ---------------------------------------------------------------------------------------
# Audits précédents
# ---------------------------------------------------------------------------------------

def lister_audits(dossier: Path, limite: int = 30) -> list[dict]:
    """Les audits enregistrés, du plus récent au plus ancien."""
    audits = []
    for chemin in sorted(Path(dossier).glob("*/resultats.json"), key=lambda p: p.parent.name, reverse=True):
        try:
            donnees = json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(donnees, dict) and donnees.get("type") == "audit":
            audits.append({"id": chemin.parent.name, "date": donnees["date"], "url": donnees["url"],
                           "verdict": donnees["bilan"]["verdict"], "pages": len(donnees["pages"])})
        if len(audits) >= limite:
            break
    return audits


def trouver_reference(dossier: Path, url: str, reference: str | None) -> dict | None:
    """L'audit demandé, ou le dernier du même site. « aucune » pour ne rien comparer."""
    if reference == "aucune":
        return None
    dossier = Path(dossier)
    if reference:
        if not _ID.fullmatch(reference) or not (dossier / reference / "resultats.json").is_file():
            raise ValueError(f"Audit de référence introuvable : {reference}.")
        choisi = reference
    else:
        hote = urlsplit(url).netloc
        choisi = next((a["id"] for a in lister_audits(dossier) if urlsplit(a["url"]).netloc == hote), None)
        if choisi is None:
            return None
    donnees = json.loads((dossier / choisi / "resultats.json").read_text(encoding="utf-8"))
    return {**donnees, "id": choisi, "dossier": dossier / choisi}


# ---------------------------------------------------------------------------------------
# Audit d'une page
# ---------------------------------------------------------------------------------------

def _probleme(controle: str, page: str, **champs) -> dict:
    return {"controle": controle, "page": page, "cle": f"{controle}|{page}|{champs['regle']}", **champs}


class Audit:
    def __init__(self, navigateur, url: str, controles: list[str], options: dict, identifiants: str | None, dossier: Path,
                 etat: Etat, journal, arret):
        self.navigateur, self.url, self.controles = navigateur, url, controles
        self.options, self.identifiants, self.dossier = options, identifiants, dossier
        self.etat, self.journal, self.arret = etat, journal, arret
        self.apis: dict[str, dict] = {}
        self.ecritures = 0
        self.chaos_faits = 0

    def _etape(self, texte: str) -> None:
        if self.arret is not None and self.arret.is_set():
            raise ArretDemande("Audit arrêté à votre demande.")
        self.etat.etape = texte
        self.etat.fait += 1

    def etapes_par_page(self) -> int:
        ordinateur = CHARGEMENTS if "front" in self.controles else 2 if "visuel" in self.controles else 1
        return ordinateur + (CHARGEMENTS if "front" in self.controles else 0) + ("accessibilite" in self.controles)

    def page(self, adresse: str, numero: int) -> dict:
        nom = _chemin(adresse)
        fiche = {"page": nom, "url": adresse, "problemes": [], "front": {}, "a11y": None, "chaos": [], "capture": None,
                 "masque": [], "titre": ""}
        series, captures = [], []
        ordinateur = self.etapes_par_page() - ("accessibilite" in self.controles) - (CHARGEMENTS if "front" in self.controles else 0)
        for essai in range(ordinateur):
            self._etape(f"{nom} : chargement sur ordinateur ({essai + 1} sur {ordinateur})")
            visite = c.Chargement(self.navigateur, adresse, "ordinateur", self.options)
            try:
                if essai == 0:
                    if not self._controle_de_base(fiche, visite):
                        self.etat.fait += self.etapes_par_page() - 1
                        return fiche
                elif not visite.ok:
                    continue
                series.append(visite.mesures())
                if "visuel" in self.controles and len(captures) < 2:
                    captures.append(c.capturer(visite.page))
                if essai == 0:
                    fiche["_texte"] = visite.page.evaluate(c._TEXTE)
                    fiche["_js"] = list(visite.erreurs_js)
                    if "back" in self.controles:
                        self._relever_api(visite, adresse)
                    fiche["_appels"] = bool(c.lectures(visite.appels, adresse)[0]) or bool(c.lectures(visite.appels, adresse)[1])
                    if "accessibilite" in self.controles:
                        self._etape(f"{nom} : accessibilité et parcours au clavier")
                        fiche["a11y"] = c.controler_accessibilite(visite.page)
                        fiche["problemes"] += [_probleme("accessibilite", nom, **p) for p in c.problemes_a11y(fiche["a11y"])]
            finally:
                visite.fermer()
        if captures:
            self.dossier.joinpath("captures").mkdir(parents=True, exist_ok=True)
            fichier = f"{numero:02d}_{re.sub(r'[^A-Za-z0-9_-]+', '_', nom.strip('/')) or 'accueil'}"[:60] + ".png"
            self.dossier.joinpath("captures", fichier).write_bytes(captures[0])
            fiche["capture"] = fichier
            if len(captures) == 2:  # ce qui bouge entre deux visites ne dira rien sur un changement de version
                vierge = self.navigateur.new_page()
                try:
                    fiche["masque"] = c.comparer_images(vierge, *captures)["changes"]
                finally:
                    vierge.close()
        if "front" in self.controles:
            mobiles = []
            for essai in range(CHARGEMENTS):
                self._etape(f"{nom} : chargement sur mobile, réseau lent ({essai + 1} sur {CHARGEMENTS})")
                visite = c.Chargement(self.navigateur, adresse, "mobile", self.options)
                try:
                    if visite.ok:
                        mobiles.append(visite.mesures())
                finally:
                    visite.fermer()
            for profil, mesures in (("ordinateur", series), ("mobile", mobiles)):
                if mesures:
                    mediane = c.mediane_mesures(mesures)
                    mediane["note"] = c.note_page(mediane)
                    fiche["front"][profil] = mediane
                    fiche["problemes"] += [_probleme("front", nom, **p) for p in c.problemes_front(profil, mediane)]
        if "chaos" in self.controles and fiche.get("_appels") and self.chaos_faits < PAGES_CHAOS:
            self.chaos_faits += 1
            self._etape(f"{nom} : pannes d'API simulées")
            fiche["chaos"] = c.tester_chaos(self.navigateur, adresse, self.options, fiche["_texte"], fiche["_js"],
                                            capture=lambda page, scenario: self._photo_chaos(page, numero, scenario))
            for essai in fiche["chaos"]:
                if essai["gravite"]:
                    fiche["problemes"].append(_probleme(
                        "chaos", nom, regle=essai["scenario"], gravite=essai["gravite"], capture=essai["capture"],
                        constat=f"{c.SCENARIOS[essai['scenario']]} : {essai['phrase'][0].lower()}{essai['phrase'][1:]}",
                        attendu="Un message clair, et le reste de la page utilisable." if essai["scenario"] != "lenteur"
                        else "Un signe de chargement visible."))
        return fiche

    def _controle_de_base(self, fiche: dict, visite) -> bool:
        """La page répond-elle, sans erreur ? Mêmes règles que le smoke test."""
        anomalies, _, _ = evaluer_page({"statut": visite.statut, "erreur": visite.erreur, "erreurs_js": visite.erreurs_js,
                                        "ressources_en_echec": visite.echecs, "erreurs_console": [], "temps_ms": 0},
                                       urlsplit(self.url).netloc, True)
        for a in anomalies:
            regle = re.sub(r"\d+", "", a["constat"])[:80]
            fiche["problemes"].append(_probleme("base", fiche["page"], regle=regle, **a))
        if visite.ok:
            fiche["titre"] = visite.page.title()
        return visite.ok

    def _relever_api(self, visite, adresse: str) -> None:
        lectures, ecritures = c.lectures(visite.appels, adresse)
        self.ecritures += ecritures
        page = {"url": adresse, "entetes": {}, "type": "Page"}
        for appel in [page, *lectures]:
            nom = c.nom_api(appel["url"])
            if nom not in self.apis:
                self.apis[nom] = {**appel, "cookies": visite.contexte.cookies(appel["url"]), "page": _chemin(adresse)}

    def _photo_chaos(self, page, numero: int, scenario: str) -> str | None:
        try:
            self.dossier.joinpath("captures").mkdir(parents=True, exist_ok=True)
            nom = f"chaos_{numero:02d}_{scenario}.jpg"
            page.screenshot(path=str(self.dossier / "captures" / nom), type="jpeg", quality=60)
            return nom
        except Exception:  # une capture manquée ne doit pas faire échouer l'audit
            return None

    def back(self) -> tuple[list[dict], list[dict]]:
        # Les API d'abord : le temps d'une page HTML est déjà visible dans la performance des pages
        choisis = sorted(self.apis.values(), key=lambda a: a.get("type") == "Page")[:c.MAX_API]
        self.etat.total += len(choisis)
        mesures, problemes = [], []
        for appel in choisis:
            self._etape(f"{c.nom_api(appel['url'])} : {c.REPETITIONS_API} lectures")
            mesure = c.mesurer_api(appel, self.identifiants, appel["cookies"], arret=self.arret)
            mesure["page"] = appel["page"]
            mesures.append(mesure)
            if probleme := c.probleme_api(mesure):
                problemes.append(_probleme("back", appel["page"], regle=f"{mesure['nom']}|{mesure['etat']}", **probleme))
        return sorted(mesures, key=lambda m: -(m["p95"] or 0)), problemes


# ---------------------------------------------------------------------------------------
# Comparaison avec un audit précédent
# ---------------------------------------------------------------------------------------

def _ecart(avant, apres, minimum: float, seuil: float = 0.2) -> int | None:
    """L'évolution en %, ou None si elle est trop petite pour être sûre."""
    if avant is None or apres is None or abs(apres - avant) < minimum or abs(apres - avant) < seuil * max(avant, 1):
        return None
    return round(100 * (apres - avant) / max(avant, 1))


def comparer(actuel: dict, reference: dict, navigateur=None, dossier: Path | None = None) -> dict:
    """Ce qui a changé entre deux audits : seulement sur les pages et les contrôles présents des deux côtés."""
    avant_pages = {p["page"]: p for p in reference["pages"]}
    apres_pages = {p["page"]: p for p in actuel["pages"]}
    communes = [p for p in apres_pages if p in avant_pages]
    controles = {"base", *actuel["controles"]} & {"base", *reference["controles"]}

    def problemes(audit):
        return {p["cle"]: p for p in audit["problemes"] if p["controle"] in controles and p["page"] in communes}
    avant, apres = problemes(reference), problemes(actuel)
    # Un chaos ou une API non rejoués cette fois ne sont pas « corrigés »
    rejoues = {("chaos", p["page"]) for p in actuel["pages"] if p["chaos"]}
    apis_apres = {m["nom"] for m in actuel["apis"]}
    corriges = [p for cle, p in avant.items() if cle not in apres
                and not (p["controle"] == "chaos" and ("chaos", p["page"]) not in rejoues)
                and not (p["controle"] == "back" and (p["regle"].split("|")[0] not in apis_apres
                                                      or any(q["controle"] == "back" and q["regle"].split("|")[0] == p["regle"].split("|")[0]
                                                             for q in apres.values())))]
    nouveaux = [p for cle, p in apres.items() if cle not in avant]
    evolutions = []
    for cle, p in apres.items():
        if cle in avant and p.get("nombre") and avant[cle].get("nombre") and p["nombre"] != avant[cle]["nombre"]:
            evolutions.append({"page": p["page"], "constat": c.REGLES_A11Y[p["regle"]][2], "avant": avant[cle]["nombre"], "apres": p["nombre"]})

    vitesses = []
    if "front" in controles:
        for page in communes:
            for profil in c.PROFILS:
                a, b = avant_pages[page]["front"].get(profil), apres_pages[page]["front"].get(profil)
                if not a or not b:
                    continue
                mesure = "lcp" if a.get("lcp") is not None and b.get("lcp") is not None else "fcp"
                pct = _ecart(a.get(mesure), b.get(mesure), 200)
                if pct is not None:
                    vitesses.append({"type": "page", "nom": page, "profil": profil, "avant": a[mesure], "apres": b[mesure], "pct": pct})
                if profil == "ordinateur" and (pct := _ecart(a.get("poids"), b.get("poids"), 100_000)) is not None:
                    vitesses.append({"type": "poids", "nom": page, "profil": profil, "avant": a["poids"], "apres": b["poids"], "pct": pct})
    if "back" in controles:
        api_avant = {m["nom"]: m for m in reference["apis"]}
        for m in actuel["apis"]:
            if m["nom"] in api_avant and (pct := _ecart(api_avant[m["nom"]]["mediane"], m["mediane"], 50, 0.3)) is not None:
                vitesses.append({"type": "api", "nom": m["nom"], "profil": None, "avant": api_avant[m["nom"]]["mediane"], "apres": m["mediane"], "pct": pct})

    visuel, remarques = [], []
    if "visuel" in controles and navigateur is not None:
        if reference.get("poste") != actuel.get("poste"):
            remarques.append("Aspect des pages non comparé : l'audit précédent vient d'un autre ordinateur ou d'un autre navigateur, "
                             "qui ne dessine pas les textes exactement pareil.")
        else:
            vierge = navigateur.new_page()
            try:
                for page in communes:
                    a, b = avant_pages[page], apres_pages[page]
                    try:
                        images = (reference["dossier"] / "captures" / a["capture"]).read_bytes(), (dossier / "captures" / b["capture"]).read_bytes()
                    except (OSError, TypeError):
                        continue
                    masque = sorted(set(a["masque"]) | set(b["masque"]))
                    r = c.comparer_images(vierge, *images, masque)
                    if len(masque) > 0.3 * r["total"]:
                        remarques.append(f"Aspect de {page} non comparé : trop de zones changent à chaque visite.")
                    elif len(r["changes"]) >= 2:
                        visuel.append({"page": page, "part": round(100 * len(r["changes"]) / r["total"], 1), "avant": r["avant"], "apres": r["apres"]})
            finally:
                vierge.close()

    pires = [v for v in vitesses if v["pct"] > 0]
    mieux = [v for v in vitesses if v["pct"] < 0]
    graves = [p for p in nouveaux if p["gravite"] != "Mineure"]
    if not (corriges or nouveaux or vitesses or visuel or evolutions):
        tendance = "Stable"
    elif (graves or pires) and not (corriges or mieux):
        tendance = "Moins bien"
    elif (corriges or mieux) and not (nouveaux or pires):
        tendance = "Mieux"
    elif not (corriges or mieux or nouveaux or pires):
        tendance = "Stable"
    else:
        tendance = "Mitigé"
    resultat = {
        "reference": {"id": reference["id"], "date": reference["date"], "url": reference["url"]}, "tendance": tendance,
        "corriges": corriges, "nouveaux": nouveaux, "evolutions": evolutions, "vitesses": sorted(vitesses, key=lambda v: -abs(v["pct"])),
        "visuel": visuel, "remarques": remarques,
        "pages_nouvelles": [p for p in apres_pages if p not in avant_pages],
        "pages_absentes": [p for p in avant_pages if p not in apres_pages],
    }
    resultat["phrase"] = _phrase_comparaison(resultat)
    return resultat


def _bas(texte: str) -> str:
    """Minuscule en début de mot seulement : « API » reste « API »."""
    return texte[0].lower() + texte[1:]


def _pluriel(n: int, un: str, plusieurs: str) -> str:
    return f"{n} {un if n < 2 else plusieurs}"


def _date(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d/%m à %Hh%M")


def phrase_vitesse(v: dict) -> str:
    sens = {"page": ("plus lente", "plus rapide"), "poids": ("plus lourde", "plus légère"), "api": ("plus lente", "plus rapide")}[v["type"]]
    sujet = f"l'API {v['nom']}" if v["type"] == "api" else f"la page {v['nom']}"
    ou = " sur mobile" if v["profil"] == "mobile" else ""
    lire = c.octets if v["type"] == "poids" else secondes
    fois = v["apres"] / max(v["avant"], 1)
    combien = f"{fois:.1f} fois".replace(".0 fois", " fois").replace(".", ",") if fois >= 2 else f"{abs(v['pct'])} %"
    return f"{sujet} est {combien} {sens[v['pct'] < 0]}{ou} ({lire(v['avant'])} avant, {lire(v['apres'])} maintenant)"


def _phrase_comparaison(r: dict) -> str:
    morceaux = []
    if r["corriges"]:
        morceaux.append(_pluriel(len(r["corriges"]), "problème corrigé", "problèmes corrigés"))
    if r["nouveaux"]:
        morceaux.append(_pluriel(len(r["nouveaux"]), "nouveau problème", "nouveaux problèmes"))
    texte = f"Depuis l'audit du {_date(r['reference']['date'])} : " + (", ".join(morceaux) if morceaux else "aucun problème nouveau ni corrigé") + "."
    if r["vitesses"]:
        premiere = phrase_vitesse(r["vitesses"][0])
        texte += f" {premiere[0].upper()}{premiere[1:]}."
    if r["visuel"]:
        texte += " " + _pluriel(len(r["visuel"]), "page a changé d'aspect", "pages ont changé d'aspect") + "."
    return texte


# ---------------------------------------------------------------------------------------
# Bilan
# ---------------------------------------------------------------------------------------

def noter_controles(controles: list[str], pages: list[dict], apis: list[dict], problemes: list[dict], comparaison: dict | None) -> list[dict]:
    """Le bulletin : une note et une phrase par contrôle."""
    bulletin = []
    par_controle = {nom: [p for p in problemes if p["controle"] == nom] for nom in ("base", *CONTROLES)}

    def note(liste):
        gravites = {p["gravite"] for p in liste}
        return "Mauvais" if gravites & {"Bloquante", "Majeure"} else "À améliorer" if gravites else "Bon"
    if "front" in controles:
        mobiles = [p["front"]["mobile"] for p in pages if p["front"].get("mobile")]
        pires = max((m.get("lcp") or m.get("fcp") or 0 for m in mobiles), default=None)
        phrase = f"Page la plus lente sur mobile : {secondes(pires)}." if pires else "Aucune page mesurée."
        bulletin.append({"controle": "front", "note": note(par_controle["front"]) if mobiles else "Non mesuré", "phrase": phrase})
    if "back" in controles:
        lentes = sum(m["etat"] not in ("Rapide", "Correct") for m in apis)
        phrase = (f"{_pluriel(lentes, 'réponse', 'réponses')} à revoir sur {len(apis)}." if lentes
                  else f"{_pluriel(len(apis), 'réponse mesurée, rapide et régulière', 'réponses mesurées, rapides et régulières')}.")
        bulletin.append({"controle": "back", "note": note(par_controle["back"]) if apis else "Non mesuré", "phrase": phrase if apis else "Rien à mesurer."})
    if "accessibilite" in controles:
        total = sum(p.get("nombre", 1) for p in par_controle["accessibilite"])
        bulletin.append({"controle": "accessibilite", "note": note(par_controle["accessibilite"]) if any(p["a11y"] for p in pages) else "Non mesuré",
                         "phrase": f"{_pluriel(total, 'défaut trouvé', 'défauts trouvés')} par les contrôles automatiques." if total
                         else "Aucun défaut trouvé par les contrôles automatiques."})
    if "chaos" in controles:
        essais = [e for p in pages for e in p["chaos"]]
        rates = sum(e["note"] != "Bon" for e in essais)
        bulletin.append({"controle": "chaos", "note": note(par_controle["chaos"]) if essais else "Non mesuré",
                         "phrase": (f"{_pluriel(rates, 'panne simulée', 'pannes simulées')} sur {len(essais)} mal gérée{'s' if rates > 1 else ''}."
                                    if rates else f"{_pluriel(len(essais), 'panne simulée, bien gérée', 'pannes simulées, bien gérées')}.")
                         if essais else "Les pages visitées n'appellent aucune API au chargement."})
    if "visuel" in controles:
        if comparaison is None:
            bulletin.append({"controle": "visuel", "note": "Enregistré", "phrase": "Captures gardées : elles serviront au prochain audit."})
        elif any("Aspect des pages non comparé" in r for r in comparaison["remarques"]):
            bulletin.append({"controle": "visuel", "note": "Non mesuré", "phrase": "Audit précédent fait sur un autre ordinateur."})
        else:
            n = len(comparaison["visuel"])
            bulletin.append({"controle": "visuel", "note": "À vérifier" if n else "Identique",
                             "phrase": f"{_pluriel(n, 'page a changé', 'pages ont changé')} d'aspect." if n else "Aucune différence visible."})
    return bulletin


def faire_bilan(pages: list[dict], problemes: list[dict]) -> dict:
    nombres = {g: sum(p["gravite"] == g for p in problemes) for g in GRAVITES}
    if not any(p["titre"] or p["front"] or p["a11y"] or p["capture"] for p in pages) and nombres["Bloquante"]:
        verdict = "KO"
    else:
        verdict = "KO" if nombres["Bloquante"] else "OK avec réserves" if any(nombres.values()) else "OK"
    total = sum(nombres.values())
    detail = ", ".join(_pluriel(n, *ACCORDS[g]) for g, n in nombres.items() if n)
    phrase = (f"{_pluriel(total, 'problème', 'problèmes')} sur {_pluriel(len(pages), 'page', 'pages')} ({detail})" if total
              else f"aucun problème sur {_pluriel(len(pages), 'page', 'pages')}")
    return {"verdict": verdict, "phrase": phrase, "problemes": nombres, "total": total}


def synthetiser(bilan: dict, bulletin: list[dict], comparaison: dict | None) -> str:
    texte = []
    if comparaison:
        texte.append(comparaison["phrase"])
    mauvais = [_bas(CONTROLES[b["controle"]]) for b in bulletin if b["note"] == "Mauvais"]
    moyens = [_bas(CONTROLES[b["controle"]]) for b in bulletin if b["note"] == "À améliorer"]
    ralentis = {{"api": "back"}.get(v["type"], "front") for v in comparaison["vitesses"] if v["pct"] > 0} if comparaison else set()
    bons = [_bas(CONTROLES[b["controle"]]) for b in bulletin if b["note"] == "Bon" and b["controle"] not in ralentis]
    for debut, liste in (("À traiter en priorité", mauvais), ("À améliorer", moyens), ("Points forts", bons)):
        if liste:
            texte.append(f"{debut} : {', '.join(liste)}.")
    return " ".join(texte) or f"Verdict : {bilan['phrase']}."


def recommander(problemes: list[dict], pages: list[dict], comparaison: dict | None) -> list[str]:
    recos = []
    if comparaison and [p for p in comparaison["nouveaux"] if p["gravite"] != "Mineure"]:
        recos.append("Commencer par les problèmes nouveaux : ils viennent sans doute de la dernière version.")
    if any(p["controle"] == "base" and p["gravite"] != "Mineure" for p in problemes):
        recos.append("Corriger les pages en erreur avant tout le reste.")
    lourds = sorted({(f["octets"], f["nom"], f["type"]) for p in pages for m in p["front"].values() for f in m["lourds"]
                     if f["octets"] > c.FICHIER_LOURD}, reverse=True)
    if lourds:
        recos.append("Alléger les fichiers les plus lourds : " + ", ".join(f"{nom} ({c.octets(n)})" for n, nom, _ in lourds[:3]) + ".")
    a11y = {}
    for p in problemes:
        if p["controle"] == "accessibilite" and p["gravite"] != "Mineure":
            a11y[p["regle"]] = a11y.get(p["regle"], 0) + p["nombre"]
    if a11y:
        regle = max(a11y, key=a11y.get)
        recos.append(f"Accessibilité : traiter d'abord « {c.REGLES_A11Y[regle][2].lower()} » ({_pluriel(a11y[regle], 'cas', 'cas')}), souvent réglé en un seul endroit du code.")
    if any(p["controle"] == "chaos" and p["gravite"] == "Majeure" for p in problemes):
        recos.append("Prévoir un message simple quand une API ne répond pas, avec un bouton pour réessayer.")
    if any(p["controle"] == "back" for p in problemes):
        recos.append("Regarder avec l'équipe technique les API lentes ou irrégulières.")
    if comparaison and comparaison["visuel"]:
        recos.append("Vérifier avec le PO que les changements d'aspect sont voulus.")
    recos.append("Relancer cet audit après la prochaine livraison : la comparaison sera automatique.")
    return recos


# ---------------------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------------------

_STYLE = STYLE_RAPPORT + """
.note{font-weight:700;white-space:nowrap}.n-Bon,.n-Identique{color:var(--ok)}.n-moyen{color:var(--reserves)}.n-Mauvais{color:var(--ko)}.n-neutre{color:var(--discret)}
.deux{display:grid;grid-template-columns:1fr 1fr;gap:1rem}.deux img{width:100%;border:1px solid var(--trait);border-radius:4px}
.deux figcaption{font-size:.85rem;color:var(--discret)}figure{margin:.5rem 0}
@media(max-width:640px){.deux{grid-template-columns:1fr}table{display:block;overflow-x:auto}}
"""
_SIGNES = {"Bon": "●", "Identique": "●", "Rapide": "●", "Correct": "●", "À améliorer": "▲", "À vérifier": "▲", "Irrégulier": "▲", "Lent": "▲",
           "Mauvais": "■", "En erreur": "■"}


def _note(note: str) -> str:
    signe = _SIGNES.get(note, "○")
    classe = {"●": "n-Bon", "▲": "n-moyen", "■": "n-Mauvais"}.get(signe, "n-neutre")
    return f'<span class="note {classe}">{signe} {html.escape(note)}</span>'


def _image(chemin: Path, type_mime: str = "image/jpeg") -> str | None:
    try:
        return f"data:{type_mime};base64," + base64.b64encode(chemin.read_bytes()).decode("ascii")
    except OSError:
        return None


def ecrire_rapport(dossier: Path, donnees: dict, comparaison: dict | None, recommandations: list[str], limites: list[str]) -> Path:
    e = html.escape
    bilan, pages, apis, problemes = donnees["bilan"], donnees["pages"], donnees["apis"], donnees["problemes"]
    nom = urlsplit(donnees["url"]).netloc.rpartition("@")[2]
    classe = {"KO": "KO", "OK avec réserves": "reserves", "OK": "OK"}[bilan["verdict"]]
    sections: list[tuple[str, str]] = []

    sections.append(("Verdict", f'<p><span class="verdict {classe}">{e(bilan["verdict"])}</span> {e(bilan["phrase"][0].upper() + bilan["phrase"][1:])}.</p>'))
    sections.append(("Synthèse", f"<p>{e(donnees['synthese'])}</p>"))
    sections.append(("Bulletin", "<table><tr><th>Contrôle</th><th>Résultat</th><th>En bref</th></tr>" + "".join(
        f"<tr><td>{e(CONTROLES[b['controle']])}</td><td>{_note(b['note'])}</td><td>{e(b['phrase'])}</td></tr>" for b in donnees["bulletin"]) + "</table>"))

    if comparaison:
        r = comparaison
        morceaux = [f"<p><strong>{e(r['tendance'])}.</strong> {e(r['phrase'])}</p>"]
        if r["reference"]["url"].rstrip("/") != donnees["url"].rstrip("/"):
            morceaux.append(f"<p>Comparé avec : {e(r['reference']['url'])}</p>")
        for titre, liste in (("Corrigés", r["corriges"]), ("Nouveaux", r["nouveaux"])):
            if liste:
                morceaux.append(f"<h3>{titre} ({len(liste)})</h3><ul>" + "".join(
                    f"<li>{e(p['page'])} : {e(p['constat'])}</li>" for p in liste[:15]) + (f"<li>et {len(liste) - 15} autres</li>" if len(liste) > 15 else "") + "</ul>")
        if r["vitesses"]:
            morceaux.append("<h3>Vitesse et poids</h3><ul>" + "".join(
                f"<li>{e(phrase_vitesse(v)[0].upper() + phrase_vitesse(v)[1:])}.</li>" for v in r["vitesses"][:12]) + "</ul>")
        if r["evolutions"]:
            morceaux.append("<h3>Défauts plus ou moins nombreux</h3><ul>" + "".join(
                f"<li>{e(v['page'])} : {e(v['constat'].lower())}, {v['apres']} maintenant contre {v['avant']} avant.</li>" for v in r["evolutions"]) + "</ul>")
        for v in r["visuel"]:
            part = str(v["part"]).replace(".", ",")
            morceaux.append(f"<h3>Aspect de {e(v['page'])} : {part} % de la page a changé</h3><div class=\"deux\">"
                            f'<figure><img src="{v["avant"]}" alt="Avant"><figcaption>Avant</figcaption></figure>'
                            f'<figure><img src="{v["apres"]}" alt="Maintenant, différences en rouge"><figcaption>Maintenant, différences en rouge</figcaption></figure></div>')
        sections.append((f"Depuis l'audit du {_date(r['reference']['date'])}", "".join(morceaux)))

    if problemes:
        rangees = []
        for i, p in enumerate(problemes[:40], start=1):
            preuve = _image(dossier / "captures" / p["capture"]) if p.get("capture") else None
            exemples = "".join(f"<li><code>{e(x['element'] or 'page')}</code> {e(x['extrait'])}</li>" for x in p.get("exemples", []))
            rangees.append(f"<tr><td>{i}</td><td>{e(p['page'])}</td><td class=\"g-{p['gravite']}\">{e(p['gravite'])}</td><td>{e(p['constat'])}"
                           + (f"<details><summary>Où</summary><ul>{exemples}</ul></details>" if exemples else "")
                           + (f'<br><img class="preuve" src="{preuve}" alt="Capture pendant la panne simulée">' if preuve else "")
                           + f"</td><td>{e(p['attendu'])}</td></tr>")
        suite = f"<p>{len(problemes) - 40} autres problèmes, moins graves, sont dans resultats.json.</p>" if len(problemes) > 40 else ""
        sections.append(("Problèmes trouvés", "<table><tr><th>N°</th><th>Page</th><th>Gravité</th><th>Constat</th><th>Attendu</th></tr>"
                         + "".join(rangees) + "</table>" + suite))
    else:
        sections.append(("Problèmes trouvés", "<p>Aucun problème trouvé sur les pages visitées.</p>"))

    if any(p["front"] for p in pages):
        rangees = []
        for p in pages:
            for profil, m in p["front"].items():
                principal = m["lcp"] if m.get("lcp") is not None else m.get("fcp")
                rangees.append(f"<tr><td>{e(p['page'])}</td><td>{e(c.PROFILS[profil]['libelle'].capitalize())}</td><td>{_note(m['note'])}</td><td>{secondes(principal)}</td>"
                               f"<td>{str(m['cls']).replace('.', ',')}</td><td>{secondes(m['blocage'])}</td><td>{secondes(m['ttfb'])}</td><td>{c.octets(m['poids'])}</td></tr>")
        sections.append(("Performance des pages", "<table><tr><th>Page</th><th>Appareil</th><th>Note</th><th>Contenu principal affiché en</th><th>Stabilité (0 = parfait)</th>"
                         "<th>Page figée</th><th>Réponse du serveur</th><th>Poids</th></tr>" + "".join(rangees) + "</table>"))
    if apis:
        sections.append(("Performance des API", "<table><tr><th>Adresse</th><th>Type</th><th>État</th><th>En général</th><th>95 % des demandes en moins de</th><th>Échecs</th></tr>" + "".join(
            f"<tr><td>{e(m['nom'])}</td><td>{e(m['type'])}</td><td>{_note(m['etat'])}</td><td>{secondes(m['mediane'])}</td><td>{secondes(m['p95'])}</td><td>{m['erreurs']}</td></tr>"
            for m in apis) + "</table>"))
    essais = [(p["page"], x) for p in pages for x in p["chaos"]]
    if essais:
        sections.append(("Résistance aux pannes", "<table><tr><th>Page</th><th>Panne simulée</th><th>Résultat</th><th>Ce que voit l'utilisateur</th></tr>" + "".join(
            f"<tr><td>{e(page)}</td><td>{e(c.SCENARIOS[x['scenario']])}</td><td>{_note(x['note'])}</td><td>{e(x['phrase'])}</td></tr>" for page, x in essais) + "</table>"))
    sections.append(("Limites de l'audit", "<ul>" + "".join(f"<li>{e(l)}</li>" for l in limites) + "</ul>"))
    sections.append(("Recommandations", "<ul>" + "".join(f"<li>{e(r)}</li>" for r in recommandations) + "</ul>"))

    seuils = c.SEUILS
    annexe = [("Pages visitées", ", ".join(p["page"] for p in pages)), ("Contrôles", ", ".join(_bas(CONTROLES[x]) for x in donnees["controles"])),
              ("Mesures", f"Médiane de {CHARGEMENTS} chargements sans cache ; {c.REPETITIONS_API} lectures par API"),
              ("Téléphone simulé", "Écran de 412 pixels, 1,6 Mbit/s, 150 ms de latence, processeur 4 fois plus lent"),
              ("Contenu principal (LCP)", f"Bon jusqu'à {secondes(seuils['lcp'][0])}, mauvais au-delà de {secondes(seuils['lcp'][1])}"),
              ("Stabilité (CLS)", "Bon jusqu'à 0,1, mauvais au-delà de 0,25"),
              ("Page figée (temps de blocage)", f"Bon jusqu'à {secondes(seuils['blocage'][0])}, mauvais au-delà de {secondes(seuils['blocage'][1])}"),
              ("Critères RGAA concernés", ", ".join(sorted({p["critere"] for p in problemes if p.get("critere")}, key=lambda x: [int(n) for n in x.split(".")])) or "aucun défaut"),
              ("Navigateur", donnees["poste"])]
    corps = "".join(f"<h2>{i}. {e(titre)}</h2>{contenu}" for i, (titre, contenu) in enumerate(sections, start=1))
    document = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">{META_SECURITE}<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Audit : {e(nom)}</title><style>{_STYLE}</style></head><body>
<h1>Audit de {e(nom)}</h1>
<p class="meta">{e(datetime.fromisoformat(donnees['date']).strftime('%d/%m/%Y à %H:%M'))} · Page de départ : {e(donnees['url'])}</p>
{corps}
<h2>Annexe technique</h2><table>{"".join(f"<tr><th>{e(t)}</th><td>{e(v)}</td></tr>" for t, v in annexe)}</table>
<p class="meta">Rapport généré par Alfred, sans IA : mesures, gravités et phrases viennent de règles fixes.</p>
</body></html>"""
    rapport = dossier / "rapport.html"
    rapport.write_text(document, encoding="utf-8")
    return rapport


# ---------------------------------------------------------------------------------------
# L'audit complet
# ---------------------------------------------------------------------------------------

def verifier_demande(url: str, controles, max_pages, identifiants: str | None) -> tuple[str, list[str], int]:
    url = urldefrag((url or "").strip())[0]
    if not re.match(r"^https?://[^/\s]+", url):
        raise ValueError("L'adresse à tester doit commencer par http:// ou https://.")
    choisis = list(CONTROLES) if controles is None else [x for x in CONTROLES if x in controles]
    if controles is not None and set(controles) - set(CONTROLES):
        raise ValueError(f"Contrôle inconnu. Choix possibles : {', '.join(CONTROLES)}.")
    if not choisis:
        raise ValueError("Cochez au moins un contrôle.")
    try:
        max_pages = int(max_pages)
    except (TypeError, ValueError):
        raise ValueError("Le nombre de pages doit être un nombre.") from None
    if not 1 <= max_pages <= MAX_PAGES:
        raise ValueError(f"Le nombre de pages va de 1 à {MAX_PAGES}.")
    if identifiants and ":" not in identifiants:
        raise ValueError("Identifiants attendus : un identifiant et un mot de passe.")
    return url, choisis, max_pages


def _reperer(navigateur, url: str, options: dict, pages: list[str] | None, max_pages: int) -> list[str]:
    if pages:
        adresses = [urldefrag(urljoin(url, p.strip()))[0] for p in pages if p.strip()]
        for adresse in adresses:
            if not meme_site(adresse, url):
                raise ValueError(f"La page {adresse} n'est pas sur le même site que l'adresse de départ.")
        return list(dict.fromkeys(adresses))[:MAX_PAGES]
    visite = c.Chargement(navigateur, url, "ordinateur", options)
    try:
        if visite.erreur:
            raise ValueError(f"La page de départ ne s'ouvre pas : {visite.erreur}")
        if visite.statut in (401, 403):
            raise ValueError(f"La page de départ refuse l'accès (HTTP {visite.statut}) : ajoutez l'identifiant et le mot de passe de test.")
        if visite.statut and visite.statut >= 400:
            raise ValueError(f"La page de départ est en erreur (HTTP {visite.statut}).")
        depart = urldefrag(visite.url_finale)[0]
        if not meme_site(depart, url):
            raise ValueError(f"Cette adresse redirige vers {depart} : indiquez directement cette adresse.")
        liens = [lien for lien in c.liens_internes(visite.page, depart) if lien.rstrip("/") not in (depart.rstrip("/"), url.rstrip("/"))]
        return [depart, *liens][:max_pages]
    finally:
        visite.fermer()


def executer_audit(url: str, controles=None, max_pages: int = 5, pages: list[str] | None = None, identifiants: str | None = None,
                   reference: str | None = None, visible: bool = False, dossier_rapports=DOSSIER_AUDIT, journal=print, arret=None,
                   suivi=None) -> dict:
    """Repérage, visites, comparaison et rapport. suivi(etat) donne à l'interface l'état lu en direct."""
    from playwright.sync_api import sync_playwright
    url, controles, max_pages = verifier_demande(url, controles, max_pages, identifiants)
    dossier_rapports = Path(dossier_rapports)
    ancien = trouver_reference(dossier_rapports, url, reference)
    etat = Etat()
    if suivi:
        suivi(etat)
    options = {}
    if identifiants:
        utilisateur, _, mot_de_passe = identifiants.partition(":")
        morceaux = urlsplit(url)
        options["http_credentials"] = {"username": utilisateur, "password": mot_de_passe, "origin": f"{morceaux.scheme}://{morceaux.netloc}"}
    horodatage = datetime.now()
    dossier = dossier_rapports / horodatage.strftime("%Y%m%d-%H%M%S")
    while dossier.exists():  # deux audits dans la même seconde
        dossier = dossier.with_name(dossier.name + "b")

    with sync_playwright() as playwright:
        navigateur = lancer_navigateur(playwright, visible=visible)
        try:
            adresses = _reperer(navigateur, url, options, pages, max_pages)
            journal(f"Pages visitées : {', '.join(_chemin(a) for a in adresses)}.")
            dossier.mkdir(parents=True)
            audit = Audit(navigateur, url, controles, options, identifiants, dossier, etat, journal, arret)
            etat.total = audit.etapes_par_page() * len(adresses) + (min(PAGES_CHAOS, len(adresses)) if "chaos" in controles else 0)
            fiches = []
            for numero, adresse in enumerate(adresses, start=1):
                fiche = audit.page(adresse, numero)
                fiches.append(fiche)
                etat.pages.append({"page": fiche["page"], "problemes": len(fiche["problemes"])})
                journal(f"{fiche['page']} : {_pluriel(len(fiche['problemes']), 'problème', 'problèmes')}.")
            apis, problemes_back = audit.back() if "back" in controles else ([], [])
            for fiche in fiches:
                for cle in [k for k in fiche if k.startswith("_")]:
                    del fiche[cle]
            ordre = {g: i for i, g in enumerate(GRAVITES)}
            problemes = sorted([p for f in fiches for p in f.pop("problemes")] + problemes_back, key=lambda p: ordre[p["gravite"]])
            donnees = {"type": "audit", "url": url, "date": horodatage.isoformat(timespec="seconds"), "controles": controles,
                       "poste": f"{platform.system()}, {navigateur.browser_type.name} {navigateur.version.split('.')[0]}",
                       "pages": fiches, "apis": apis, "problemes": problemes}
            comparaison = None
            if ancien:
                etat.etape = "Comparaison avec l'audit précédent"
                comparaison = comparer(donnees, ancien, navigateur, dossier)
        finally:
            navigateur.close()

    bilan = faire_bilan(fiches, problemes)
    bulletin = noter_controles(controles, fiches, apis, problemes, comparaison)
    donnees.update(bilan=bilan, bulletin=bulletin, synthese=synthetiser(bilan, bulletin, comparaison))
    limites = ["L'audit visite les pages sans se connecter ni remplir de formulaire."]
    if not pages and len(adresses) >= max_pages:
        limites.append(f"Seules {_pluriel(len(adresses), 'page a été visitée', 'pages ont été visitées')} : le site en a sans doute d'autres.")
    if "accessibilite" in controles:
        limites.append("Les contrôles automatiques ne couvrent qu'une partie du RGAA : ils ne prouvent pas la conformité du site. "
                       "Un audit complet demande une vérification humaine.")
        non_mesures = sum(f["a11y"]["non_mesures"] for f in fiches if f["a11y"])
        if non_mesures:
            limites.append(f"Contraste non mesuré sur {_pluriel(non_mesures, 'texte posé', 'textes posés')} sur une image ou un dégradé : à vérifier à l'œil.")
    if "front" in controles:
        limites.append("La vitesse est mesurée depuis cet ordinateur et son réseau : elle sert surtout à comparer deux versions.")
    if "back" in controles and audit.ecritures:
        limites.append(f"{_pluriel(audit.ecritures, 'appel', 'appels')} d'API en écriture non rejoué{'s' if audit.ecritures > 1 else ''}, pour ne rien modifier.")
    if "back" in controles and len(audit.apis) > c.MAX_API:
        limites.append(f"Seules {c.MAX_API} adresses sur {len(audit.apis)} ont été rejouées.")
    if "chaos" in controles:
        limites.append("Les pannes sont simulées dans le navigateur de test : le vrai serveur n'a jamais été perturbé.")
    if comparaison:
        limites += comparaison["remarques"]
        if comparaison["pages_absentes"]:
            limites.append(f"Pages de l'audit précédent non visitées cette fois : {', '.join(comparaison['pages_absentes'])}.")
    rapport = ecrire_rapport(dossier, donnees, comparaison, recommander(problemes, fiches, comparaison), limites)
    legere = None
    if comparaison:  # les images de comparaison sont dans le rapport, pas dans les données
        legere = {**comparaison, "visuel": [{k: v[k] for k in ("page", "part")} for v in comparaison["visuel"]]}
    (dossier / "resultats.json").write_text(json.dumps({**donnees, "comparaison": legere, "limites": limites}, ensure_ascii=False, indent=2), encoding="utf-8")
    journal(f"Verdict : {bilan['verdict']}, {bilan['phrase']}.")
    return {"bilan": bilan, "phrase": bilan["phrase"], "synthese": donnees["synthese"], "bulletin": bulletin, "comparaison": legere,
            "dossier": dossier, "fichiers": {"rapport": rapport.name}}


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.audit", description="Audit d'un site : performance, API, accessibilité, chaos, aspect.")
    parser.add_argument("url", help="adresse du site")
    parser.add_argument("--controles", help=f"contrôles à faire, séparés par des virgules (par défaut : {','.join(CONTROLES)})")
    parser.add_argument("--max-pages", type=int, default=5, help=f"nombre de pages visitées ({MAX_PAGES} au plus)")
    parser.add_argument("--pages", help="pages précises à visiter, séparées par des virgules")
    parser.add_argument("--identifiants", help="utilisateur:motdepasse, si le site demande une authentification du navigateur")
    parser.add_argument("--reference", help="audit auquel comparer, par exemple 20261222-101500 (par défaut : le dernier du même site ; « aucune »)")
    parser.add_argument("--voir", action="store_true", help="montre le navigateur")
    parser.add_argument("--ouvrir", action="store_true", help="ouvre le rapport à la fin")
    args = parser.parse_args(arguments)
    try:
        resultat = executer_audit(args.url, args.controles.split(",") if args.controles else None, args.max_pages,
                                  args.pages.split(",") if args.pages else None, args.identifiants, args.reference, args.voir)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"\n{resultat['synthese']}\n")
    for b in resultat["bulletin"]:
        print(f"  {CONTROLES[b['controle']]:<24} {b['note']:<12} {b['phrase']}")
    rapport = resultat["dossier"] / resultat["fichiers"]["rapport"]
    print(f"\nRapport : {rapport}")
    if args.ouvrir:
        webbrowser.open(rapport.resolve().as_uri())
    return 1 if resultat["bilan"]["verdict"] == "KO" else 0


if __name__ == "__main__":
    sys.exit(main())
