"""Construction des requêtes Gemini et Claude, sans appel réseau."""

import email.message
import http.client
import io
import json
import socket
import threading
import urllib.error

import pytest

from agent import providers
from agent.providers import ClaudeProvider, GeminiProvider, ProviderError, RefusalError, ScriptedProvider


def test_gemini_requete(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    provider = GeminiProvider(api_key="cle-de-test")
    url, headers, payload = provider.build_request("consignes", "message")
    assert url.endswith(f"/models/{providers.DEFAULT_GEMINI_MODEL}:generateContent")
    assert headers == {"x-goog-api-key": "cle-de-test"}  # la clé passe dans l'en-tête, pas dans l'URL
    assert payload["systemInstruction"]["parts"][0]["text"] == "consignes"
    assert payload["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_reponse():
    data = {"candidates": [{"content": {"parts": [{"text": '{"action": '}, {"text": '"finish"}'}]}}]}
    assert GeminiProvider.parse_response(data) == '{"action": "finish"}'


@pytest.mark.parametrize("cle, attendu", [
    # Clé personnelle ou de compte de service (console de 2026) : refusée dans « x-api-key » (401 « invalid x-api-key »)
    ("sk-ant-usr-exemple", {"authorization": "Bearer sk-ant-usr-exemple"}),
    ("une-cle-d-un-type-a-venir", {"authorization": "Bearer une-cle-d-un-type-a-venir"}),
    # Clé de l'ancien type (non liée à un compte) : elle part comme elle est toujours partie
    ("sk-ant-api03-exemple", {"x-api-key": "sk-ant-api03-exemple"}),
    # Un espace ou un retour à la ligne copié avec la clé ne part pas avec elle
    ("  sk-ant-usr-exemple \n", {"authorization": "Bearer sk-ant-usr-exemple"}),
])
def test_claude_la_cle_part_dans_l_en_tete_de_son_type(cle, attendu):
    """Une seule des deux façons par requête : l'API n'en veut pas deux."""
    headers = ClaudeProvider(api_key=cle).build_request("consignes", "message")[1]
    assert headers == {**attendu, "anthropic-version": "2023-06-01"}


def test_claude_requete(monkeypatch):
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    provider = ClaudeProvider(api_key="cle-de-test")
    url, headers, payload = provider.build_request("consignes", "message")
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers == {"authorization": "Bearer cle-de-test", "anthropic-version": "2023-06-01"}
    assert payload["model"] == providers.DEFAULT_CLAUDE_MODEL
    assert payload["messages"] == [{"role": "user", "content": "message"}]
    # Refusés par les modèles récents (erreur 400), et la réflexion compte dans max_tokens
    assert not {"temperature", "top_p", "top_k"} & payload.keys()
    assert payload["max_tokens"] == 1024 + providers.MARGE_REFLEXION


def test_claude_reponse_avec_reflexion():
    """Les modèles récents commencent par un bloc de réflexion : seul le texte est lu."""
    data = {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                                                   {"type": "text", "text": '{"action": "finish"}'}]}
    assert ClaudeProvider.parse_response(data) == '{"action": "finish"}'
    with pytest.raises(ProviderError, match="réfléchir"):
        ClaudeProvider.parse_response({"stop_reason": "max_tokens", "content": data["content"][:1]})


def test_claude_reponse():
    data = {"content": [{"type": "text", "text": '{"action": "finish"}'}]}
    assert ClaudeProvider.parse_response(data) == '{"action": "finish"}'


def test_claude_demande_declinee():
    """Un filtre de sécurité a décliné la demande : l'API répond 200, sans contenu, avec stop_reason « refusal »."""
    data = {"content": [], "stop_reason": "refusal",
            "stop_details": {"type": "refusal", "category": "cyber", "explanation": "This request was declined."}}
    with pytest.raises(RefusalError) as erreur:
        ClaudeProvider.parse_response(data)
    assert erreur.value.category == "cyber"
    assert "Demande déclinée par un filtre de sécurité du modèle (catégorie « cyber »)" in str(erreur.value)
    assert "avec un autre modèle" in str(erreur.value)  # le même modèle déclinerait encore


def test_claude_demande_declinee_en_cours_de_reponse():
    """Un refus peut arriver après le début de la réponse : le texte partiel n'est pas une action, il est écarté."""
    data = {"content": [{"type": "text", "text": '{"action": "click", "args"'}], "stop_reason": "refusal", "stop_details": None}
    with pytest.raises(RefusalError, match="Demande déclinée par un filtre de sécurité du modèle\\."):
        ClaudeProvider.parse_response(data)


def test_claude_fable_reflexion_moyenne_par_defaut(monkeypatch):
    """Fable réfléchit au niveau « high » si on ne dit rien : Alfred le ramène au niveau des autres modèles."""
    monkeypatch.delenv("ALFRED_EFFORT", raising=False)
    _, _, payload = ClaudeProvider("claude-fable-5-2", api_key="cle").build_request("consignes", "message", max_tokens=500)
    assert payload["output_config"] == {"effort": "medium"}
    assert payload["max_tokens"] == 500 + providers.MARGE_REFLEXION
    assert not {"temperature", "top_p", "top_k", "thinking", "tool_choice"} & payload.keys()  # refusés par Fable (erreur 400)
    assert payload["messages"][-1]["role"] == "user"  # pas de début de réponse imposé : refusé aussi
    for modele in ("claude-haiku-5-5", "claude-opus-5-6"):  # eux sont déjà à « medium » : la requête ne change pas
        assert "output_config" not in ClaudeProvider(modele, api_key="cle").build_request("consignes", "message")[2]


def test_claude_niveau_de_reflexion_choisi(monkeypatch):
    """ALFRED_EFFORT vaut pour tous les modèles Claude ; à partir de « high », la réflexion a plus de place."""
    monkeypatch.setenv("ALFRED_EFFORT", " High ")
    for modele in ("claude-fable-5-2", "claude-haiku-5-5"):
        _, _, payload = ClaudeProvider(modele, api_key="cle").build_request("consignes", "message")
        assert payload["output_config"] == {"effort": "high"}
        assert payload["max_tokens"] == 1024 + providers.MARGE_REFLEXION_LONGUE
    monkeypatch.setenv("ALFRED_EFFORT", "low")
    _, _, payload = ClaudeProvider("claude-fable-5-2", api_key="cle").build_request("consignes", "message")
    assert payload["output_config"] == {"effort": "low"} and payload["max_tokens"] == 1024 + providers.MARGE_REFLEXION


def test_claude_niveau_de_reflexion_inconnu(monkeypatch):
    monkeypatch.setenv("ALFRED_EFFORT", "turbo")
    with pytest.raises(ProviderError, match="ALFRED_EFFORT.*low, medium, high, xhigh ou max"):
        ClaudeProvider("claude-fable-5-2", api_key="cle")


def test_reglage_de_claude_code_ignore(monkeypatch):
    """Claude Code pose sa propre variable CLAUDE_EFFORT dans ses terminaux : elle ne doit pas régler Alfred à son insu."""
    monkeypatch.delenv("ALFRED_EFFORT", raising=False)
    monkeypatch.setenv("CLAUDE_EFFORT", "max")
    _, _, payload = ClaudeProvider("claude-haiku-5-5", api_key="cle").build_request("consignes", "message")
    assert "output_config" not in payload and payload["max_tokens"] == 1024 + providers.MARGE_REFLEXION


def test_faux_modele_qui_decline():
    with pytest.raises(RefusalError, match="catégorie « cyber »"):
        ScriptedProvider([{"error": "refusal", "category": "cyber"}]).next_action("consignes", "message", None)


def test_reponse_inattendue():
    with pytest.raises(ProviderError):
        GeminiProvider.parse_response({"promptFeedback": {"blockReason": "SAFETY"}})


def test_cle_absente(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="GEMINI_API_KEY"):
        GeminiProvider()


def test_appel_complet_sans_reseau(monkeypatch):
    """next_action() enchaîne requête et lecture de la réponse."""
    sent = {}

    def fake_post(url, headers, payload):
        sent["url"] = url
        return {"content": [{"type": "text", "text": '{"action": "check_url", "args": {"contains": "inventory"}}'}]}

    monkeypatch.setattr(providers, "post_json", fake_post)
    raw = ClaudeProvider(api_key="cle").next_action("consignes", "message", observation=None)
    assert json.loads(raw)["action"] == "check_url"
    assert sent["url"].startswith("https://api.anthropic.com")


def test_faux_modele_epuise():
    provider = ScriptedProvider([])
    assert json.loads(provider.next_action("", "", observation=None))["args"]["status"] == "BLOQUE"



# --- Quotas (erreur 429) ------------------------------------------------------------

def gemini_429(quota_id, value="20", delay="40s"):
    return json.dumps({"error": {"code": 429, "message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                     "violations": [{"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                                     "quotaId": quota_id, "quotaValue": value}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}})


def test_quota_du_jour_gemini():
    exc = providers.parse_rate_limit(gemini_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
    assert exc.daily and not exc.no_free_quota and exc.retry_after == 40
    assert "quota du jour épuisé" in str(exc) and "Il se renouvelle à " in str(exc)


def test_quota_par_minute_gemini():
    exc = providers.parse_rate_limit(gemini_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", delay="17.5s"))
    assert not exc.daily and exc.retry_after == 17.5


def test_modele_sans_quota_gratuit():
    exc = providers.parse_rate_limit(gemini_429("GenerateRequestsPerDayPerProjectPerModel-FreeTier", value="0"))
    assert exc.no_free_quota and "limite 0" in str(exc)


def test_quota_claude_et_reponse_illisible():
    entetes = email.message.Message()
    entetes["Retry-After"] = "30"
    corps = json.dumps({"type": "error", "error": {"type": "rate_limit_error", "message": "Rate limited"}})
    assert providers.parse_rate_limit(corps, entetes).retry_after == 30
    assert providers.parse_rate_limit("<html>Too Many Requests</html>").retry_after is None


def test_erreur_429_remontee_sans_attente_aveugle(monkeypatch):
    """Le quota n'est plus attendu en silence par post_json : l'agent décide, et le dit."""
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", email.message.Message(),
                                     io.BytesIO(gemini_429("GenerateRequestsPerMinutePerProjectPerModel-FreeTier").encode()))
    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: pytest.fail("aucune attente silencieuse"))
    with pytest.raises(providers.RateLimitError) as info:
        providers.post_json("https://exemple.test", {}, {})
    assert info.value.retry_after == 40


# --- Oracle : la capture d'écran part avec sa demande, jamais avec celle du pilote --------

IMAGE = ("image/jpeg", b"\xff\xd8\xff fausse image")


def test_gemini_avec_image():
    url, headers, payload = GeminiProvider(api_key="cle").build_request("consignes", "message", [IMAGE], max_tokens=4000)
    parts = payload["contents"][0]["parts"]
    assert parts[0] == {"inlineData": {"mimeType": "image/jpeg", "data": "/9j/IGZhdXNzZSBpbWFnZQ=="}}
    assert parts[-1] == {"text": "message"}  # l'image avant le texte, comme le conseille Google
    assert payload["generationConfig"]["maxOutputTokens"] == 4000


def test_claude_avec_image():
    url, headers, payload = ClaudeProvider(api_key="cle").build_request("consignes", "message", [IMAGE], max_tokens=4000)
    content = payload["messages"][0]["content"]
    assert content[0]["type"] == "image" and content[0]["source"]["media_type"] == "image/jpeg"
    assert content[1] == {"type": "text", "text": "message"}
    assert payload["max_tokens"] == 4000 + providers.MARGE_REFLEXION


def test_next_action_n_envoie_jamais_d_image(monkeypatch):
    """Le tour du pilote part en texte, quoi que porte l'observation : seul Oracle reçoit une capture (complete)."""
    sent = {}

    class Observation:
        screenshot = b"\xff\xd8\xff capture"  # un champ d'avant : il ne doit plus rien joindre

    monkeypatch.setattr(providers, "post_json", lambda url, headers, payload: sent.update(payload) or
                        {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})
    GeminiProvider(api_key="cle").next_action("consignes", "message", Observation())
    assert sent["contents"][0]["parts"] == [{"text": "message"}]
    sent.clear()
    monkeypatch.setattr(providers, "post_json", lambda url, headers, payload: sent.update(payload) or
                        {"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn"})
    ClaudeProvider(api_key="cle").next_action("consignes", "message", Observation())
    assert sent["messages"][0]["content"] == "message"  # du texte seul : pas de bloc image
    assert not hasattr(providers, "images_of")


def test_faux_modele_reponse_libre():
    provider = ScriptedProvider([{"raw": '{"stories": []}'}])
    assert provider.complete("consignes", "message") == '{"stories": []}'
    with pytest.raises(ProviderError, match="aucune réponse prévue"):
        provider.complete("consignes", "message")


# --- Réseau coupé : jamais de plantage, un message clair ---------------------------------

@pytest.mark.parametrize("coupure", [
    http.client.RemoteDisconnected("Remote end closed connection without response"),
    ConnectionResetError(10054, "connexion fermée par l'hôte distant"),
    http.client.IncompleteRead(b'{"content"'),
], ids=["sans_reponse", "reinitialisee", "reponse_incomplete"])
def test_connexion_coupee_erreur_claire_apres_les_essais(monkeypatch, coupure):
    appels = []

    def urlopen(request, timeout):
        appels.append(request)
        raise coupure

    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    with pytest.raises(ProviderError, match="coupée"):
        providers.post_json("https://exemple.test", {}, {})
    assert len(appels) == 4  # le premier essai et trois nouveaux


def test_connexion_coupee_une_fois_la_reponse_arrive_au_second_essai(monkeypatch):
    reponses = [http.client.RemoteDisconnected("Remote end closed connection without response"),
                io.BytesIO(b'{"ok": true}')]

    def urlopen(request, timeout):
        reponse = reponses.pop(0)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    monkeypatch.setattr(providers.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    assert providers.post_json("https://exemple.test", {}, {}) == {"ok": True}


def test_la_cle_personnelle_arrive_dans_authorization(monkeypatch):
    """Ce que le serveur reçoit vraiment : « Authorization: Bearer … », et pas de « x-api-key »."""
    serveur = socket.socket()
    serveur.bind(("127.0.0.1", 0))
    serveur.listen(1)
    recu = []

    def repondre():
        client, _ = serveur.accept()
        with client:
            recu.append(client.recv(65536).decode("latin-1"))
            client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 12\r\nConnection: close\r\n\r\n{"ok": true}')

    threading.Thread(target=repondre, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    try:
        url = f"http://127.0.0.1:{serveur.getsockname()[1]}/v1/messages"
        assert providers.post_json(url, providers.entetes_claude("sk-ant-usr-exemple"), {"a": 1}) == {"ok": True}
    finally:
        serveur.close()
    entetes = recu[0].partition("\r\n\r\n")[0].lower().split("\r\n")
    assert "authorization: bearer sk-ant-usr-exemple" in entetes and "anthropic-version: 2023-06-01" in entetes
    assert not [ligne for ligne in entetes if ligne.startswith("x-api-key")]


def test_serveur_qui_raccroche_sans_repondre(monkeypatch):
    """La coupure vue pendant une campagne : la demande part, la connexion se ferme sans réponse."""
    serveur = socket.socket()
    serveur.bind(("127.0.0.1", 0))
    serveur.listen(8)

    def raccrocher():
        while True:
            try:
                client, _ = serveur.accept()
            except OSError:  # le test est fini
                return
            client.recv(65536)
            client.close()

    threading.Thread(target=raccrocher, daemon=True).start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    try:
        with pytest.raises(ProviderError):
            providers.post_json(f"http://127.0.0.1:{serveur.getsockname()[1]}/v1/messages", {}, {"a": 1})
    finally:
        serveur.close()
