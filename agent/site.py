"""Le site ne s'ouvre pas : le programme le reconnaît à l'ouverture, sans IA, et le dit en mots de testeur.

Vu le 25/12/2026 sur le poste d'un testeur : le cas visait une adresse où rien n'écoutait. L'agent a continué sur
une page vide, trois actions en échec, puis « 3 erreurs de suite » ; avec une vérification dans le lot, le même
test aurait conclu « Échec », comme si l'application avait un défaut. Un site qui ne s'est pas ouvert n'est ni un
échec de l'application ni une affaire de modèle : l'agent s'arrête à la première étape, sans appeler l'IA, et le
bilan dit pourquoi (interruption « site », et la panne : refus, nom, hors_ligne, delai, certificat, https ou autre).
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# La panne, d'après le message du navigateur. Chromium dit net::ERR_..., Firefox NS_ERROR_..., WebKit une phrase.
# L'ordre compte : « Could not connect to …: Connection timed out » est un délai, pas un refus de connexion.
_GENRES = (
    ("certificat", re.compile(r"ERR_CERT_|SEC_ERROR_|SSL_ERROR_BAD_CERT|certificate", re.IGNORECASE)),
    ("https", re.compile(r"ERR_SSL_PROTOCOL_ERROR|SSL_ERROR_RX_RECORD_TOO_LONG", re.IGNORECASE)),
    ("delai", re.compile(r"TIMED_OUT|NET_TIMEOUT|Timeout \d+ ?ms exceeded|timed out", re.IGNORECASE)),
    ("hors_ligne", re.compile(r"ERR_INTERNET_DISCONNECTED|NS_ERROR_OFFLINE|appears to be offline", re.IGNORECASE)),
    ("nom", re.compile(r"ERR_NAME_NOT_RESOLVED|NS_ERROR_UNKNOWN_HOST|hostname could not be found|Could not resolve|"
                       r"Name or service not known", re.IGNORECASE)),
    ("refus", re.compile(r"CONNECTION_REFUSED|Could not connect|Connection refused", re.IGNORECASE)),
)
_VIDES = ("", "about:blank")  # rien d'affiché : la page n'a pas quitté son état de départ
_PREFIXE = re.compile(r"^(?:Erreur Playwright : )?(?:Page\.goto: )?")
MAX_DETAIL = 160


def genre(detail: str) -> str:
    """La panne que dit le message d'erreur de l'ouverture. « autre » : le programme ne la reconnaît pas."""
    for nom, motif in _GENRES:
        if motif.search(detail or ""):
            return nom
    return "autre"


def injoignable(ok: bool, detail: str, affichee: str) -> str | None:
    """La panne si le site ne s'est pas ouvert, sinon None.

    ok, detail : le résultat de l'étape d'ouverture ; affichee : l'adresse que montre le navigateur après elle.
    Une page lente dont le chargement n'en finit pas a échoué aussi, mais elle est affichée : l'agent peut y
    travailler, comme avant. Seule une page restée vide, ou la page d'erreur du navigateur, arrête le test.
    """
    if ok:
        return None
    affichee = (affichee or "").strip()
    if affichee not in _VIDES and not affichee.startswith("chrome-error:"):
        return None
    return genre(detail)


def hote(url: str) -> str:
    """Le site dans l'adresse, avec son port s'il est écrit : « recette.exemple.test:8443 »."""
    return urlsplit(url).netloc or url


def local(url: str) -> bool:
    """L'adresse désigne cet ordinateur : l'application testée y est démarrée, ou pas."""
    return (urlsplit(url).hostname or "") in ("localhost", "127.0.0.1", "::1")


def _court(detail: str) -> str:
    texte = _PREFIXE.sub("", " ".join((detail or "").split())).rstrip(". ")
    return texte if len(texte) <= MAX_DETAIL else texte[:MAX_DETAIL - 1].rstrip() + "…"


def resume(panne: str, url: str, detail: str = "") -> str:
    """La conclusion du test, en une phrase : ce qui s'est passé à l'ouverture."""
    site = hote(url)
    raison = {
        "refus": f"rien ne répond à l'adresse {url} (connexion refusée)",
        "nom": f"le nom « {urlsplit(url).hostname or site} » est introuvable",
        "hors_ligne": "cet ordinateur n'a pas de connexion à Internet",
        "delai": f"{site} n'a pas répondu dans le délai",
        "certificat": f"le navigateur refuse le certificat de sécurité de {site}",
        "https": f"{site} ne répond pas en https à cette adresse",
    }.get(panne) or _court(detail) or url
    return f"Le site ne s'est pas ouvert : {raison}."
