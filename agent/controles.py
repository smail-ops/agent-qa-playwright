"""Les contrôles de l'audit d'un site : performance, API, accessibilité, chaos, comparaison d'images.

Aucune IA et aucune dépendance de plus que Playwright. Chaque contrôle renvoie des mesures brutes ;
les règles qui en font des problèmes sont ici aussi, fixes, pour que la même page donne toujours
le même résultat. L'enchaînement, la comparaison et le rapport sont dans agent/audit.py.
"""

from __future__ import annotations

import re
import time
from urllib.parse import parse_qsl, urlsplit

from .tension import _FICHIERS, _LIENS_EXCLUS, Visiteur, centile, meme_site, secondes

DELAI_CHARGEMENT_MS = 45_000
LARGEUR, HAUTEUR, HAUTEUR_MAX = 1280, 800, 4000

PROFILS = {
    "ordinateur": {"libelle": "ordinateur", "contexte": {"viewport": {"width": LARGEUR, "height": HAUTEUR}}},
    "mobile": {
        "libelle": "mobile, réseau lent",
        "contexte": {"viewport": {"width": 412, "height": 839}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True,
                     "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
                                   "Chrome/140.0.0.0 Mobile Safari/537.36"},
        # Réseau et processeur d'un téléphone moyen en 4G lente, comme le font les outils de mesure du marché
        "reseau": {"offline": False, "latency": 150, "downloadThroughput": 1_638_400 / 8, "uploadThroughput": 750_000 / 8},
        "processeur": 4,
    },
}


# ---------------------------------------------------------------------------------------
# Chargement d'une page et mesures de performance
# ---------------------------------------------------------------------------------------

_OBSERVER = """(() => {
  if (window.top !== window) return;
  const m = window.__alfred = { lcp: null, cls: 0, blocage: 0, vider: [] };
  let somme = 0, debut = 0, fin = -1e9;
  const suivre = (type, lire) => {
    try {
      const observateur = new PerformanceObserver(l => l.getEntries().forEach(lire));
      observateur.observe({ type, buffered: true });
      // Le navigateur remet les entrées un peu après coup : la lecture des mesures prend d'abord celles qui attendent
      m.vider.push(() => observateur.takeRecords().forEach(lire));
    } catch {}
  };
  suivre('largest-contentful-paint', e => { m.lcp = e.startTime; });
  suivre('layout-shift', e => {
    // Pas de filtre « après une action de l'utilisateur » : personne ne touche la page ici, et le format mobile
    // simulé passe à tort pour une action pendant la première demi-seconde.
    if (e.startTime - fin < 1000 && e.startTime - debut < 5000) somme += e.value;
    else { somme = e.value; debut = e.startTime; }
    fin = e.startTime;
    m.cls = Math.max(m.cls, somme);
  });
  suivre('longtask', e => { m.blocage += Math.max(0, e.duration - 50); });
})()"""

_LIRE_MESURES = """() => {
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const fcp = performance.getEntriesByName('first-contentful-paint')[0];
  const m = window.__alfred || {};
  (m.vider || []).forEach(vider => vider());
  return { ttfb: nav.responseStart ? Math.round(nav.responseStart) : null, fcp: fcp ? Math.round(fcp.startTime) : null,
           lcp: m.lcp ? Math.round(m.lcp) : null, cls: Math.round((m.cls || 0) * 1000) / 1000,
           blocage: Math.round(m.blocage || 0), charge: nav.loadEventEnd ? Math.round(nav.loadEventEnd) : null };
}"""

# Bon jusqu'à, mauvais au-delà de (seuils publics des Core Web Vitals, et du blocage en laboratoire)
SEUILS = {"lcp": (2500, 4000), "cls": (0.1, 0.25), "blocage": (200, 600), "fcp": (1800, 3000), "ttfb": (800, 1800)}
NOTES = ("Bon", "À améliorer", "Mauvais")
POIDS_LOURD = 3_000_000
FICHIER_LOURD = 500_000


class Chargement:
    """Une page chargée dans un contexte neuf (sans cache), avec ce qui s'est passé sur le réseau."""

    def __init__(self, navigateur, url: str, profil: str = "ordinateur", options: dict | None = None, preparer=None,
                 attendre_calme: bool = True):
        reglages = PROFILS[profil]
        self.url = url
        self.contexte = navigateur.new_context(**reglages["contexte"], **(options or {}), locale="fr-FR")
        self.page = self.contexte.new_page()
        self.statut, self.erreur, self.url_finale = None, None, url
        self.erreurs_js: list[str] = []
        self.console: list[str] = []
        self.echecs: list[str] = []
        self.appels: list[dict] = []  # appels XHR et fetch de la page, avec leurs en-têtes (en mémoire seulement)
        self.fichiers: dict[str, dict] = {}
        self.page.on("pageerror", lambda exc: self.erreurs_js.append(str(exc)))
        self.page.on("console", lambda msg: self.console.append(msg.text) if msg.type == "error" else None)
        self.page.on("requestfailed", lambda req: self.echecs.append(f"{req.url} : {req.failure}"))
        self.page.on("response", self._reponse)
        self.page.on("dialog", lambda dialogue: dialogue.dismiss())
        self.page.add_init_script(_OBSERVER)
        cdp = self.contexte.new_cdp_session(self.page)
        cdp.send("Network.enable")
        cdp.on("Network.responseReceived", lambda e: self.fichiers.setdefault(
            e["requestId"], {"url": e["response"]["url"], "type": e.get("type", ""), "octets": 0}))
        cdp.on("Network.loadingFinished", self._fini)
        if "reseau" in reglages:
            cdp.send("Network.emulateNetworkConditions", reglages["reseau"])
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": reglages["processeur"]})
        if preparer:
            preparer(self.page)
        try:
            reponse = self.page.goto(url, wait_until="load" if attendre_calme else "domcontentloaded",
                                     timeout=DELAI_CHARGEMENT_MS)
            self.statut = reponse.status if reponse else None
            self.url_finale = self.page.url
            if attendre_calme:
                try:
                    self.page.wait_for_load_state("networkidle", timeout=4_000)
                except Exception:  # page qui discute sans arrêt avec son serveur
                    pass
                self.page.wait_for_timeout(400)
        except Exception as exc:  # délai dépassé, adresse introuvable, certificat...
            self.erreur = (str(exc).strip().splitlines() or [exc.__class__.__name__])[0]

    def _fini(self, evenement: dict) -> None:
        fichier = self.fichiers.get(evenement["requestId"])
        if fichier is not None:
            fichier["octets"] = int(evenement.get("encodedDataLength") or 0)

    def _reponse(self, reponse) -> None:
        requete = reponse.request
        if requete.resource_type in ("xhr", "fetch"):
            self.appels.append({"url": requete.url, "methode": requete.method, "statut": reponse.status,
                                "entetes": dict(requete.headers)})
        elif requete.resource_type != "document" and reponse.status >= 400:
            self.echecs.append(f"{reponse.url} : HTTP {reponse.status}")

    @property
    def ok(self) -> bool:
        return self.erreur is None and self.statut is not None and self.statut < 400

    def mesures(self) -> dict:
        lues = self.page.evaluate(_LIRE_MESURES)
        poids = sorted(self.fichiers.values(), key=lambda f: -f["octets"])
        lues.update(poids=sum(f["octets"] for f in poids), requetes=len(poids),
                    lourds=[{"nom": _nom_fichier(f["url"]), "type": f["type"], "octets": f["octets"]}
                            for f in poids[:5] if f["octets"] > 50_000])
        return lues

    def fermer(self) -> None:
        self.contexte.close()


def _nom_fichier(url: str) -> str:
    morceaux = urlsplit(url)
    if morceaux.scheme == "data":
        return "image intégrée à la page"
    return (morceaux.path.rsplit("/", 1)[-1] or morceaux.path or morceaux.netloc)[:80]


def mediane_mesures(series: list[dict]) -> dict:
    """La médiane de chaque mesure sur plusieurs chargements : un chargement isolé varie trop."""
    resultat = {}
    for cle in ("ttfb", "fcp", "lcp", "cls", "blocage", "charge", "poids", "requetes"):
        valeurs = [s[cle] for s in series if s.get(cle) is not None]
        resultat[cle] = centile(valeurs, 50)
    resultat["lourds"] = series[0]["lourds"] if series else []
    return resultat


def niveau(mesure: str, valeur) -> int | None:
    """0 bon, 1 à améliorer, 2 mauvais."""
    if valeur is None:
        return None
    bon, mauvais = SEUILS[mesure]
    return 0 if valeur <= bon else 1 if valeur <= mauvais else 2


def note_page(mesures: dict) -> str:
    """La pire des trois mesures qui comptent pour l'utilisateur : affichage, stabilité, réactivité."""
    principal = "lcp" if mesures.get("lcp") is not None else "fcp"
    niveaux = [n for n in (niveau(principal, mesures.get(principal)), niveau("cls", mesures.get("cls")),
                           niveau("blocage", mesures.get("blocage"))) if n is not None]
    return NOTES[max(niveaux)] if niveaux else "Non mesuré"


def problemes_front(profil: str, mesures: dict) -> list[dict]:
    libelle = PROFILS[profil]["libelle"]
    textes = {"lcp": lambda v: (f"Le contenu principal met {secondes(v)} à s'afficher ({libelle}).", f"Moins de {secondes(SEUILS['lcp'][0])}."),
              "cls": lambda v: (f"La page bouge pendant le chargement, score {str(v).replace('.', ',')} ({libelle}).", "Un score de 0,1 au plus."),
              "blocage": lambda v: (f"La page reste figée {secondes(v)} pendant le chargement ({libelle}).", f"Moins de {secondes(SEUILS['blocage'][0])}.")}
    problemes = []
    for mesure, texte in textes.items():
        n = niveau(mesure, mesures.get(mesure))
        if n:
            constat, attendu = texte(mesures[mesure])
            problemes.append({"regle": f"{mesure}-{profil}", "gravite": "Majeure" if n == 2 else "Mineure",
                              "constat": constat, "attendu": attendu})
    if profil == "ordinateur" and (mesures.get("poids") or 0) > POIDS_LOURD:
        problemes.append({"regle": "poids", "gravite": "Mineure", "constat": f"La page pèse {octets(mesures['poids'])}.",
                          "attendu": f"Moins de {octets(POIDS_LOURD)}."})
    return problemes


def octets(n) -> str:
    if n is None:
        return "n/a"
    if n >= 1_000_000:
        return f"{n / 1e6:.1f} Mo".replace(".", ",")
    return f"{n / 1000:.0f} ko"


# ---------------------------------------------------------------------------------------
# Liens internes, tels que la page les affiche (sites en JavaScript compris)
# ---------------------------------------------------------------------------------------

def liens_internes(page, url: str) -> list[str]:
    liens = page.evaluate("() => Array.from(document.querySelectorAll('a[href]'), a => a.href)")
    trouves = []
    for lien in liens:
        lien = lien.split("#")[0]
        morceaux = urlsplit(lien)
        if (morceaux.scheme in ("http", "https") and meme_site(lien, url) and not morceaux.query
                and not _FICHIERS.search(morceaux.path) and not _LIENS_EXCLUS.search(morceaux.path)):
            trouves.append(lien)
    return list(dict.fromkeys(trouves))


# ---------------------------------------------------------------------------------------
# Benchmark back : les lectures d'API de la page, rejouées
# ---------------------------------------------------------------------------------------

REPETITIONS_API = 20
MAX_API = 10
_ENTETES_EXCLUS = {"host", "cookie", "content-length", "accept-encoding", "connection", "user-agent"}


def meme_famille(hote_a: str | None, hote_b: str | None) -> bool:
    """api.site.fr et www.site.fr vont ensemble ; un service d'audience ou de publicité, non."""
    if not hote_a or not hote_b:
        return False
    if hote_a == hote_b:
        return True
    if re.fullmatch(r"[\d.]+", hote_a) or re.fullmatch(r"[\d.]+", hote_b):
        return False
    a, b = hote_a.split(".")[-2:], hote_b.split(".")[-2:]
    return len(a) == 2 and a == b and len(".".join(a)) > 6  # « co.uk » ou « gouv.fr » ne suffisent pas


def nom_api(url: str) -> str:
    """Le chemin et le nom des paramètres : leurs valeurs peuvent être personnelles, elles restent hors du rapport."""
    morceaux = urlsplit(url)
    parametres = sorted({nom for nom, _ in parse_qsl(morceaux.query, keep_blank_values=True)})
    return (morceaux.path or "/") + (f"?{'&'.join(parametres)}" if parametres else "")


def lectures(appels: list[dict], url_page: str) -> tuple[list[dict], int]:
    """Les appels GET réussis du site, sans doublon, et le nombre d'écritures laissées de côté."""
    hote = urlsplit(url_page).hostname
    retenus, ecritures = {}, 0
    for appel in appels:
        if not meme_famille(urlsplit(appel["url"]).hostname, hote):
            continue
        if appel["methode"] != "GET":
            ecritures += 1
        elif appel["statut"] < 400 and not _LIENS_EXCLUS.search(appel["url"]):
            retenus.setdefault(nom_api(appel["url"]), appel)
    return list(retenus.values()), ecritures


def mesurer_api(appel: dict, identifiants: str | None, cookies: list[dict], repetitions: int = REPETITIONS_API,
                arret=None) -> dict:
    """Rejoue une lecture, une demande après l'autre : 20 visites normales, pas un test de tension."""
    import ssl
    url = appel["url"]
    visiteur = Visiteur(url, identifiants, ssl.create_default_context() if url.startswith("https") else None)
    visiteur.entetes.update({nom: valeur for nom, valeur in appel.get("entetes", {}).items()
                             if nom.lower() not in _ENTETES_EXCLUS and not nom.startswith(":")})
    visiteur.cookies = {c["name"]: c["value"] for c in cookies}
    temps, erreurs = [], {}
    for numero in range(repetitions + 1):
        if arret is not None and arret.is_set():
            break
        debut = time.perf_counter()
        _, erreur, _, _ = visiteur.ouvrir(url)
        duree = (time.perf_counter() - debut) * 1000
        if erreur:
            erreurs[erreur] = erreurs.get(erreur, 0) + 1
            if sum(erreurs.values()) >= 5:  # inutile d'insister sur une API en panne
                break
        elif numero:  # la première demande ouvre la connexion : elle ne compte pas
            temps.append(duree)
        time.sleep(0.05)
    visiteur.fermer()
    mesure = {"nom": nom_api(url), "type": appel.get("type", "API"), "mesures": len(temps), "erreurs": sum(erreurs.values()),
              "types_erreur": erreurs}
    for cle, rang in (("mediane", 50), ("p95", 95)):
        valeur = centile(temps, rang)
        mesure[cle] = None if valeur is None else round(valeur)
    mesure["max"] = round(max(temps)) if temps else None
    mesure["etat"] = etat_api(mesure)
    return mesure


def etat_api(m: dict) -> str:
    if m["erreurs"]:
        return "En erreur"
    if m["p95"] is None:
        return "Non mesuré"
    if m["p95"] > 1000:
        return "Lent"
    if m["p95"] > 300 and m["p95"] >= 3 * max(m["mediane"], 1):
        return "Irrégulier"
    return "Rapide" if m["p95"] <= 300 else "Correct"


def probleme_api(m: dict) -> dict | None:
    if m["etat"] == "En erreur":
        cause = next(iter(m["types_erreur"]))
        return {"gravite": "Majeure", "constat": f"{m['nom']} échoue {m['erreurs']} fois quand on la redemande ({cause}).",
                "attendu": "La même demande réussit à chaque fois."}
    if m["etat"] == "Lent":
        return {"gravite": "Majeure" if m["mediane"] > 2000 else "Mineure",
                "constat": f"{m['nom']} répond lentement : {secondes(m['p95'])} pour 95 % des demandes.", "attendu": "Moins de 1 s."}
    if m["etat"] == "Irrégulier":
        return {"gravite": "Mineure", "constat": f"{m['nom']} est irrégulière : {secondes(m['mediane'])} en général, "
                                                 f"mais jusqu'à {secondes(m['p95'])}.", "attendu": "Un temps de réponse stable."}
    return None


# ---------------------------------------------------------------------------------------
# Accessibilité
# ---------------------------------------------------------------------------------------

REGLES_A11Y = {
    "piege-clavier": ("Bloquante", "12.9", "Le clavier reste coincé sur un élément", "La touche Tab permet toujours de continuer."),
    "image-sans-texte": ("Majeure", "1.1", "Image sans texte de remplacement", "Un attribut alt, vide si l'image est décorative."),
    "champ-sans-etiquette": ("Majeure", "11.1", "Champ de formulaire sans étiquette", "Une étiquette liée à chaque champ."),
    "bouton-sans-nom": ("Majeure", "11.9", "Bouton sans intitulé", "Un texte ou un aria-label sur chaque bouton."),
    "lien-sans-nom": ("Majeure", "6.2", "Lien sans intitulé", "Un texte dans chaque lien."),
    "clavier-impossible": ("Majeure", "7.3", "Élément cliquable inaccessible au clavier", "Un vrai bouton, ou un élément atteignable avec Tab."),
    "contraste": ("Majeure", "3.2", "Texte trop peu contrasté", "Un contraste de 4,5 au moins (3 pour les grands textes)."),
    "focus-invisible": ("Majeure", "10.7", "On ne voit pas où se trouve le clavier", "Un contour visible sur l'élément sélectionné."),
    "langue": ("Mineure", "8.3", "Langue de la page non indiquée", "Un attribut lang sur la balise html."),
    "titre-page": ("Mineure", "8.5", "Page sans titre", "Un titre de page (balise title)."),
    "titre-principal": ("Mineure", "9.1", "Aucun titre principal (h1)", "Un titre h1 qui résume la page."),
    "niveaux-titres": ("Mineure", "9.1", "Niveau de titre sauté", "Des titres qui se suivent : h1, h2, h3."),
    "cadre-sans-titre": ("Mineure", "2.1", "Cadre (iframe) sans titre", "Un attribut title sur chaque cadre."),
    "zoom-bloque": ("Majeure", "10.4", "Zoom bloqué sur mobile", "Ne pas interdire l'agrandissement dans la balise viewport."),
}

_OUTILS_JS = """
  const chemin = e => {
    if (e.id && !/\\d{3,}/.test(e.id)) return '#' + e.id;
    const morceaux = [];
    for (let n = e; n && n.nodeType === 1 && morceaux.length < 4 && n !== document.body; n = n.parentElement) {
      if (n !== e && n.id && !/\\d{3,}/.test(n.id)) { morceaux.unshift('#' + n.id); break; }
      const freres = n.parentElement ? Array.from(n.parentElement.children).filter(f => f.tagName === n.tagName) : [n];
      morceaux.unshift(n.tagName.toLowerCase() + (freres.length > 1 ? `:nth-of-type(${freres.indexOf(n) + 1})` : ''));
    }
    return morceaux.join(' > ') || e.tagName.toLowerCase();
  };
"""

_A11Y = "() => {" + _OUTILS_JS + r"""
  const trouves = {};
  const signaler = (regle, e, extrait) => {
    const r = trouves[regle] || (trouves[regle] = { nombre: 0, exemples: [] });
    r.nombre++;
    if (r.exemples.length < 5) r.exemples.push({ element: e ? chemin(e) : '', extrait: (extrait || '').replace(/\s+/g, ' ').trim().slice(0, 90) });
  };
  const visible = e => {
    if (e.closest('[aria-hidden="true"], [hidden]')) return false;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility === 'visible' && s.display !== 'none';
  };
  const texteDe = ids => (ids || '').split(/\s+/).map(i => (document.getElementById(i) || {}).textContent || '').join(' ').trim();
  const nom = e => {
    const direct = texteDe(e.getAttribute('aria-labelledby')) || (e.getAttribute('aria-label') || '').trim()
      || (e.innerText || e.textContent || '').trim() || (e.getAttribute('title') || '').trim();
    if (direct) return direct;
    for (const i of e.querySelectorAll('img[alt], svg title, [aria-label]')) {
      const t = (i.getAttribute('alt') || i.getAttribute('aria-label') || i.textContent || '').trim();
      if (t) return t;
    }
    return '';
  };

  if (!(document.documentElement.getAttribute('lang') || '').trim()) signaler('langue', null, '<html>');
  if (!document.title.trim()) signaler('titre-page', null, '<title>');
  const viewport = (document.querySelector('meta[name=viewport]') || {}).content || '';
  if (/user-scalable\s*=\s*(no|0)/i.test(viewport) || /maximum-scale\s*=\s*1(\.0*)?\s*(,|$)/i.test(viewport)) signaler('zoom-bloque', null, viewport);

  for (const i of document.querySelectorAll('img')) {
    if (!visible(i) || i.hasAttribute('alt') || i.getAttribute('role') === 'presentation' || i.getAttribute('role') === 'none') continue;
    if (!(i.getAttribute('aria-label') || texteDe(i.getAttribute('aria-labelledby')) || i.title)) signaler('image-sans-texte', i, i.currentSrc.startsWith('data:') ? 'image intégrée' : i.currentSrc.split('/').pop().split('?')[0]);
  }
  for (const f of document.querySelectorAll('iframe')) if (visible(f) && !(f.title || f.getAttribute('aria-label'))) signaler('cadre-sans-titre', f, f.src);
  for (const c of document.querySelectorAll('input, select, textarea')) {
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(c.type) || !visible(c)) continue;
    const etiquette = Array.from(c.labels || []).map(l => l.textContent.trim()).join(' ').trim();
    if (!(etiquette || c.getAttribute('aria-label') || texteDe(c.getAttribute('aria-labelledby')) || c.title)) signaler('champ-sans-etiquette', c, c.placeholder || c.name || c.type);
  }
  for (const b of document.querySelectorAll('button, [role=button], input[type=submit], input[type=button], input[type=image]')) {
    if (!visible(b)) continue;
    const n = b.tagName === 'INPUT' ? (b.value || b.alt || b.getAttribute('aria-label') || b.title || (b.type === 'submit' ? 'Envoyer' : '')) : nom(b);
    if (!n) signaler('bouton-sans-nom', b, b.outerHTML);
  }
  for (const a of document.querySelectorAll('a[href]')) if (visible(a) && !nom(a)) signaler('lien-sans-nom', a, a.getAttribute('href'));
  for (const e of document.querySelectorAll('[onclick], [role=button], [role=link]')) {
    if (!visible(e) || e.matches('a[href], button, input, select, textarea, label, summary, option, body, html, [tabindex]')) continue;
    if (e.closest('a[href], button, label') || e.querySelector('a[href], button, input, select, textarea')) continue;
    signaler('clavier-impossible', e, e.innerText || e.outerHTML);
  }

  const titres = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6')).filter(visible);
  if (!titres.some(t => t.tagName === 'H1')) signaler('titre-principal', null, '');
  titres.reduce((avant, t) => { const n = +t.tagName[1]; if (avant && n > avant + 1) signaler('niveaux-titres', t, `h${avant} puis h${n} : ${t.innerText}`); return n; }, 0);

  // Contraste : seulement sur un fond uni, sinon la mesure n'aurait pas de sens
  const pinceau = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
  const connues = new Map();
  const couleur = c => {
    if (!connues.has(c)) { pinceau.clearRect(0, 0, 1, 1); pinceau.fillStyle = c; pinceau.fillRect(0, 0, 1, 1); const d = pinceau.getImageData(0, 0, 1, 1).data; connues.set(c, [d[0], d[1], d[2], d[3] / 255]); }
    return connues.get(c);
  };
  const poser = (dessus, dessous) => [0, 1, 2].map(i => dessus[i] * dessus[3] + dessous[i] * (1 - dessus[3])).concat(1);
  const lumiere = c => { const [r, v, b] = c.slice(0, 3).map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * v + .0722 * b; };
  const recouvre = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  let nonMesures = 0;
  const vus = new Set();
  const marcheur = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (marcheur.nextNode()) {
    const e = marcheur.currentNode.parentElement;
    if (!e || vus.has(e) || !marcheur.currentNode.textContent.trim() || e.matches('script, style, noscript, option, title') || !visible(e)) continue;
    vus.add(e);
    if (e.closest('[disabled], [aria-disabled=true], svg')) continue;
    const s = getComputedStyle(e), cadre = e.getBoundingClientRect();
    const fonds = [];
    let mesurable = true, fini = false;
    for (let n = e; n; n = n.parentElement) {
      const sn = getComputedStyle(n);
      if (sn.backgroundImage !== 'none' || +sn.opacity < 1 || (sn.backgroundClip || '').includes('text')) { mesurable = false; break; }
      if (n !== e && Array.from(n.children).some(f => f.matches('img, picture, video, canvas') && recouvre(f.getBoundingClientRect(), cadre))) { mesurable = false; break; }
      const f = couleur(sn.backgroundColor);
      if (f[3] > 0) fonds.push(f);
      if (f[3] === 1) { fini = true; break; }
    }
    if (!mesurable) { nonMesures++; continue; }
    if (!fini) fonds.push([255, 255, 255, 1]);
    const fond = fonds.reduceRight((dessous, dessus) => dessous ? poser(dessus, dessous) : dessus, null);
    const encre = poser(couleur(s.color), fond);
    const a = lumiere(encre), b = lumiere(fond);
    const rapport = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    const taille = parseFloat(s.fontSize), grand = taille >= 24 || (taille >= 18.66 && +s.fontWeight >= 700);
    if (rapport < (grand ? 3 : 4.5) - .005) signaler('contraste', e, `${rapport.toFixed(1).replace('.', ',')} : ${marcheur.currentNode.textContent}`);
  }
  return { trouves, non_mesures: nonMesures };
}"""

_PREPARER_CLAVIER = "() => {" + _OUTILS_JS + """
  const lire = e => { const s = getComputedStyle(e); return [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.borderColor, s.borderWidth, s.backgroundColor, s.color, s.textDecorationLine, s.transform].join('|'); };
  const avant = new Map();
  const atteignables = Array.from(document.querySelectorAll('a[href], button, input, select, textarea, summary, [tabindex]'))
    .filter(e => !e.disabled && e.tabIndex >= 0 && e.type !== 'hidden' && e.getClientRects().length && getComputedStyle(e).visibility === 'visible');
  for (const e of atteignables) avant.set(e, lire(e));
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  window.__alfredFocus = () => {
    let e = document.activeElement;
    if (!e || e === document.body || e === document.documentElement) return null;
    const s = getComputedStyle(e);
    const contour = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
    return { element: chemin(e), cadre: e.tagName === 'IFRAME', visible: contour || !avant.has(e) || avant.get(e) !== lire(e), texte: (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 60) };
  };
  return atteignables.length;
}"""


def controler_accessibilite(page, max_tab: int = 40) -> dict:
    """Contrôles automatiques, puis un parcours au clavier avec la touche Tab. À lancer sur une page déjà chargée."""
    resultat = page.evaluate(_A11Y)
    trouves = resultat["trouves"]
    nombre = page.evaluate(_PREPARER_CLAVIER)
    parcours, caches = [], {}
    for _ in range(min(max_tab, nombre + 2)):
        page.keyboard.press("Tab")
        page.wait_for_timeout(30)
        focus = page.evaluate("() => window.__alfredFocus ? window.__alfredFocus() : null")
        if focus is None:
            if parcours:
                break  # sortie de la page : tout a été parcouru
            continue
        parcours.append(focus)
        if not focus["visible"] and not focus["cadre"]:
            caches.setdefault(focus["element"], focus["texte"])
        derniers = parcours[-4:]
        if len(derniers) == 4 and len({f["element"] for f in derniers}) == 1 and nombre > 1 and not focus["cadre"]:
            trouves["piege-clavier"] = {"nombre": 1, "exemples": [{"element": focus["element"], "extrait": focus["texte"]}]}
            break
    if caches:
        trouves["focus-invisible"] = {"nombre": len(caches), "exemples": [{"element": e, "extrait": t} for e, t in list(caches.items())[:5]]}
    return {"trouves": trouves, "non_mesures": resultat["non_mesures"], "tabulations": len(parcours)}


def problemes_a11y(resultat: dict) -> list[dict]:
    problemes = []
    for regle, r in resultat["trouves"].items():
        gravite, critere, constat, attendu = REGLES_A11Y[regle]
        nombre = f" ({r['nombre']} fois)" if r["nombre"] > 1 else ""
        problemes.append({"regle": regle, "gravite": gravite, "constat": f"{constat}{nombre}.", "attendu": attendu,
                          "nombre": r["nombre"], "critere": critere, "exemples": r["exemples"]})
    return problemes


# ---------------------------------------------------------------------------------------
# Chaos : que voit l'utilisateur quand une API tombe ?
# ---------------------------------------------------------------------------------------

SCENARIOS = {"panne": "Les API répondent une erreur 500", "coupure": "Les API ne répondent plus", "lenteur": "Les API sont très lentes"}
_MESSAGE = re.compile(r"erreur|indisponible|impossible|r[ée]essay|probl[èe]me|momentan|[ée]chou|hors ligne|en panne|d[ée]sol|"
                      r"\berror\b|unavailable|try again|went wrong|failed|offline|sorry|oops", re.I)
_TECHNIQUE = re.compile(r"\bundefined\b|\[object Object\]|\bNaN\b|TypeError|SyntaxError|Traceback|Exception\b|Unexpected token|"
                        r"Failed to fetch|\bnull\b|status code")
_ATTENTE = """() => {
  const visible = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility === 'visible'; };
  const signes = '[aria-busy=true], [role=progressbar], progress, [class*=spinner i], [class*=loader i], [class*=loading i], [class*=skeleton i], [class*=chargement i]';
  return Array.from(document.querySelectorAll(signes)).some(visible) || /chargement|loading|patientez|please wait/i.test(document.body ? document.body.innerText : '');
}"""
_TEXTE = "() => document.body ? document.body.innerText : ''"

EFFETS = {  # effet -> (note, gravité du problème, phrase)
    "message": ("Bon", None, "Un message prévient l'utilisateur."),
    "sans-effet": ("Bon", None, "La page reste utilisable, rien ne manque."),
    "indicateur": ("Bon", None, "Un signe de chargement s'affiche pendant l'attente."),
    "sans-indicateur": ("À améliorer", "Mineure", "Rien n'indique que la page charge, elle semble incomplète."),
    "technique": ("À améliorer", "Mineure", "L'utilisateur voit un message technique incompréhensible."),
    "silence": ("Mauvais", "Majeure", "Une partie du contenu manque, sans aucun message."),
    "plantage": ("Mauvais", "Majeure", "La page plante (erreur JavaScript) sans prévenir l'utilisateur."),
    "page-blanche": ("Mauvais", "Majeure", "L'utilisateur voit une page blanche."),
}


def _lignes(texte: str) -> set[str]:
    return {ligne.strip() for ligne in texte.splitlines() if ligne.strip()}


def juger_effet(reference: str, obtenu: str, nouvelles_erreurs: list[str]) -> str:
    """Compare le texte visible avec celui d'une visite normale."""
    if len(obtenu.strip()) < max(15, 0.05 * len(reference.strip())):
        return "page-blanche"
    nouvelles = _lignes(obtenu) - _lignes(reference)
    ajout = "\n".join(nouvelles)
    if _TECHNIQUE.search(ajout):
        return "technique"
    if _MESSAGE.search(ajout):
        return "message"
    perdues = _lignes(reference) - _lignes(obtenu)
    if nouvelles_erreurs and perdues:
        return "plantage"
    return "silence" if perdues else "sans-effet"


def _coupeur(scenario: str, hote: str | None, touchees: list, retenues: list):
    """La fonction qui casse les API du site. Un seul paramètre : Playwright en remplirait un second avec la requête."""
    def intercepter(route):
        requete = route.request
        if requete.resource_type not in ("xhr", "fetch") or not meme_famille(urlsplit(requete.url).hostname, hote):
            return route.continue_()
        touchees.append(requete.url)
        if scenario == "panne":
            return route.fulfill(status=500, content_type="application/json", body='{"error": "panne simulée"}',
                                 headers={"Access-Control-Allow-Origin": "*"})
        if scenario == "coupure":
            return route.abort("connectionfailed")
        retenues.append(route)  # lenteur : la demande attend
    return intercepter


def tester_chaos(navigateur, url: str, options: dict, reference: str, erreurs_reference: list[str], scenarios=SCENARIOS,
                 capture=None) -> list[dict]:
    """Rejoue la page en coupant ses API, dans le navigateur de test uniquement : le vrai serveur n'est pas touché."""
    hote = urlsplit(url).hostname
    resultats = []
    for scenario in scenarios:
        retenues, touchees = [], []

        coupeur = _coupeur(scenario, hote, touchees, retenues)
        essai = Chargement(navigateur, url, "ordinateur", options, preparer=lambda page: page.route("**/*", coupeur),  # noqa: B023 (appelée dans ce tour de boucle)
                           attendre_calme=False)
        try:
            if essai.erreur:
                continue
            essai.page.wait_for_timeout(1_500 if scenario == "lenteur" else 2_000)
            texte = essai.page.evaluate(_TEXTE)
            nouvelles = [e for e in essai.erreurs_js if e not in erreurs_reference]
            if scenario == "lenteur":
                if essai.page.evaluate(_ATTENTE):
                    effet = "indicateur"
                elif _lignes(reference) - _lignes(texte):
                    effet = "sans-indicateur"
                else:
                    effet = "sans-effet"
            else:
                effet = juger_effet(reference, texte, nouvelles)
            if not touchees:
                continue  # la page n'appelle pas d'API au chargement : rien à casser
            note, gravite, phrase = EFFETS[effet]
            image = capture(essai.page, scenario) if capture and gravite else None
            resultats.append({"scenario": scenario, "effet": effet, "note": note, "gravite": gravite, "phrase": phrase,
                              "apis": len(set(touchees)), "capture": image, "erreur_js": nouvelles[0][:200] if nouvelles else None})
        finally:
            for route in retenues:
                try:
                    route.abort()
                except Exception:  # page déjà partie
                    pass
            essai.page.unroute_all(behavior="ignoreErrors")
            essai.fermer()
    return resultats


# ---------------------------------------------------------------------------------------
# Images : capture stable et comparaison dans le navigateur (sans bibliothèque d'images)
# ---------------------------------------------------------------------------------------

BLOC = 16

_COMPARER = """async ({ avant, apres, masque, bloc }) => {
  const charger = src => new Promise((ok, ko) => { const i = new Image(); i.onload = () => ok(i); i.onerror = ko; i.src = src; });
  const [a, b] = await Promise.all([charger(avant), charger(apres)]);
  const L = Math.max(a.width, b.width), H = Math.max(a.height, b.height);
  const lire = image => { const c = new OffscreenCanvas(L, H), x = c.getContext('2d', { willReadFrequently: true }); x.fillStyle = '#f0f'; x.fillRect(0, 0, L, H); x.drawImage(image, 0, 0); return x.getImageData(0, 0, L, H).data; };
  const da = lire(a), db = lire(b);
  const colonnes = Math.ceil(L / bloc), lignes = Math.ceil(H / bloc), exclus = new Set(masque), changes = [];
  for (let y = 0; y < lignes; y++) for (let x = 0; x < colonnes; x++) {
    if (exclus.has(y * colonnes + x)) continue;
    let n = 0;
    for (let j = y * bloc; j < Math.min(H, (y + 1) * bloc); j++) for (let i = x * bloc; i < Math.min(L, (x + 1) * bloc); i++) {
      const p = 4 * (j * L + i);
      if (Math.abs(da[p] - db[p]) > 32 || Math.abs(da[p + 1] - db[p + 1]) > 32 || Math.abs(da[p + 2] - db[p + 2]) > 32) n++;
    }
    if (n >= 6) changes.push(y * colonnes + x);
  }
  const dessiner = async (image, surligner) => {
    const echelle = Math.min(1, 640 / L), c = new OffscreenCanvas(Math.round(L * echelle), Math.round(H * echelle)), x = c.getContext('2d');
    x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.scale(echelle, echelle); x.drawImage(image, 0, 0);
    if (surligner) { x.fillStyle = 'rgba(224, 30, 90, .35)'; for (const k of changes) x.fillRect((k % colonnes) * bloc, Math.floor(k / colonnes) * bloc, bloc, bloc); }
    const octets = new Uint8Array(await (await c.convertToBlob({ type: 'image/jpeg', quality: .72 })).arrayBuffer());
    let s = ''; for (const o of octets) s += String.fromCharCode(o);
    return 'data:image/jpeg;base64,' + btoa(s);
  };
  return { changes, total: colonnes * lignes, avant: changes.length ? await dessiner(a, false) : null, apres: changes.length ? await dessiner(b, true) : null };
}"""


def capturer(page) -> bytes:
    """La page entière (4000 pixels au plus), images différées chargées, animations figées."""
    page.evaluate("""async () => {
      for (let y = 0; y < Math.min(document.documentElement.scrollHeight, 4000); y += 600) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
      window.scrollTo(0, 0);
    }""")
    page.wait_for_timeout(300)
    hauteur = page.evaluate("() => document.documentElement.scrollHeight")
    return page.screenshot(full_page=True, animations="disabled", caret="hide", type="png",
                           clip={"x": 0, "y": 0, "width": LARGEUR, "height": max(HAUTEUR, min(hauteur, HAUTEUR_MAX))})


def comparer_images(page, avant: bytes, apres: bytes, masque: list[int] | None = None) -> dict:
    """Les blocs de 16 pixels qui ont changé, hors zones qui bougent toutes seules (carrousel, publicité, heure)."""
    import base64
    url = lambda image: "data:image/png;base64," + base64.b64encode(image).decode("ascii")  # noqa: E731
    return page.evaluate(_COMPARER, {"avant": url(avant), "apres": url(apres), "masque": masque or [], "bloc": BLOC})
