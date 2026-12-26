"""Les « cerveaux » de l'agent : Gemini, Claude, ou un faux modèle pour les tests.

Gemini et Claude sont appelés directement par leur API REST, avec la
bibliothèque standard de Python (urllib). Chaque fournisseur expose les mêmes
méthodes : next_action() pour l'agent, complete() pour une demande libre
(diagnostic, user stories, cas de test). L'agent peut changer de modèle sans
changer de code. Les deux acceptent des images : c'est ainsi qu'Oracle, l'agent
de vision, reçoit la capture d'écran à regarder (complete). Le pilote, lui, n'en
reçoit jamais (next_action).
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .browser import Observation

# Alias de Google qui pointe toujours vers le dernier modèle Flash : le programme
# continue de fonctionner quand Google retire un ancien modèle.
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
DEFAULT_CLAUDE_MODEL = "claude-haiku-5-5"
# Les modèles Claude récents réfléchissent avant de répondre, et cette réflexion compte dans
# max_tokens : sans cette marge, la réponse peut être coupée avant le premier mot.
MARGE_REFLEXION = 8000
MARGE_REFLEXION_LONGUE = 32000  # à partir du niveau « high », la réflexion prend plus de place
# Niveaux de réflexion de l'API (output_config.effort). Elle est facturée au prix de la sortie.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Sans consigne, Fable et Mythos réfléchissent au niveau « high » ; Haiku 5.5, Sonnet 5.6 et Opus 5.6, à « medium ».
REFLEXION_HAUTE_PAR_DEFAUT = ("claude-fable", "claude-mythos")
RETRY_CODES = {500, 502, 503, 529}  # serveur surchargé : on réessaie après une courte pause


class ProviderError(RuntimeError):
    """Erreur côté API (clé absente, quota, réponse inattendue...).

    genre : ce qui a manqué, pour proposer une solution au testeur (solutions.py) : cle, credit, modele_inconnu,
    reseau, delai, surcharge, ou autre.
    """

    genre = "autre"

    def __init__(self, *args, genre: str | None = None):
        super().__init__(*args)
        if genre:
            self.genre = genre


def genre_http(code: int, detail: str) -> str:
    """Le genre d'une erreur HTTP de l'API. Gemini répond 400 pour une clé invalide, Claude 400 pour un crédit épuisé."""
    texte = detail.lower()
    if code in (401, 403) or "api key not valid" in texte or "api_key_invalid" in texte:
        return "cle"
    if code == 402 or "credit balance" in texte:
        return "credit"
    if code == 404:
        return "modele_inconnu"
    return "surcharge" if code >= 500 else "autre"


class RefusalError(ProviderError):
    """Le modèle a décliné la demande : un filtre de sécurité de l'API l'a arrêtée (réponse 200, stop_reason « refusal »).

    Ce n'est pas une panne. Le même modèle déclinerait encore la même demande ; un autre modèle peut y répondre.
    """

    def __init__(self, category: str | None = None, explanation: str | None = None):
        self.category, self.explanation = category, explanation
        precision = f" (catégorie « {category} »)" if category else ""
        super().__init__(f"Demande déclinée par un filtre de sécurité du modèle{precision}. Ce n'est pas une panne, et "
                         "le même modèle la déclinerait encore : relance ce cas avec un autre modèle.")


def effort_claude(model: str) -> str | None:
    """Le niveau de réflexion à demander à ce modèle Claude, ou None pour lui laisser son niveau par défaut.

    ALFRED_EFFORT (low, medium, high, xhigh ou max) vaut pour tous les modèles Claude. Sans lui, Fable et Mythos
    sont ramenés de « high » à « medium », le niveau des autres modèles : les campagnes se comparent à réglage
    égal, et la réflexion, facturée au prix de la sortie, reste contenue.
    """
    choisi = (os.getenv("ALFRED_EFFORT") or "").strip().lower()
    if choisi and choisi not in EFFORTS:
        raise ProviderError(f"ALFRED_EFFORT vaut « {choisi} » dans le fichier .env : les niveaux possibles sont "
                            "low, medium, high, xhigh ou max.")
    return choisi or ("medium" if model.startswith(REFLEXION_HAUTE_PAR_DEFAUT) else None)


def quota_reset_time(now: datetime | None = None) -> str:
    """Heure locale du prochain renouvellement des quotas journaliers de Google (minuit en Californie)."""
    try:
        from zoneinfo import ZoneInfo

        pacific = ZoneInfo("America/Los_Angeles")
    except Exception:  # base des fuseaux horaires absente
        return "à minuit, heure de Californie"
    now_pt = (now or datetime.now(timezone.utc)).astimezone(pacific)
    reset = (now_pt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).astimezone()
    return f"à {reset.hour} h" + (f" {reset.minute:02d}" if reset.minute else "") + " (heure de ton ordinateur)"


class RateLimitError(ProviderError):
    """Quota de l'API atteint (erreur 429).

    retry_after : délai conseillé par l'API, en secondes, s'il est connu.
    daily : le quota du jour est épuisé, attendre quelques secondes ne servira à rien.
    no_free_quota : ce modèle n'a aucun quota gratuit pour ce projet (limite 0).
    """

    def __init__(self, detail: str = "", retry_after: float | None = None, daily: bool = False,
                 no_free_quota: bool = False):
        self.detail, self.retry_after, self.daily, self.no_free_quota = detail, retry_after, daily, no_free_quota
        super().__init__(self.explain())

    def explain(self) -> str:
        if self.no_free_quota:
            return ("ce modèle n'a pas de quota gratuit pour ton projet (limite 0). Choisis un modèle de l'offre "
                    "gratuite avec GEMINI_MODEL dans .env, ou active la facturation.")
        if self.daily:
            return (f"quota du jour épuisé pour ce modèle. Il se renouvelle {quota_reset_time()}. En attendant : "
                    "un autre modèle (GEMINI_MODEL dans .env) ou la démo sans IA.")
        return ("limite de requêtes atteinte (erreur 429). Allonge la pause entre deux actions, "
                "ou réessaie dans quelques minutes.")


def _seconds(value) -> float | None:
    """« 17s », « 17.5s » ou « 30 » donnent un nombre de secondes."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*s?\s*", str(value or ""))
    return float(match.group(1)) if match else None


def parse_rate_limit(body: str, headers=None) -> RateLimitError:
    """Lit une réponse 429 de Gemini (QuotaFailure, RetryInfo) ou de Claude (en-tête retry-after)."""
    try:
        data = json.loads(body)
    except ValueError:
        data = {}
    error = data.get("error") if isinstance(data, dict) else None
    error = error if isinstance(error, dict) else {}
    retry_after, daily, no_free_quota = None, False, False
    for detail in error.get("details") or []:
        if not isinstance(detail, dict):
            continue
        kind = str(detail.get("@type", ""))
        if kind.endswith("RetryInfo"):
            retry_after = _seconds(detail.get("retryDelay"))
        elif kind.endswith("QuotaFailure"):
            for violation in detail.get("violations") or []:
                quota = f"{violation.get('quotaId', '')} {violation.get('quotaMetric', '')}"
                daily = daily or "perday" in quota.lower().replace("_", "")
                no_free_quota = no_free_quota or str(violation.get("quotaValue", "")) == "0"
    if retry_after is None and headers is not None:
        retry_after = _seconds(headers.get("retry-after"))
    return RateLimitError(str(error.get("message", ""))[:300], retry_after, daily, no_free_quota)


Image = tuple[str, bytes]  # (type MIME, contenu), par exemple ("image/jpeg", b"...")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class Provider(Protocol):
    name: str
    model: str

    def next_action(self, system: str, user: str, observation: Observation) -> str:
        """Renvoie la réponse brute du modèle (normalement un objet JSON)."""
        ...


def post_json(url: str, headers: dict, payload: dict, timeout: float = 180, retries: int = 3) -> dict:
    """Envoie une requête POST JSON, avec nouvelles tentatives si le serveur est surchargé ou la connexion coupée."""
    body = json.dumps(payload).encode("utf-8")
    for attempt in range(retries + 1):
        request = urllib.request.Request(
            url, data=body, method="POST", headers={"content-type": "application/json", **headers}
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except (OSError, http.client.HTTPException):  # coupure en lisant le message d'erreur
                detail = ""
            if exc.code == 429:  # quota : c'est l'agent qui décide d'attendre ou non, et il le dit
                raise parse_rate_limit(detail, exc.headers) from exc
            if exc.code in RETRY_CODES and attempt < retries:
                time.sleep(5 * 2**attempt)  # 5 s, puis 10 s, puis 20 s
                continue
            raise ProviderError(f"Erreur API {exc.code} : {detail[:500]}", genre=genre_http(exc.code, detail)) from exc
        except urllib.error.URLError as exc:
            if attempt < retries:
                time.sleep(3)
                continue
            raise ProviderError(f"Connexion impossible à l'API : {exc.reason}", genre="reseau") from exc
        except TimeoutError as exc:  # réponse trop longue à venir : ne pas relancer une requête déjà facturée
            raise ProviderError(f"L'API n'a pas répondu en {timeout:.0f} s. Réessaie, ou choisis un modèle plus rapide.",
                                genre="delai") from exc
        except (OSError, http.client.HTTPException, ValueError) as exc:  # connexion coupée pendant la réponse
            if attempt < retries:
                time.sleep(3)
                continue
            raise ProviderError(f"La connexion à l'API a été coupée avant la fin de la réponse ({type(exc).__name__}). "
                                "Vérifie le réseau.", genre="reseau") from exc
    raise ProviderError("Nombre maximal de tentatives atteint")


class GeminiProvider:
    """Google Gemini (offre gratuite disponible sur Google AI Studio)."""

    name = "gemini"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise ProviderError("Clé GEMINI_API_KEY absente : ajoute-la dans le fichier .env")
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL

    def build_request(self, system: str, user: str, images: list[Image] = (), max_tokens: int | None = None,
                      ) -> tuple[str, dict, dict]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key}
        # Google conseille de placer l'image avant le texte qui en parle
        parts = [{"inlineData": {"mimeType": mime, "data": _b64(data)}} for mime, data in images]
        parts.append({"text": user})
        config = {"temperature": 0, "responseMimeType": "application/json"}
        if max_tokens:
            config["maxOutputTokens"] = max_tokens
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": config,
        }
        return url, headers, payload

    @staticmethod
    def parse_response(data: dict) -> str:
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"Réponse Gemini inattendue : {json.dumps(data)[:300]}") from exc
        return "".join(part.get("text", "") for part in parts)

    def complete(self, system: str, user: str, images: list[Image] = (), max_tokens: int | None = None) -> str:
        return self.parse_response(post_json(*self.build_request(system, user, images, max_tokens)))

    def next_action(self, system: str, user: str, observation: Observation) -> str:
        return self.complete(system, user)  # le pilote ne reçoit jamais d'image : seul Oracle regarde (complete)


def entetes_claude(cle: str, version: str = "2023-06-01") -> dict:
    """Les en-têtes d'une requête à l'API de Claude, avec la clé là où l'API l'attend.

    La façon actuelle est « Authorization: Bearer » : une clé personnelle ou de compte de service de la console
    (« sk-ant-usr-… ») envoyée dans « x-api-key » est refusée (401 « invalid x-api-key »). Une clé de l'ancien type
    (« sk-ant-api… », non liée à un compte) part comme elle est toujours partie. Jamais les deux à la fois.
    """
    cle = cle.strip()  # un espace ou un retour à la ligne copié avec la clé la rendrait invalide
    if cle.startswith("sk-ant-api"):
        return {"x-api-key": cle, "anthropic-version": version}
    return {"authorization": f"Bearer {cle}", "anthropic-version": version}


class ClaudeProvider:
    """Anthropic Claude (API payante à l'usage)."""

    name = "claude"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ProviderError("Clé ANTHROPIC_API_KEY absente : ajoute-la dans le fichier .env")
        self.model = model or os.getenv("CLAUDE_MODEL") or DEFAULT_CLAUDE_MODEL
        self.effort = effort_claude(self.model)

    def build_request(self, system: str, user: str, images: list[Image] = (), max_tokens: int | None = None,
                      ) -> tuple[str, dict, dict]:
        url = "https://api.anthropic.com/v1/messages"
        headers = entetes_claude(self.api_key)
        content: str | list = user
        if images:
            content = [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": _b64(data)}}
                       for mime, data in images] + [{"type": "text", "text": user}]
        payload = {
            "model": self.model,
            # pas de temperature, de réflexion imposée ni de début de réponse : les modèles récents les refusent (erreur 400)
            "max_tokens": (max_tokens or 1024) + (MARGE_REFLEXION_LONGUE if self.effort in EFFORTS[2:] else MARGE_REFLEXION),
            "system": system,
            "messages": [{"role": "user", "content": content}],
        }
        if self.effort:
            payload["output_config"] = {"effort": self.effort}
        return url, headers, payload

    @staticmethod
    def parse_response(data: dict) -> str:
        if isinstance(data, dict) and data.get("stop_reason") == "refusal":  # à lire avant le contenu : il peut être partiel
            details = data.get("stop_details") if isinstance(data.get("stop_details"), dict) else {}
            raise RefusalError(details.get("category"), details.get("explanation"))
        blocks = data.get("content") if isinstance(data, dict) else None
        if not blocks:
            raise ProviderError(f"Réponse Claude inattendue : {json.dumps(data)[:300]}")
        text = "".join(block.get("text", "") for block in blocks if block.get("type") == "text")
        if not text and data.get("stop_reason") == "max_tokens":
            raise ProviderError("Claude a utilisé toute la longueur permise pour réfléchir, sans répondre. Relance, "
                                "ou choisis un autre modèle.")
        return text

    def complete(self, system: str, user: str, images: list[Image] = (), max_tokens: int | None = None) -> str:
        return self.parse_response(post_json(*self.build_request(system, user, images, max_tokens)))

    def next_action(self, system: str, user: str, observation: Observation) -> str:
        return self.complete(system, user)  # le pilote ne reçoit jamais d'image : seul Oracle regarde (complete)


class ScriptedProvider:
    """Faux modèle qui rejoue un scénario écrit à l'avance.

    Il permet de tester tout le reste du programme sans clé d'API ni réseau.
    Chaque étape du scénario peut désigner un élément par son sélecteur
    (« target », et « target_to » pour l'élément où déposer) : le faux modèle
    retrouve alors son numéro dans la page.
    """

    name = "scripted"
    model = "scénario simulé"

    def __init__(self, steps: list[dict]):
        self.steps = list(steps)
        self.index = 0

    @classmethod
    def from_file(cls, path: str | Path) -> ScriptedProvider:
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def next_action(self, system: str, user: str, observation: Observation) -> str:
        if self.index >= len(self.steps):
            # Le scénario est fini, et on lui redemande une action : sa conclusion vient d'être refusée (un « réussi »
            # sans preuve pour chaque résultat attendu). Un scénario ne sait pas réagir : il la redit, et le test dit ce
            # qui manque.
            if self.steps and self.steps[-1].get("action") == "finish":
                step = dict(self.steps[-1])
                return json.dumps({"action": "finish", "args": dict(step.get("args", {})),
                                   "reason": step.get("reason", "Étape du scénario")}, ensure_ascii=False)
            return json.dumps({"action": "finish", "args": {"status": "BLOQUE", "summary": "Scénario terminé sans finish"}})
        step = dict(self.steps[self.index])
        self.index += 1
        if "raw" in step:  # permet de simuler une réponse mal formée
            return step["raw"]
        if step.get("error") == "rate_limit":  # permet de simuler une erreur 429 de l'API
            raise RateLimitError("quota simulé", step.get("retry_after"), step.get("daily", False))
        if step.get("error") == "refusal":  # permet de simuler une demande déclinée par le modèle
            raise RefusalError(step.get("category"))
        args = dict(step.get("args", {}))
        for key, arg in (("target", "ref"), ("target_to", "to")):  # target_to : où déposer (glisser-déposer)
            if step.get(key) is not None:
                element = next((e for e in observation.elements if e.selector == step[key]), None)
                args[arg] = element.ref if element else -1
        return json.dumps(
            {"action": step["action"], "args": args, "reason": step.get("reason", "Étape du scénario")},
            ensure_ascii=False,
        )

    def complete(self, system: str, user: str, images: list[Image] = (), max_tokens: int | None = None) -> str:
        """Réponse libre (diagnostic, propositions) : le « raw » de l'étape suivante du scénario."""
        if self.index >= len(self.steps):
            raise ProviderError("Scénario terminé : aucune réponse prévue pour cette demande")
        step = dict(self.steps[self.index])
        self.index += 1
        if step.get("error") == "rate_limit":
            raise RateLimitError("quota simulé", step.get("retry_after"), step.get("daily", False))
        return step["raw"] if "raw" in step else json.dumps(step, ensure_ascii=False)


def moteurs_prets() -> list[str]:
    """Les moteurs dont la clé d'API est connue (fichier .env) : seule sa présence est regardée."""
    return [nom for nom, cle in (("gemini", "GEMINI_API_KEY"), ("claude", "ANTHROPIC_API_KEY")) if os.getenv(cle)]


def make_provider(name: str, model: str | None = None, scenario: str | None = None) -> Provider:
    """Crée le fournisseur demandé en ligne de commande."""
    if name == "gemini":
        return GeminiProvider(model=model)
    if name == "claude":
        return ClaudeProvider(model=model)
    if name == "scripted":
        if not scenario:
            raise ProviderError("Le fournisseur « scripted » a besoin d'un fichier --scenario")
        return ScriptedProvider.from_file(scenario)
    raise ProviderError(f"Fournisseur inconnu : {name}")
