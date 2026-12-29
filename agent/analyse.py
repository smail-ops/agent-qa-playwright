"""Analyse d'un site à partir de son adresse, sans IA et sans rien modifier.

Alfred s'en sert pour proposer des user stories : le modèle reçoit le relevé
de quelques pages (titres, champs, listes, boutons, liens, texte visible), en
texte, données personnelles masquées. Aucune capture d'écran ne part avec lui.
Le relevé est fait par le programme, pas par l'IA : il ne coûte aucune requête.

Sur demande (capture=True), l'analyse garde aussi la capture de chaque page,
pour Oracle : c'est lui qui la regarde, une requête par page, et ses constats
rejoignent le relevé en texte (oracle.regarder_les_pages). La capture est prise
comme pendant un test : données personnelles et mot de passe du compte de test
sous un rectangle noir. Sans cette demande, aucune capture n'est prise.

Prudence :
- seuls les liens du même site sont suivis, jamais ceux qui pourraient changer
  quelque chose (déconnexion, suppression, paiement...) ;
- aucun bouton n'est cliqué et aucun formulaire n'est envoyé, sauf celui de
  connexion quand un compte de test est fourni, et le bouton qui accepte un
  bandeau de cookies (voir cookies.py) ;
- le mot de passe sert seulement à cette connexion : il n'est ni dans le
  relevé, ni envoyé au modèle, ni enregistré.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

from . import cookies
from .browser import Element, observe, vision_screenshot
from .execution import VIEWPORT
from .masquage import mask
from .navigateur import langue
from .oracle import NOM as ORACLE
from .oracle import hauteur_de_capture

MAX_PAGES = 5  # pages analysées au plus, connexion comprise
MAX_TEXT = 1200  # caractères de texte visible gardés par page
MAX_ITEMS = 25  # champs, boutons ou liens gardés par page

# Liens jamais suivis : ils pourraient déconnecter, supprimer, vider un panier, payer...
RISKY = re.compile(
    r"d[ée]connex|logout|log[ -]?out|sign[ -]?out|d[ée]connecter|supprim|delete|remove|retirer|reset|r[ée]initialis|"
    r"vider|annul|cancel|unsubscribe|d[ée]sinscri|d[ée]sabonn|paiement|payer|\bpay\b|checkout|acheter|\bbuy\b",
    re.IGNORECASE,
)
FILES = re.compile(r"\.(pdf|zip|png|jpe?g|gif|svg|webp|mp4|mp3|docx?|xlsx?|pptx?|csv)$", re.IGNORECASE)

# Ce qu'observe() ne relève pas : les titres, les options des listes et l'adresse des liens.
_DETAILS_JS = r"""
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .filter(visible).map((h) => clean(h.innerText)).filter(Boolean).slice(0, 12);
  const options = {};
  document.querySelectorAll('select[data-agent-ref]').forEach((s) => {
    options[s.getAttribute('data-agent-ref')] = Array.from(s.options).map((o) => clean(o.text)).filter(Boolean).slice(0, 12);
  });
  // Un lien en « # » : une ancre s'il mène à un élément de cette page, sinon l'écran d'une application monopage.
  // « #/tickets » et « #!/tickets » sont des écrans, où que soit le lien.
  const ici = location.origin + location.pathname + location.search;
  const ecran = (a) => {
    try {
      const cible = new URL(a.href);
      const nom = decodeURIComponent(cible.hash.slice(1));
      if (!nom) return false;
      if (/^!?\//.test(nom)) return true;
      if (cible.origin + cible.pathname + cible.search !== ici) return false;
      return !(document.getElementById(nom) || document.getElementsByName(nom).length);
    } catch (e) { return false; }
  };
  const links = Array.from(document.querySelectorAll('a[href]')).filter(visible)
    .map((a) => ({text: clean(a.innerText) || clean(a.getAttribute('aria-label')), href: a.href, ecran: ecran(a)}))
    .filter((l) => l.text).slice(0, 80);
  return {headings, options, links};
}
"""

# Le champ de l'identifiant : le dernier champ de saisie placé avant celui du mot de passe.
_LOGIN_JS = r"""
() => {
  const shown = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const password = Array.from(document.querySelectorAll('input[type=password]')).find(shown);
  if (!password) return 'aucun';
  const skip = ['password', 'hidden', 'submit', 'button', 'reset', 'checkbox', 'radio', 'image', 'file'];
  const before = Array.from(document.querySelectorAll('input')).filter((i) =>
    shown(i) && !skip.includes((i.type || '').toLowerCase()) &&
    (i.compareDocumentPosition(password) & Node.DOCUMENT_POSITION_FOLLOWING));
  password.setAttribute('data-agent-login', 'password');
  if (!before.length) return 'sans-identifiant';
  before[before.length - 1].setAttribute('data-agent-login', 'user');
  return 'ok';
}
"""


class AnalysisError(Exception):
    """Le site ne peut pas être analysé : adresse injoignable, page vide..."""


@dataclass
class PageSummary:
    """Ce qu'un testeur relève d'une page en la découvrant."""

    url: str
    title: str
    headings: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    text: str = ""
    vu: list[str] = field(default_factory=list)  # ce qu'Oracle a constaté sur la capture de la page
    regard: str = ""  # pourquoi Oracle n'a rien pu dire de cette page, s'il l'a reçue
    capture: bytes | None = field(default=None, repr=False)  # la capture (JPEG, masquée) gardée pour Oracle : elle ne va nulle part ailleurs

    def to_prompt(self, number: int) -> str:
        lines = [f"Page {number} : {self.title or '(sans titre)'}", f"URL : {self.url}"]
        if self.headings:
            lines.append("Titres : " + " ; ".join(self.headings))
        lines.append("Champs et listes : " + (" ; ".join(self.fields) or "aucun"))
        lines.append("Boutons : " + (" ; ".join(self.buttons) or "aucun"))
        lines.append("Liens : " + (" ; ".join(self.links) or "aucun"))
        lines.append("Texte visible (extrait) : " + (self.text or "(vide)"))
        if self.vu:
            lines.append(f"Vu à l'écran par {ORACLE} : " + " ; ".join(self.vu))
        return "\n".join(lines)


@dataclass
class SiteAnalysis:
    """Le relevé du site : ses premières pages, et ce qu'a donné la connexion."""

    url: str
    pages: list[PageSummary] = field(default_factory=list)
    username: str | None = None  # identifiant du compte de test (jamais le mot de passe)
    login: str = ""  # résultat de la connexion, en une phrase
    logged_in: bool = False
    oracle: str = ""  # le modèle qui a regardé les pages, par exemple « claude (claude-sonnet-5-6) »
    regards: int = 0  # pages dont la capture est partie à Oracle : une requête chacune
    note_oracle: str = ""  # pourquoi Oracle n'a pas regardé toutes les pages (quota, réseau)

    def to_prompt(self) -> str:
        """Le relevé tel que le modèle le reçoit, données personnelles des pages masquées (sauf l'identifiant fourni)."""
        parts = [f"Site analysé : {self.url}", f"Pages analysées : {len(self.pages)}"]
        if self.username:
            parts.append(f"Compte de test : identifiant « {self.username} ». Le mot de passe ne t'est pas communiqué.")
        if self.login:
            parts.append(self.login)
        for number, page in enumerate(self.pages, 1):
            parts += ["", page.to_prompt(number)]
        return mask("\n".join(parts), self.username or "")

    def to_dict(self) -> dict:
        """Résumé pour l'interface : les pages vues, sans les captures. « capture » dit seulement qu'Oracle en a reçu une."""
        return {
            "url": self.url,
            "login": self.login,
            "logged_in": self.logged_in,
            "pages": [{"url": p.url, "title": p.title, "fields": len(p.fields), "buttons": len(p.buttons),
                       "links": len(p.links), "vu": list(p.vu), "regard": p.regard,
                       "capture": bool(self.regards) and p.capture is not None} for p in self.pages],
            "oracle": {"modele": self.oracle, "regards": self.regards, "note": self.note_oracle} if self.oracle else None,
        }


def _key(url: str) -> str:
    """Deux adresses qui ne diffèrent que par la barre finale désignent la même page. Ce qui suit le « # » compte :
    dans une application monopage, c'est l'écran affiché (« #tickets », « #/tickets/3 »). Une simple ancre vers un
    élément de la page est retirée de l'adresse avant d'arriver ici (voir summarize)."""
    base, ecran = urldefrag(url)
    return base.rstrip("/") + (f"#{ecran}" if ecran else "")


SILENCE_MS = 3000  # attente, au plus, que la page ait fini de charger ses données
IMMOBILE_MS = 500  # la page est dessinée quand son contenu n'a pas bougé pendant ce temps
DESSIN_MS = 3000  # attente, au plus, que l'écran soit dessiné


def _attendre_l_ecran(page: Page) -> None:
    """Laisse l'écran se dessiner avant de le relever. Une application monopage remplit sa page après le chargement,
    et change d'écran sans recharger : lue trop tôt, elle est vide, ou montre encore l'écran d'avant."""
    try:
        page.wait_for_load_state("networkidle", timeout=SILENCE_MS)
    except PlaywrightError:
        pass  # une page qui discute sans arrêt avec son serveur : on regarde quand même si elle bouge
    avant = None
    for _ in range(DESSIN_MS // IMMOBILE_MS):
        try:
            maintenant = page.evaluate("document.body ? [document.body.innerText.length, document.querySelectorAll('*').length] : null")
        except PlaywrightError:
            return  # la page est en train de changer : le relevé dira ce qu'il voit
        if maintenant == avant:
            return
        avant = maintenant
        page.wait_for_timeout(IMMOBILE_MS)


def _same_site(url: str, start: str) -> bool:
    a, b = urlsplit(url), urlsplit(start)
    return a.scheme in ("http", "https") and a.netloc.lower() == b.netloc.lower()


def _q(text: str) -> str:
    return f"« {text} »"


def _describe_field(element: Element, options: list[str]) -> str:
    kind = (element.type or "").lower()
    name = _q(element.label())
    if element.tag == "select":
        shown = f" : {', '.join(options)}" if options else ""
        return f"liste {name}{shown}"
    if element.tag == "textarea" or element.editable():
        return f"zone de texte {name}"
    if kind == "password":
        return f"champ mot de passe {name}"
    if kind == "checkbox":
        return f"case à cocher {name}"
    if kind == "radio":
        return f"bouton radio {name}"
    if kind in ("email", "number", "date", "tel", "search", "url"):
        return f"champ {kind} {name}"
    return f"champ {name}"


def _limit(items: list[str]) -> list[str]:
    """Sans doublons, dans l'ordre de la page : trois boutons « Ajouter au panier » donnent « (3 fois) »."""
    counts = Counter(items)
    unique = [item if counts[item] == 1 else f"{item} ({counts[item]} fois)" for item in dict.fromkeys(items)]
    return unique if len(unique) <= MAX_ITEMS else unique[:MAX_ITEMS] + [f"et {len(unique) - MAX_ITEMS} autres"]


def summarize(page: Page, start: str, capture: bool = False, known: str = "",
              secrets: tuple[str, ...] | list[str] = ()) -> tuple[PageSummary, list[str]]:
    """Relevé de la page actuelle, et les adresses des liens à suivre.

    capture : garder aussi la capture de la page pour Oracle, masquée comme pendant un test. known : ce qui peut
    s'y lire (l'identifiant du compte de test) ; secrets : ce qui doit y être caché (son mot de passe).
    """
    observation = observe(page, max_elements=120)
    details = page.evaluate(_DETAILS_JS)
    fields, buttons = [], []
    for element in observation.elements:
        kind = (element.type or "").lower()
        if (element.tag in ("input", "textarea", "select") and kind not in ("submit", "button", "reset", "image")) \
                or element.editable():
            fields.append(_describe_field(element, details["options"].get(str(element.ref), [])))
        elif element.tag != "a":
            buttons.append(_q(element.label()))
    links, to_follow = [], []
    for link in details["links"]:
        # Une ancre désigne la page elle-même : on l'enlève. Un écran d'application monopage garde son « # »
        href = link["href"] if link.get("ecran") else urldefrag(link["href"])[0]
        if not _same_site(href, start):
            links.append(f"{_q(link['text'])} (autre site)")
            continue
        path = urlsplit(href).path or "/"
        ecran = f"#{urlsplit(href).fragment}" if link.get("ecran") else ""
        links.append(f"{_q(link['text'])} ({path}{ecran})")
        if not RISKY.search(link["text"]) and not RISKY.search(href) and not FILES.search(urlsplit(href).path):
            to_follow.append(href)
    text = observation.text if len(observation.text) <= MAX_TEXT else observation.text[:MAX_TEXT] + " [...]"
    shot = None
    if capture:
        try:
            shot = vision_screenshot(page, observation, known, list(secrets), entiere=hauteur_de_capture(page) is not None)
        except PlaywrightError:  # page en train de changer : Oracle ne la verra pas, le relevé en texte reste
            shot = None
    summary = PageSummary(url=page.url, title=observation.title, headings=details["headings"], fields=_limit(fields),
                          buttons=_limit(buttons), links=_limit(links), text=text, capture=shot)
    return summary, to_follow


def login(page: Page, username: str, password: str) -> tuple[bool, str]:
    """Remplit le formulaire de connexion de la page et l'envoie. Renvoie (connecté, phrase pour le relevé)."""
    found = page.evaluate(_LOGIN_JS)
    if found == "aucun":
        return False, "Aucun formulaire de connexion sur la première page : le compte de test n'a pas servi."
    if found == "sans-identifiant":
        return False, "Le formulaire de connexion n'a pas de champ d'identifiant reconnaissable : connexion non tentée."
    before = _key(page.url)
    secret = page.locator("[data-agent-login=password]")
    try:
        page.locator("[data-agent-login=user]").fill(username, timeout=5000)
        secret.fill(password, timeout=5000)
        secret.press("Enter", timeout=5000)
        page.wait_for_load_state("load", timeout=10000)
        page.wait_for_timeout(800)  # une application monopage change d'écran sans recharger
    except PlaywrightError:
        pass
    _attendre_l_ecran(page)  # le serveur répond parfois après plus d'une seconde : le formulaire est encore là
    still_there = False
    try:
        still_there = secret.count() > 0 and secret.first.is_visible()
    except PlaywrightError:
        still_there = False
    if still_there:
        try:
            secret.fill("")  # le mot de passe ne reste pas dans la page
        except PlaywrightError:
            pass
        return False, ("La connexion avec le compte de test a échoué (le formulaire est toujours affiché) : "
                       "seules les pages publiques sont analysées.")
    moved = _key(page.url) != before
    return True, ("Connexion avec le compte de test réussie" + (f" : le site a ouvert {page.url}." if moved else ".")
                  + " Les pages suivantes sont celles d'un utilisateur connecté.")


def explore(page: Page, url: str, username: str | None = None, password: str | None = None, max_pages: int = MAX_PAGES,
            on_page: Callable[[PageSummary], None] | None = None, capture: bool = False) -> SiteAnalysis:
    """Parcourt les premières pages du site, en largeur, sans rien y modifier.

    capture : garder la capture de chaque page pour Oracle (voir summarize). Sinon, aucune capture n'est prise.
    """
    analysis = SiteAnalysis(url=url, username=(username or "").strip() or None)
    queue, seen = [url], set()
    shots = {"capture": capture, "known": analysis.username or "", "secrets": [password] if password else []}

    def add(summary: PageSummary) -> None:
        analysis.pages.append(summary)
        seen.add(_key(summary.url))
        if on_page is not None:
            on_page(summary)

    while queue and len(analysis.pages) < max_pages:
        target = queue.pop(0)
        if _key(target) in seen:
            continue
        seen.add(_key(target))
        try:
            page.goto(target, wait_until="load", timeout=15000)
        except PlaywrightError as exc:
            if not analysis.pages:  # la première page doit s'ouvrir, sinon il n'y a rien à analyser
                detail = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else exc.__class__.__name__
                raise AnalysisError(f"Impossible d'ouvrir {target} : {detail}") from exc
            continue
        _attendre_l_ecran(page)
        if _key(page.url) != _key(target) and _key(page.url) in seen:
            continue  # redirection vers une page déjà vue
        # Un bandeau de cookies couvrirait la page et ses boutons : accepté, comme le ferait un testeur
        cookies.dismiss(page, cookies.WAIT_S if not analysis.pages else 0.0)
        summary, links = summarize(page, url, **shots)
        add(summary)
        if len(analysis.pages) == 1 and analysis.username and password:
            analysis.logged_in, analysis.login = login(page, analysis.username, password)
            if analysis.logged_in:
                _attendre_l_ecran(page)
            if analysis.logged_in and len(analysis.pages) < max_pages:
                summary, links_after = summarize(page, url, **shots)
                add(summary)
                links = links_after + links
        queue += [link for link in links if _key(link) not in seen]
    if not any(page.text or page.fields or page.buttons for page in analysis.pages):
        raise AnalysisError("La page est vide : rien à analyser. Vérifiez l'adresse.")
    return analysis


def analyse_site(url: str, username: str | None = None, password: str | None = None, max_pages: int = MAX_PAGES,
                 headed: bool = False,
                 on_page: Callable[[PageSummary], None] | None = None, capture: bool = False) -> SiteAnalysis:
    """Ouvre un navigateur, analyse le site, puis le referme. capture : garder la capture de chaque page pour Oracle."""
    if not re.fullmatch(r"https?://[^\s/?#]+\S*", url.strip(), flags=re.IGNORECASE):
        raise AnalysisError("L'adresse doit commencer par http:// ou https://, par exemple https://www.saucedemo.com/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        try:
            page = browser.new_page(viewport=VIEWPORT, locale=langue())  # la langue des tests : les mêmes libellés
            return explore(page, url.strip(), username, password, max_pages, on_page, capture)
        finally:
            browser.close()
