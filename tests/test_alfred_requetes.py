"""Une requête mal formée est refusée tout de suite : elle ne bloque ni un fil du serveur, ni la parole d'Alfred."""

import http.client
import json

import pytest
from test_alfred import alfred, request  # noqa: F401  (alfred : le serveur des tests)


@pytest.mark.parametrize("longueur", ["-1", "-200000", "beaucoup", "1e3", "12 34"])
@pytest.mark.parametrize("chemin", ["/api/conversation", "/api/missions", "/api/maitre"])
def test_une_longueur_de_requete_fausse_est_refusee_tout_de_suite(alfred, chemin, longueur):
    """Une longueur négative faisait lire la connexion jusqu'à sa fermeture : un fil bloqué, et pour la conversation
    le verrou gardé, donc plus de réponse d'Alfred. La requête est refusée, et la suivante est servie."""
    connexion = http.client.HTTPConnection("127.0.0.1", alfred.server_address[1], timeout=5)
    connexion.putrequest("POST", chemin)
    connexion.putheader("Content-Type", "application/json")
    connexion.putheader("Content-Length", longueur)
    connexion.endheaders()
    reponse = connexion.getresponse()  # sans le contrôle : aucune réponse, jusqu'à l'expiration du délai
    donnees = json.loads(reponse.read())
    connexion.close()
    assert reponse.status == 400 and donnees == {"error": "Requête mal formée : sa longueur n'est pas un nombre positif."}
    assert request(alfred, "POST", "/api/conversation", {"texte": "  "}) == (400, {"error": "Je n'ai rien entendu."})
