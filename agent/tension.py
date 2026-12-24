"""Test de tension : combien d'utilisateurs simultanés un site supporte-t-il avant de ralentir ?

Alfred simule des visiteurs qui ouvrent des pages l'une après l'autre, avec une pause de lecture
entre deux pages. Leur nombre monte par paliers (1, 5, 10, 25, 50, 100). À chaque palier, il mesure
le temps de réponse et les erreurs, puis il écrit un rapport pour un PO : jusqu'à combien
d'utilisateurs le site reste fluide, quand il ralentit, quand il casse.

Aucune IA : zéro token, et un verdict calculé par des règles fixes.

Garde-fous, parce que ce test peut faire tomber un site :
- hors de cet ordinateur, il faut indiquer qui a autorisé le test (c'est écrit dans le rapport) ;
- 100 utilisateurs au maximum, uniquement des lectures (GET), sans jamais quitter le site ;
- arrêt automatique dès que 10 % des demandes échouent, que le site met plus de 10 s à répondre
  ou qu'il demande de ralentir (HTTP 429).

Depuis l'interface d'Alfred : bouton « Test de tension ». En ligne de commande :

    python -m agent.tension demo
    python -m agent.tension http://localhost:8000 --utilisateurs 50
    python -m agent.tension https://site-de-recette --autorise-par "Prénom Nom, mail du 5 janvier"

« demo » lance un petit site local qui sature volontairement : idéal pour montrer le test.
"""

from __future__ import annotations

import argparse
import base64
import html
import http.client
import http.server
import ipaddress
import json
import math
import random
import re
import socket
import ssl
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

MAX_UTILISATEURS = 100
PALIERS = (1, 5, 10, 25, 50, 100)
DUREE_PALIER_S = 15
PAUSE_S = 1.0           # pause de lecture moyenne entre deux pages, pour chaque utilisateur
DELAI_S = 15            # au-delà, la demande est comptée en échec
MAX_PAGES = 10
PAGES_AUTO = 5          # sans liste de pages : l'adresse de départ et ses premiers liens internes
MAX_OCTETS = 20_000_000

# Règles du verdict
SEUIL_LENT_MS = 2_000       # 95 % des réponses doivent arriver avant ce délai
SEUIL_RALENTI_MS = 500      # en dessous, un ralentissement ne se remarque pas
ERREURS_DEGRADE = 0.01
ERREURS_RUPTURE = 0.10
ARRET_LENT_MS = 10_000
OBSERVATION_S = 5            # l'arrivée des nouveaux visiteurs ne suffit pas à conclure à une rupture

DOSSIER_TENSION = Path("rapports") / "tension"
AGENT_HTTP = "Alfred-QA-test-de-tension/1.0"
DEMO = "demo"

# Liens jamais suivis tout seuls : une simple visite peut déconnecter, supprimer ou commander.
_LIENS_EXCLUS = re.compile(r"log-?out|sign-?out|deconnexion|d%C3%A9connexion|delete|remove|supprim|unsubscribe|"
                           r"desinscri|desabonn|panier|cart|checkout|paiement|payment", re.I)
_FICHIERS = re.compile(r"\.(pdf|zip|docx?|xlsx?|pptx?|jpe?g|png|gif|svg|webp|mp4|mp3|css|js|ico|xml|json|exe|dmg)$", re.I)


# ---------------------------------------------------------------------------------------
# Adresse et autorisation
# ---------------------------------------------------------------------------------------

def est_local(url: str) -> bool:
    """Le site tourne-t-il sur cet ordinateur ? Lui seul se teste sans autorisation."""
    hote = (urlsplit(url).hostname or "").lower()
    if hote == "localhost" or hote.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(hote).is_loopback
    except ValueError:
        return False


def verifier_demande(url: str, utilisateurs, duree_s, autorise_par: str | None) -> tuple[str, int, int, str]:
    """Contrôle la demande avant d'envoyer quoi que ce soit. ValueError avec une phrase claire sinon."""
    url = urldefrag((url or "").strip())[0]
    if url != DEMO and not re.match(r"^https?://[^/\s]+", url):
        raise ValueError("L'adresse à tester doit commencer par http:// ou https://.")
    try:
        utilisateurs, duree_s = int(utilisateurs), int(duree_s)
    except (TypeError, ValueError):
        raise ValueError("Le nombre d'utilisateurs et la durée doivent être des nombres.") from None
    if not 1 <= utilisateurs <= MAX_UTILISATEURS:
        raise ValueError(f"Le nombre d'utilisateurs va de 1 à {MAX_UTILISATEURS}.")
    if not 5 <= duree_s <= 60:
        raise ValueError("La durée d'un palier va de 5 à 60 secondes.")
    autorise_par = " ".join(str(autorise_par or "").split())[:200]
    if url != DEMO and not est_local(url) and len(autorise_par) < 5:
        raise ValueError("Ce site n'est pas sur votre ordinateur : indiquez qui a autorisé ce test (nom, et si "
                         "possible la date de l'accord). Sans accord écrit, ne lancez pas le test.")
    return url, utilisateurs, duree_s, autorise_par


def paliers_pour(utilisateurs: int) -> list[int]:
    return [p for p in PALIERS if p < utilisateurs] + [utilisateurs]


# ---------------------------------------------------------------------------------------
# Un visiteur : une connexion gardée ouverte, ses cookies, des lectures seulement
# ---------------------------------------------------------------------------------------

@dataclass
class Mesure:
    palier: int
    page: str
    duree_ms: float
    statut: int = 0
    erreur: str = ""  # vide si la page a répondu normalement
    fin: float = 0.0  # heure de la réponse, pour compter les pages servies pendant chaque palier


_ADRESSES: dict[tuple[str, int], str] = {}  # (nom, port) -> l'adresse qui a répondu
_VERROU_ADRESSES = threading.Lock()


def oublier_les_adresses() -> None:
    """À chaque nouveau test : le site a pu être relancé autrement."""
    with _VERROU_ADRESSES:
        _ADRESSES.clear()


def _adresse_qui_repond(hote: str, port: int) -> str:
    """Parmi les adresses d'un nom, celle qui accepte la connexion. Cherchée une fois, puis réutilisée.

    Sous Windows, « localhost » donne d'abord l'adresse IPv6 (::1). Si le site n'écoute qu'en IPv4, chaque
    connexion y perd environ 2 secondes avant de se rabattre sur 127.0.0.1 : le test mesurerait ce délai,
    pas le site. Un navigateur, lui, garde l'adresse qui a répondu.
    """
    with _VERROU_ADRESSES:
        if (hote, port) not in _ADRESSES:
            _ADRESSES[hote, port] = _chercher_adresse(hote, port)
        return _ADRESSES[hote, port]


def _chercher_adresse(hote: str, port: int) -> str:
    try:
        candidates = socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)
    except OSError:
        return hote
    if len({adresse[0] for *_, adresse in candidates}) < 2:
        return hote  # une seule adresse : rien à choisir
    for rang, (famille, genre, protocole, _, adresse) in enumerate(candidates):
        try:
            with socket.socket(famille, genre, protocole) as essai:
                essai.settimeout(DELAI_S)
                essai.connect(adresse)
        except OSError:
            continue
        # La première répond : le nom reste (un site servi par plusieurs machines garde sa répartition)
        return hote if rang == 0 else adresse[0]
    return hote


class Visiteur:
    def __init__(self, base: str, identifiants: str | None = None, contexte_ssl=None, compresse: bool = True):
        morceaux = urlsplit(base)
        self.schema, self.hote, self.port = morceaux.scheme, morceaux.hostname, morceaux.port
        self.netloc = morceaux.netloc.rpartition("@")[2]
        self.contexte = contexte_ssl
        self.cookies: dict[str, str] = {}
        self.connexion: http.client.HTTPConnection | None = None
        self.entetes = {"User-Agent": AGENT_HTTP, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                        "Accept-Language": "fr,en;q=0.7", "Accept-Encoding": "gzip" if compresse else "identity"}
        if identifiants:
            self.entetes["Authorization"] = "Basic " + base64.b64encode(identifiants.encode("utf-8")).decode("ascii")
        self.proxy = _proxy(self.schema, self.hote)

    def _connecter(self) -> http.client.HTTPConnection:
        hote, port = self.proxy or (self.hote, self.port)
        if self.schema == "https":
            connexion = http.client.HTTPSConnection(hote, port, timeout=DELAI_S, context=self.contexte)
            if self.proxy:
                connexion.set_tunnel(self.hote, self.port or 443)
        else:  # le site reçoit toujours son nom (en-tête Host) ; en https, le certificat exige le nom : rien ne change
            connexion = http.client.HTTPConnection(_adresse_qui_repond(hote, port or 80), port, timeout=DELAI_S)
        return connexion

    def fermer(self) -> None:
        if self.connexion is not None:
            self.connexion.close()
            self.connexion = None

    def _une_requete(self, url: str, limite: float):
        morceaux = urlsplit(url)
        cible = (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")
        if self.proxy and self.schema == "http":
            cible = f"http://{self.netloc}{cible}"
        entetes = dict(self.entetes, Host=self.netloc)
        if self.cookies:
            entetes["Cookie"] = "; ".join(f"{nom}={valeur}" for nom, valeur in self.cookies.items())
        for essai in (1, 2):
            reutilisee = self.connexion is not None
            if not reutilisee:
                self.connexion = self._connecter()
            try:
                self.connexion.request("GET", cible, headers=entetes)
                reponse = self.connexion.getresponse()
                break
            except (http.client.RemoteDisconnected, ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                # Connexion restée ouverte puis fermée par le serveur pendant la pause : normal, on se reconnecte.
                self.fermer()
                if essai == 2 or not reutilisee:
                    raise
        corps = bytearray()
        while morceau := reponse.read(65_536):
            corps += morceau
            if time.perf_counter() > limite:
                raise TimeoutError
            if len(corps) > MAX_OCTETS:
                self.fermer()  # le reste n'est pas lu : cette connexion ne peut plus servir
                break
        for cookie in reponse.headers.get_all("Set-Cookie") or []:
            nom, _, valeur = cookie.split(";", 1)[0].partition("=")
            if nom.strip():
                self.cookies[nom.strip()] = valeur.strip()
        return reponse, bytes(corps)

    def ouvrir(self, url: str) -> tuple[int, str, bytes, str]:
        """Ouvre une page, redirections du même site comprises : (statut, erreur, contenu, adresse finale)."""
        limite = time.perf_counter() + DELAI_S
        try:
            for _ in range(4):
                reponse, corps = self._une_requete(url, limite)
                if reponse.status not in (301, 302, 303, 307, 308) or not reponse.headers.get("Location"):
                    break
                suivante = urldefrag(urljoin(url, reponse.headers["Location"]))[0]
                if not meme_site(suivante, url):
                    return reponse.status, "", corps, suivante  # la suite est chez quelqu'un d'autre : on s'arrête là
                url = suivante
            else:
                return reponse.status, "trop de redirections", corps, url
        except (TimeoutError, OSError, http.client.HTTPException) as exc:
            self.fermer()
            return 0, _nom_erreur(exc), b"", url
        if reponse.will_close:
            self.fermer()
        return reponse.status, f"HTTP {reponse.status}" if reponse.status >= 400 else "", corps, url


def meme_site(url: str, reference: str) -> bool:
    a, b = urlsplit(url), urlsplit(reference)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


def _proxy(schema: str, hote: str) -> tuple[str, int] | None:
    """Le proxy du poste, s'il y en a un pour ce site (réseau d'entreprise)."""
    if est_local(f"{schema}://{hote}") or urllib.request.proxy_bypass(hote):
        return None
    adresse = urllib.request.getproxies().get(schema)
    if not adresse:
        return None
    morceaux = urlsplit(adresse if "://" in adresse else f"http://{adresse}")
    return (morceaux.hostname, morceaux.port or 8080) if morceaux.hostname else None


def _nom_erreur(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return f"pas de réponse en {DELAI_S} s"
    if isinstance(exc, ssl.SSLError):
        return "certificat ou connexion sécurisée refusés"
    if isinstance(exc, ConnectionRefusedError):
        return "connexion refusée"
    if isinstance(exc, (ConnectionError, http.client.HTTPException)):
        return "connexion coupée par le serveur"
    if "getaddrinfo" in str(exc) or "Name or service" in str(exc):
        return "adresse introuvable sur le réseau"
    return "connexion impossible"


# ---------------------------------------------------------------------------------------
# Repérage : quelles pages tester ?
# ---------------------------------------------------------------------------------------

class _Liens(HTMLParser):
    def __init__(self):
        super().__init__()
        self.liens: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a" and (href := dict(attrs).get("href")):
            self.liens.append(href)


def reperer_pages(url: str, pages: list[str] | None, visiteur: Visiteur) -> tuple[list[str], list[str]]:
    """Les pages à tester et les remarques. Chaque page est ouverte une fois : une page déjà cassée est écartée."""
    statut, erreur, contenu, finale = visiteur.ouvrir(url)
    if not meme_site(finale, url):
        raise ValueError(f"Cette adresse redirige vers {finale} : indiquez directement cette adresse, si vous avez "
                         "le droit de la tester.")
    if statut in (401, 403):
        raise ValueError(f"La page de départ refuse l'accès (HTTP {statut}) : ajoutez l'identifiant et le mot de passe "
                         "de test, ou choisissez une page publique.")
    if erreur:
        raise ValueError(f"La page de départ ne répond pas correctement avec un seul visiteur ({erreur}) : "
                         "corrigez ce point avant de tester la tension.")
    remarques = []
    if pages:
        candidates = []
        for page in pages:
            adresse = urldefrag(urljoin(url, page.strip()))[0]
            if not meme_site(adresse, url):
                raise ValueError(f"La page {page.strip()} n'est pas sur le même site que l'adresse de départ.")
            candidates.append(adresse)
        limite = MAX_PAGES
    else:
        analyse = _Liens()
        analyse.feed(contenu.decode("utf-8", errors="replace"))
        candidates = [urldefrag(url)[0]]
        for lien in analyse.liens:
            try:
                adresse = urldefrag(urljoin(finale, lien))[0]
                morceaux = urlsplit(adresse)
            except ValueError:
                continue
            if (morceaux.scheme in ("http", "https") and meme_site(adresse, url) and not morceaux.query
                    and not _FICHIERS.search(morceaux.path) and not _LIENS_EXCLUS.search(morceaux.path)):
                candidates.append(adresse)
        limite = PAGES_AUTO
    retenues = []
    for adresse in dict.fromkeys(candidates):
        if len(retenues) >= limite:
            if pages:
                remarques.append(f"Seules les {MAX_PAGES} premières pages de la liste ont été testées.")
            break
        if adresse != urldefrag(url)[0]:
            statut, erreur, _, finale = visiteur.ouvrir(adresse)
            if erreur or not meme_site(finale, url):
                cause = erreur or "redirige vers un autre site"
                remarques.append(f"Page écartée avant le test, déjà en erreur avec un seul visiteur : "
                                 f"{_chemin(adresse)} ({cause}).")
                continue
        retenues.append(adresse)
    if not retenues:
        raise ValueError("Aucune page de la liste ne répond correctement avec un seul visiteur.")
    return retenues, remarques


def _chemin(url: str) -> str:
    morceaux = urlsplit(url)
    return (morceaux.path or "/") + (f"?{morceaux.query}" if morceaux.query else "")


# ---------------------------------------------------------------------------------------
# Mesures
# ---------------------------------------------------------------------------------------

def centile(valeurs: list[float], rang: float) -> float | None:
    """Le plus petit délai sous lequel se trouvent « rang » % des valeurs."""
    if not valeurs:
        return None
    tri = sorted(valeurs)
    return tri[max(0, math.ceil(rang / 100 * len(tri)) - 1)]


def mesurer_palier(utilisateurs: int, mesures: list[Mesure], duree_s: float) -> dict:
    """Le résumé d'un palier. Une erreur rapide ne compte pas dans les temps : elle ferait croire à un site rapide."""
    temps = [m.duree_ms for m in mesures if not m.erreur or "pas de réponse" in m.erreur]
    erreurs: dict[str, int] = {}
    for m in mesures:
        if m.erreur:
            erreurs[m.erreur] = erreurs.get(m.erreur, 0) + 1
    nombre = sum(erreurs.values())
    return {
        "utilisateurs": utilisateurs, "demandes": len(mesures), "duree_s": round(duree_s, 1),
        "mediane_ms": _rond(centile(temps, 50)), "p95_ms": _rond(centile(temps, 95)),
        "max_ms": _rond(max(temps, default=None)),
        "erreurs": nombre, "taux_erreur": round(nombre / len(mesures), 4) if mesures else 0,
        "types_erreur": dict(sorted(erreurs.items(), key=lambda t: -t[1])),
    }


def _rond(valeur):
    return None if valeur is None else round(valeur)


def classer(palier: dict, reference: dict) -> str:
    """fluide, ralenti, degrade ou rupture : des règles fixes, la même mesure donne toujours le même état."""
    p95 = palier["p95_ms"]
    if palier["erreurs"] >= 3 and palier["taux_erreur"] >= ERREURS_RUPTURE:
        return "rupture"
    if p95 is not None and p95 > ARRET_LENT_MS:
        return "rupture"
    if palier["erreurs"] >= 2 and palier["taux_erreur"] > ERREURS_DEGRADE:
        return "degrade"
    if p95 is not None and p95 > SEUIL_LENT_MS:
        return "degrade"
    if p95 is not None and p95 > SEUIL_RALENTI_MS and p95 >= 2 * (reference["p95_ms"] or 0):
        return "ralenti"
    return "fluide"


@dataclass
class Etat:
    """Ce que l'interface lit pendant le test."""
    paliers_prevus: list[int]
    duree_s: int
    pages: list[str] = field(default_factory=list)
    phase: str = "reperage"  # reperage, montee, fin
    actifs: int = 0
    termines: list[dict] = field(default_factory=list)
    en_direct: dict | None = None
    demandes: int = 0


class Montee:
    """La montée par paliers : les utilisateurs s'ajoutent, ceux d'avant continuent leur visite."""

    def __init__(self, url: str, pages: list[str], paliers: list[int], duree_s: float, identifiants: str | None,
                 etat: Etat, journal, arret: threading.Event, pause_s: float = PAUSE_S):
        self.url, self.pages, self.paliers, self.duree_s = url, pages, paliers, duree_s
        self.identifiants, self.etat, self.journal, self.arret, self.pause_s = identifiants, etat, journal, arret, pause_s
        self.contexte = ssl.create_default_context() if url.startswith("https") else None
        self.fin = threading.Event()
        self.mesures: list[Mesure] = []
        self.palier = 0                                # indice du palier en cours
        self.en_vol: dict[int, tuple[int, float]] = {}  # demandes sans réponse : fil -> (palier, départ)
        self.retards: list[float] = []                 # retard de ce poste : au-delà, c'est lui qui sature

    def _visite(self, numero: int, depart_s: float) -> None:
        visiteur = Visiteur(self.url, self.identifiants, self.contexte)
        hasard = random.Random(numero)
        rang = numero
        self.fin.wait(depart_s)
        while not self.fin.is_set():
            page = self.pages[rang % len(self.pages)]
            rang += 1
            palier, debut = self.palier, time.perf_counter()
            self.en_vol[numero] = (palier, debut)
            statut, erreur, _, _ = visiteur.ouvrir(page)
            duree = (time.perf_counter() - debut) * 1000
            self.mesures.append(Mesure(palier, page, duree, statut, erreur, time.perf_counter()))
            self.en_vol.pop(numero, None)
            self.fin.wait(self.pause_s * hasard.uniform(0.5, 1.5))
        visiteur.fermer()

    def _faut_il_arreter(self, indice: int, utilisateurs: int, ecoule: float) -> str | None:
        mesures = [m for m in self.mesures if m.palier == indice]
        if sum(m.statut == 429 for m in mesures) >= 3:
            return "limite"
        erreurs = sum(bool(m.erreur) for m in mesures)
        taux = erreurs / len(mesures) if mesures else 0
        if erreurs >= 3 and taux == 1:
            return "erreurs"
        if len(mesures) >= 20 and (taux >= 0.5 or (taux >= ERREURS_RUPTURE and ecoule >= OBSERVATION_S)):
            return "erreurs"
        maintenant = time.perf_counter()
        attentes = [(maintenant - debut) * 1000 for p, debut in list(self.en_vol.values()) if p == indice]
        temps = [m.duree_ms for m in mesures if not m.erreur] + [a for a in attentes if a > 5_000]
        if len(temps) >= min(20, max(3, utilisateurs)) and centile(temps, 95) > ARRET_LENT_MS:
            return "lenteur"
        return None

    def lancer(self) -> tuple[list[dict], str | None]:
        """Renvoie le résumé de chaque palier et la raison d'un arrêt avant la fin (None si tout est allé au bout)."""
        fils: list[threading.Thread] = []
        fenetres: list[tuple[float, float]] = []  # début et fin de chaque palier
        raison = None
        self.etat.phase = "montee"
        for indice, utilisateurs in enumerate(self.paliers):
            self.palier = indice
            nouveaux = utilisateurs - len(fils)
            for i in range(nouveaux):  # arrivées étalées sur 2 s : pas de coup de bélier artificiel
                fil = threading.Thread(target=self._visite, args=(len(fils), 2 * i / max(nouveaux, 1)), daemon=True)
                fils.append(fil)
                fil.start()
            self.etat.actifs = utilisateurs
            self.journal(f"Palier {indice + 1} sur {len(self.paliers)} : {utilisateurs} "
                         f"utilisateur{'s' if utilisateurs > 1 else ''}.")
            debut = time.perf_counter()
            while (ecoule := time.perf_counter() - debut) < self.duree_s:
                avant = time.perf_counter()
                if self.arret.wait(0.25):
                    raison = "demande"
                    break
                self.retards.append((time.perf_counter() - avant - 0.25) * 1000)
                self.etat.demandes = len(self.mesures)
                self.etat.en_direct = mesurer_palier(utilisateurs, [m for m in self.mesures if m.palier == indice],
                                                     max(ecoule, 0.25))
                if raison := self._faut_il_arreter(indice, utilisateurs, ecoule):
                    break
            fenetres.append((debut, time.perf_counter()))
            self.etat.termines.append(self._resume(indice, utilisateurs, fenetres[indice]))
            self.etat.en_direct = None
            if raison:
                break
        self.fin.set()
        self.etat.phase, self.etat.actifs = "fin", 0
        limite = time.perf_counter() + (3 if raison == "demande" else DELAI_S + 2)
        for fil in fils:  # les dernières réponses comptent aussi : ce sont souvent les plus lentes
            fil.join(max(0, limite - time.perf_counter()))
        # Résumés définitifs, une fois toutes les réponses arrivées
        resumes = [self._resume(i, u, f) for i, (u, f) in enumerate(zip(self.paliers, fenetres))]
        for resume in resumes:
            resume["etat"] = classer(resume, resumes[0])
        if raison in ("erreurs", "lenteur"):
            resumes[-1]["etat"] = "rupture"
        self.etat.termines = resumes
        self.etat.demandes = len(self.mesures)
        return resumes, raison

    def _resume(self, indice: int, utilisateurs: int, fenetre: tuple[float, float]) -> dict:
        debut, fin = fenetre
        resume = mesurer_palier(utilisateurs, [m for m in self.mesures if m.palier == indice], fin - debut)
        servies = sum(not m.erreur and debut <= m.fin <= fin for m in self.mesures)
        resume["par_seconde"] = round(servies / (fin - debut), 1)
        resume["etat"] = classer(resume, self.etat.termines[0] if self.etat.termines else resume)
        return resume


# ---------------------------------------------------------------------------------------
# Bilan : verdict, phrases, recommandations
# ---------------------------------------------------------------------------------------

def secondes(ms) -> str:
    """1234 -> « 1,2 s », 85 -> « 85 ms »."""
    if ms is None:
        return "n/a"
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s".replace(".0 s", " s").replace(".", ",")


def pourcent(taux: float) -> str:
    valeur = 100 * taux
    return f"{valeur:.0f} %" if valeur >= 10 or valeur == round(valeur) else f"{valeur:.1f} %".replace(".", ",")


def _utilisateurs(n: int) -> str:
    return f"{n} utilisateur{'s simultanés' if n > 1 else ''}"


def faire_bilan(paliers: list[dict], raison: str | None, prevus: list[int], sature: bool = False) -> dict:
    etats = [p["etat"] for p in paliers]
    premier = {e: next((p for p in paliers if p["etat"] == e), None) for e in ("ralenti", "degrade", "rupture")}
    fluide = None
    for p in paliers:  # le dernier palier fluide avant le premier problème
        if p["etat"] != "fluide":
            break
        fluide = p
    dernier = paliers[-1]
    probleme = next((p for p in paliers if p["etat"] != "fluide"), None)

    if raison == "limite":
        verdict = "Non concluant"
        phrase = f"le site limite le nombre de demandes à partir de {_utilisateurs(dernier['utilisateurs'])}"
    elif etats[0] == "rupture":
        verdict, phrase = "Non concluant", "le site échoue déjà avec un seul utilisateur"
    elif premier["rupture"]:
        verdict, phrase = "KO", f"le site ne tient pas à {_utilisateurs(premier['rupture']['utilisateurs'])}"
    elif probleme:
        verdict = "OK avec réserves"
        phrase = f"le site ralentit à partir de {_utilisateurs(probleme['utilisateurs'])}"
        if probleme["etat"] == "degrade" and probleme["taux_erreur"] > ERREURS_DEGRADE:
            phrase = f"des erreurs apparaissent à partir de {_utilisateurs(probleme['utilisateurs'])}"
    elif raison == "demande":
        verdict = "Non concluant"
        phrase = f"test arrêté à votre demande au palier de {_utilisateurs(dernier['utilisateurs'])}"
    else:
        verdict, phrase = "OK", f"le site reste fluide jusqu'à {_utilisateurs(dernier['utilisateurs'])}"

    reference = paliers[0]
    lignes = []
    if raison == "limite":
        lignes.append("Le site a répondu « trop de demandes » (HTTP 429) : il se protège, et le test s'est arrêté. "
                      "Ce n'est pas une panne, mais la vraie capacité du site n'a pas pu être mesurée.")
    if fluide:
        lignes.append(f"Jusqu'à {_utilisateurs(fluide['utilisateurs'])}, le site reste fluide : 95 % des pages répondent en "
                      f"moins de {secondes(fluide['p95_ms'])}.")
    if probleme and raison != "limite":
        if probleme["etat"] in ("ralenti", "degrade") and probleme["p95_ms"] is not None:
            texte = f"À {_utilisateurs(probleme['utilisateurs'])}, ce délai passe à {secondes(probleme['p95_ms'])}"
            if probleme is not reference:
                texte += f", contre {secondes(reference['p95_ms'])} avec un seul utilisateur"
            if probleme["erreurs"]:
                texte += f", et {pourcent(probleme['taux_erreur'])} des demandes échouent"
            lignes.append(texte + ".")
        casse = premier["rupture"]
        if casse:
            if casse["erreurs"] and casse["taux_erreur"] >= ERREURS_DEGRADE:
                cause = next(iter(casse["types_erreur"]))
                texte = f"À {_utilisateurs(casse['utilisateurs'])}, {pourcent(casse['taux_erreur'])} des demandes échouent ({cause})"
            else:
                texte = f"À {_utilisateurs(casse['utilisateurs'])}, le site met plus de {ARRET_LENT_MS // 1000} s à répondre"
            lignes.append(texte + (" : Alfred a arrêté le test pour ne pas aggraver la situation."
                                   if raison in ("erreurs", "lenteur") else "."))
    if raison == "demande" and verdict != "Non concluant":
        lignes.append("Le test a été arrêté à votre demande avant la fin.")
    return {"verdict": verdict, "phrase": phrase, "synthese": " ".join(lignes),
            "fluide_jusqua": fluide["utilisateurs"] if fluide else 0,
            "probleme_a": probleme["utilisateurs"] if probleme else None,
            "rupture_a": premier["rupture"]["utilisateurs"] if premier["rupture"] else None,
            "demandes": sum(p["demandes"] for p in paliers), "erreurs": sum(p["erreurs"] for p in paliers),
            "raison_arret": raison, "paliers_prevus": prevus, "poste_sature": sature}


def recommandations(bilan: dict, pages: list[dict]) -> list[str]:
    recos = []
    if bilan["raison_arret"] == "limite":
        recos.append("Demander à l'équipe technique d'autoriser l'adresse du poste de test pendant le test, puis le relancer.")
    if bilan["verdict"] == "Non concluant" and bilan["raison_arret"] != "limite":
        recos.append("Relancer le test jusqu'au bout pour connaître la capacité du site.")
    if bilan["rupture_a"]:
        recos.append(f"Traiter en priorité la rupture à {_utilisateurs(bilan['rupture_a'])} : regarder avec l'équipe technique "
                     "les journaux du serveur à l'heure du test.")
    if bilan["probleme_a"] and len(pages) > 1 and pages[0]["p95_ms"] and pages[-1]["p95_ms"] \
            and pages[0]["p95_ms"] >= 1.5 * pages[-1]["p95_ms"]:
        recos.append(f"Commencer par la page la plus lente sous charge : {pages[0]['page']}.")
    if bilan["probleme_a"]:
        recos.append(f"Comparer avec la fréquentation attendue : le site est à l'aise jusqu'à {bilan['fluide_jusqua']} "
                     "utilisateurs simultanés." if bilan["fluide_jusqua"] else
                     "Corriger la lenteur constatée avec un seul utilisateur avant de penser à la charge.")
        recos.append("Relancer le même test après correction pour vérifier le gain.")
    elif bilan["verdict"] == "OK":
        recos.append("Vérifier que la fréquentation attendue, pics compris, reste sous ce nombre d'utilisateurs simultanés.")
        recos.append("Relancer ce test avant chaque mise en production importante.")
    return recos


def bilan_pages(pages: list[str], mesures: list[Mesure], indice: int) -> list[dict]:
    """Chaque page au palier le plus chargé, de la plus lente à la plus rapide."""
    lignes = []
    for page in pages:
        resume = mesurer_palier(0, [m for m in mesures if m.page == page and m.palier == indice], 1)
        lignes.append({"page": _chemin(page), **{c: resume[c] for c in ("demandes", "mediane_ms", "p95_ms", "erreurs", "taux_erreur")}})
    return sorted(lignes, key=lambda p: -(p["p95_ms"] or 0))


# ---------------------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------------------

# Nom, classe de couleur du rapport (STYLE_RAPPORT) et signe : l'état ne se lit jamais par la couleur seule
ETATS = {"fluide": ("Fluide", "e-ok", "●"), "ralenti": ("Ralentit", "e-reserves", "▲"),
         "degrade": ("Dégradé", "e-reserves", "▲"), "rupture": ("Rupture", "e-ko", "■")}


def _graduations(maximum: float) -> list[float]:
    brut = maximum / 4
    puissance = 10 ** math.floor(math.log10(brut))
    pas = next(m * puissance for m in (1, 2, 2.5, 5, 10) if m * puissance >= brut)
    return [pas * i for i in range(math.ceil(maximum / pas) + 1)]


def courbe(paliers: list[dict]) -> str:
    """Temps de réponse selon le nombre d'utilisateurs, en SVG : lisible sans script, y compris imprimé."""
    points = [p for p in paliers if p["p95_ms"] is not None]
    if len(points) < 2:
        return ""
    largeur, hauteur, gauche, droite, haut, bas = 960, 320, 64, 210, 20, 46
    maximum = max(max(p["p95_ms"] for p in points) * 1.08, 100)
    grille = _graduations(maximum)
    sommet = grille[-1]
    zone_l, zone_h = largeur - gauche - droite, hauteur - haut - bas
    x = lambda i: gauche + zone_l * i / (len(points) - 1)  # noqa: E731
    y = lambda v: haut + zone_h * (1 - v / sommet)  # noqa: E731
    o = [f'<svg viewBox="0 0 {largeur} {hauteur}" role="img" style="width:100%;height:auto;font-size:13px" '
         f'aria-label="Temps de réponse selon le nombre d\'utilisateurs simultanés">']
    for g in grille:
        o.append(f'<line class="grille" x1="{gauche}" x2="{largeur - droite}" y1="{y(g):.1f}" y2="{y(g):.1f}"/>'
                 f'<text class="discret" x="{gauche - 10}" y="{y(g) + 4:.1f}" text-anchor="end">{secondes(g) if g else "0"}</text>')
    if SEUIL_LENT_MS < sommet:
        o.append(f'<line class="seuil" x1="{gauche}" x2="{largeur - droite}" y1="{y(SEUIL_LENT_MS):.1f}" y2="{y(SEUIL_LENT_MS):.1f}" '
                 f'stroke-dasharray="5 4"/><text class="discret" x="{gauche + 6}" y="{y(SEUIL_LENT_MS) - 6:.1f}">'
                 f'Limite acceptable : {secondes(SEUIL_LENT_MS)}</text>')
    for i, p in enumerate(points):
        o.append(f'<text x="{x(i):.1f}" y="{hauteur - bas + 20}" text-anchor="middle">{p["utilisateurs"]}</text>')
    o.append(f'<text class="discret" x="{gauche + zone_l / 2:.0f}" y="{hauteur - 6}" text-anchor="middle">Utilisateurs simultanés</text>')
    fins = []
    # Une couleur par courbe, prise dans le thème du rapport (STYLE_RAPPORT) : la même courbe à l'écran et imprimée
    for cle, serie, nom in (("mediane_ms", 1, "Moitié des pages"), ("p95_ms", 2, "95 % des pages")):
        trace = " ".join(f"{x(i):.1f},{y(p[cle]):.1f}" for i, p in enumerate(points))
        o.append(f'<polyline class="trait-{serie}" points="{trace}" fill="none" stroke-width="2" stroke-linejoin="round"/>')
        for i, p in enumerate(points):
            o.append(f'<circle class="point-{serie} anneau" cx="{x(i):.1f}" cy="{y(p[cle]):.1f}" r="4.5" stroke-width="2">'
                     f'<title>{p["utilisateurs"]} utilisateurs : {nom.lower()} en moins de {secondes(p[cle])}</title></circle>')
        fins.append([y(points[-1][cle]), nom, secondes(points[-1][cle]), serie])
    fins.sort()
    if fins[1][0] - fins[0][0] < 34:  # étiquettes trop proches : on les écarte
        milieu = min(max((fins[0][0] + fins[1][0]) / 2, haut + 17), hauteur - bas - 17)
        fins[0][0], fins[1][0] = milieu - 17, milieu + 17
    for position, nom, valeur, serie in fins:
        o.append(f'<circle class="point-{serie}" cx="{largeur - droite + 20}" cy="{position:.1f}" r="4"/>'
                 f'<text x="{largeur - droite + 30}" y="{position + 4:.1f}">{nom} : {valeur}</text>')
    return "".join(o) + "</svg>"


def ecrire_rapport(dossier: Path, url: str, bilan: dict, paliers: list[dict], pages: list[dict], remarques: list[str],
                   contexte: dict, horodatage: datetime) -> Path:
    from .smoke import META_SECURITE, STYLE_RAPPORT  # même présentation que le smoke test
    dossier.mkdir(parents=True, exist_ok=True)
    e = html.escape
    classe = {"KO": "KO", "OK avec réserves": "reserves", "OK": "OK"}.get(bilan["verdict"], "neutre")
    pire = paliers[-1]
    cartes = [("Fluide jusqu'à (utilisateurs)", bilan["fluide_jusqua"] or "aucun palier"),
              ("Utilisateurs atteints", pire["utilisateurs"]),
              ("95 % des pages, à 1 utilisateur", secondes(paliers[0]["p95_ms"])),
              (f"95 % des pages, à {pire['utilisateurs']}", secondes(pire["p95_ms"])),
              ("Demandes envoyées", bilan["demandes"]), ("Demandes en échec", bilan["erreurs"])]
    html_cartes = "".join(f'<div class="carte"><b>{e(str(v))}</b>{e(t)}</div>' for t, v in cartes)

    def etat(p):
        nom, classe, signe = ETATS[p["etat"]]
        return f'<span class="d-un-bloc"><span class="etat {classe}">{signe}</span> {nom}</span>'
    rangees = "".join(
        f"<tr><td>{p['utilisateurs']}</td><td>{etat(p)}</td><td>{secondes(p['mediane_ms'])}</td><td>{secondes(p['p95_ms'])}</td>"
        f"<td>{pourcent(p['taux_erreur'])}</td><td>{str(p['par_seconde']).replace('.', ',')}</td></tr>" for p in paliers)
    rangees_pages = "".join(
        f"<tr><td>{e(p['page'])}</td><td>{secondes(p['mediane_ms'])}</td><td>{secondes(p['p95_ms'])}</td>"
        f"<td>{pourcent(p['taux_erreur'])}</td></tr>" for p in pages)

    limites = ["Le test mesure la réponse du serveur, pas l'affichage complet : images, styles et scripts ne sont pas téléchargés.",
               "Les utilisateurs ne font que lire des pages : connexion, recherche et commande ne sont pas simulées.",
               "Tous les utilisateurs partent du même ordinateur et du même réseau, ce qui peut ralentir les réponses."]
    if contexte.get("demo"):
        limites.insert(0, "Site de démonstration : il sature volontairement. Ces chiffres ne concernent aucun vrai site.")
    if contexte.get("proxy"):
        limites.append("Les demandes sont passées par le proxy de l'entreprise : une partie du délai peut venir de lui.")
    if bilan["poste_sature"]:
        limites.append("L'ordinateur de test était lui-même très chargé : les temps des derniers paliers sont sans doute surestimés. "
                       "Relancer en fermant les autres applications.")
    limites += remarques
    restants = [u for u in bilan["paliers_prevus"] if u > pire["utilisateurs"]]
    if restants:
        limites.append(f"Paliers non joués à cause de l'arrêt : {', '.join(map(str, restants))} utilisateurs.")

    erreurs: dict[str, int] = {}
    for p in paliers:
        for nom, nombre in p["types_erreur"].items():
            erreurs[nom] = erreurs.get(nom, 0) + nombre
    annexe = [("Autorisation", contexte["autorisation"]), ("Paliers prévus", ", ".join(map(str, bilan["paliers_prevus"]))),
              ("Durée d'un palier", f"{contexte['duree_s']} s"),
              ("Pause entre deux pages", f"environ {contexte['pause_s']:g} s par utilisateur".replace(".", ",")),
              ("Délai maximal", f"{DELAI_S} s, puis la demande compte en échec"),
              ("Arrêt automatique", f"{pourcent(ERREURS_RUPTURE)} d'échecs, plus de {ARRET_LENT_MS // 1000} s de réponse, ou HTTP 429"),
              ("Types d'erreurs", ", ".join(f"{n} ({q})" for n, q in erreurs.items()) or "aucune"),
              ("Délai le plus long", secondes(max((p["max_ms"] or 0) for p in paliers)))]
    graphique = courbe(paliers)
    document = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">{META_SECURITE}<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Test de tension : {e(contexte['nom'])}</title>
<style>{STYLE_RAPPORT}</style></head><body>
<h1>Rapport de test de tension : {e(contexte['nom'])}</h1>
<p class="meta">{e(horodatage.strftime('%d/%m/%Y à %H:%M'))} · Page de départ : {e(url)}</p>
<h2>1. Verdict</h2>
<p><span class="verdict {classe}">{e(bilan['verdict'])}</span> {e(bilan['phrase'][:1].upper() + bilan['phrase'][1:])}.</p>
<h2>2. Synthèse</h2>
<p>{e(bilan['synthese'])}</p>
<h2>3. Indicateurs</h2>
<div class="indicateurs">{html_cartes}</div>
<h2>4. Temps de réponse selon le nombre d'utilisateurs</h2>
{graphique or "<p>Pas assez de paliers joués pour tracer une courbe.</p>"}
<table><tr><th>Utilisateurs</th><th>État</th><th>Moitié des pages en moins de</th><th>95 % des pages en moins de</th>
<th>Demandes en échec</th><th>Pages servies par seconde</th></tr>{rangees}</table>
<h2>5. Pages au dernier palier ({pire['utilisateurs']} utilisateur{'s' if pire['utilisateurs'] > 1 else ''})</h2>
<table><tr><th>Page</th><th>Moitié des réponses en moins de</th><th>95 % en moins de</th><th>Échecs</th></tr>{rangees_pages}</table>
<h2>6. Limites du test</h2>
<ul>{"".join(f"<li>{e(l)}</li>" for l in limites)}</ul>
<h2>7. Recommandations</h2>
<ul>{"".join(f"<li>{e(r)}</li>" for r in recommandations(bilan, pages))}</ul>
<h2>Annexe technique</h2>
<table>{"".join(f"<tr><th>{e(t)}</th><td>{e(str(v))}</td></tr>" for t, v in annexe)}</table>
<h3>Règles du verdict</h3>
<ul><li>Fluide : 95 % des pages répondent en moins de {secondes(SEUIL_RALENTI_MS)}, ou sans dépasser le double du temps à un utilisateur.</li>
<li>Ralentit : ce temps a au moins doublé et dépasse {secondes(SEUIL_RALENTI_MS)}.</li>
<li>Dégradé : il dépasse {secondes(SEUIL_LENT_MS)}, ou plus de {pourcent(ERREURS_DEGRADE)} des demandes échouent.</li>
<li>Rupture : au moins {pourcent(ERREURS_RUPTURE)} des demandes échouent, ou plus de {ARRET_LENT_MS // 1000} s de réponse.</li></ul>
<p class="meta">Rapport généré par Alfred, sans IA : verdict et phrases calculés par des règles fixes.</p>
</body></html>"""
    rapport = dossier / "rapport.html"
    rapport.write_text(document, encoding="utf-8")
    (dossier / "resultats.json").write_text(json.dumps(
        {"url": url, "date": horodatage.isoformat(timespec="seconds"), "contexte": contexte, "bilan": bilan,
         "paliers": paliers, "pages": pages, "remarques": remarques}, ensure_ascii=False, indent=2), encoding="utf-8")
    return rapport


# ---------------------------------------------------------------------------------------
# Site de démonstration qui sature
# ---------------------------------------------------------------------------------------

class _ServeurDemo(http.server.ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True

    def __init__(self, guichets: int, service_s: float, file_max: int):
        self.guichets = threading.Semaphore(guichets)
        self.service_s, self.file_max = service_s, file_max
        self.attente, self.verrou = 0, threading.Lock()
        super().__init__(("127.0.0.1", 0), _PageDemo)

    def handle_error(self, request, client_address):
        pass  # visiteur parti avant la réponse


class _PageDemo(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    PAGES = {"/": ("Accueil", 1.0), "/produits": ("Produits", 1.0), "/recherche": ("Recherche", 1.8), "/contact": ("Contact", 0.5)}

    def log_message(self, *args):
        pass

    def do_GET(self):
        serveur: _ServeurDemo = self.server
        titre, poids = self.PAGES.get(self.path, (None, 0))
        if titre is None:
            return self._repondre(404, "Page absente")
        with serveur.verrou:
            plein = serveur.attente >= serveur.file_max
            if not plein:
                serveur.attente += 1
        if plein:
            return self._repondre(503, "Trop de monde")
        try:
            with serveur.guichets:
                time.sleep(serveur.service_s * poids)
        finally:
            with serveur.verrou:
                serveur.attente -= 1
        liens = "".join(f'<a href="{chemin}">{nom}</a> ' for chemin, (nom, _) in self.PAGES.items())
        self._repondre(200, f"<h1>{titre}</h1><nav>{liens}</nav>")

    def _repondre(self, statut: int, texte: str):
        corps = f'<!DOCTYPE html><meta charset="utf-8"><title>Démo</title>{texte}'.encode()
        self.send_response(statut)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


def lancer_site_demo(guichets: int = 3, service_s: float = 0.09, file_max: int = 42) -> _ServeurDemo:
    """Un site local à 3 guichets : fluide à 25 utilisateurs, il ralentit vers 50 et refuse du monde à 100."""
    serveur = _ServeurDemo(guichets, service_s, file_max)
    threading.Thread(target=serveur.serve_forever, name="demo-tension", daemon=True).start()
    return serveur


# ---------------------------------------------------------------------------------------
# Le test complet
# ---------------------------------------------------------------------------------------

def executer_tension(url: str, utilisateurs: int = MAX_UTILISATEURS, duree_s: int = DUREE_PALIER_S,
                     pages: list[str] | None = None, identifiants: str | None = None, autorise_par: str | None = None,
                     dossier_rapports=DOSSIER_TENSION, journal=print, arret: threading.Event | None = None,
                     suivi=None, pause_s: float = PAUSE_S) -> dict:
    """Repérage, montée par paliers, bilan et rapport. suivi(etat) donne à l'interface l'état lu en direct."""
    url, utilisateurs, duree_s, autorise_par = verifier_demande(url, utilisateurs, duree_s, autorise_par)
    if identifiants and ":" not in identifiants:
        raise ValueError("Identifiants attendus au format utilisateur:motdepasse.")
    arret = arret or threading.Event()
    oublier_les_adresses()
    prevus = paliers_pour(utilisateurs)
    etat = Etat(prevus, duree_s)
    if suivi:
        suivi(etat)
    demo = None
    if url == DEMO:
        demo = lancer_site_demo()
        url = f"http://127.0.0.1:{demo.server_port}/"
        journal("Site de démonstration lancé sur cet ordinateur.")
    try:
        eclaireur = Visiteur(url, identifiants, ssl.create_default_context() if url.startswith("https") else None,
                             compresse=False)
        retenues, remarques = reperer_pages(url, pages, eclaireur)
        eclaireur.fermer()
        etat.pages = [_chemin(p) for p in retenues]
        journal(f"Pages testées : {', '.join(etat.pages)}.")
        horodatage = datetime.now()
        montee = Montee(url, retenues, prevus, duree_s, identifiants, etat, journal, arret, pause_s)
        paliers, raison = montee.lancer()
    finally:
        if demo is not None:
            demo.shutdown()
            demo.server_close()
    if not any(p["demandes"] for p in paliers):
        raise ValueError("Test arrêté avant la première mesure.")
    # Un palier coupé avant d'avoir assez de mesures ne prouve rien : il n'entre pas dans le bilan.
    if raison == "demande" and len(paliers) > 1 and paliers[-1]["demandes"] < 20:
        paliers.pop()
    sature = (centile(montee.retards, 95) or 0) > 100
    bilan = faire_bilan(paliers, raison, prevus, sature)
    lignes_pages = bilan_pages(retenues, montee.mesures, len(paliers) - 1)
    nom = "site de démonstration" if demo else urlsplit(url).netloc.rpartition("@")[2]
    if demo:
        autorisation = "Sans objet : site de démonstration, sur cet ordinateur."
    elif est_local(url):
        autorisation = "Sans objet : site sur cet ordinateur."
    else:
        autorisation = f"Déclarée par la personne qui a lancé le test : {autorise_par}"
    contexte = {"nom": nom, "autorisation": autorisation, "duree_s": duree_s, "pause_s": pause_s, "demo": bool(demo),
                "proxy": eclaireur.proxy is not None}
    dossier = Path(dossier_rapports) / horodatage.strftime("%Y%m%d-%H%M%S")
    rapport = ecrire_rapport(dossier, url, bilan, paliers, lignes_pages, remarques, contexte, horodatage)
    journal(f"Verdict : {bilan['verdict']}, {bilan['phrase']}.")
    return {"bilan": bilan, "phrase": bilan["phrase"], "synthese": bilan["synthese"], "paliers": paliers,
            "pages": lignes_pages, "dossier": dossier, "fichiers": {"rapport": rapport.name}}


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.tension",
                                     description="Test de tension : combien d'utilisateurs simultanés le site supporte-t-il ?")
    parser.add_argument("url", help="adresse du site, ou « demo » pour le site de démonstration qui sature")
    parser.add_argument("--utilisateurs", type=int, default=MAX_UTILISATEURS, help="nombre maximal d'utilisateurs (100 au plus)")
    parser.add_argument("--duree", type=int, default=DUREE_PALIER_S, help="durée d'un palier, en secondes (5 à 60)")
    parser.add_argument("--pages", help="pages à visiter, séparées par des virgules (par défaut : les premiers liens internes)")
    parser.add_argument("--identifiants", help="utilisateur:motdepasse, si le site demande une authentification du navigateur")
    parser.add_argument("--autorise-par", help="qui a autorisé le test (obligatoire si le site n'est pas sur cet ordinateur)")
    parser.add_argument("--ouvrir", action="store_true", help="ouvre le rapport à la fin")
    args = parser.parse_args(arguments)
    pages = [p for p in (args.pages or "").split(",") if p.strip()] or None
    try:
        resultat = executer_tension(args.url, args.utilisateurs, args.duree, pages, args.identifiants, args.autorise_par)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"\n{'Utilisateurs':>12}  {'État':<9} {'95 % en moins de':>17} {'Échecs':>8}")
    for p in resultat["paliers"]:
        print(f"{p['utilisateurs']:>12}  {ETATS[p['etat']][0]:<9} {secondes(p['p95_ms']):>17} {pourcent(p['taux_erreur']):>8}")
    print(f"\n{resultat['synthese']}\n")
    rapport = resultat["dossier"] / resultat["fichiers"]["rapport"]
    print(f"Rapport : {rapport}")
    if args.ouvrir:
        webbrowser.open(rapport.resolve().as_uri())
    return 1 if resultat["bilan"]["verdict"] == "KO" else 0


if __name__ == "__main__":
    sys.exit(main())
