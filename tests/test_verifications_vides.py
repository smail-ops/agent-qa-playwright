"""Une vérification qui ne vérifie rien n'est pas une vérification.

Un texte vide est « présent » sur toute page, et un motif comme « .* » accepte n'importe quelle valeur. Comptée
comme vraie, une telle vérification donnait un « Réussi » sans preuve : le modèle n'avait qu'à vérifier le vide.
Elle est refusée à la lecture de la réponse du modèle, et une seconde fois à l'exécution (un parcours en mémoire).
"""

import json

import pytest

from agent.actions import Action, parse_action, verification_vide
from agent.browser import execute, observe
from agent.providers import ScriptedProvider
from agent.runner import Agent
from agent.testcase import parse_test_case


def reponse(action, **args):
    return json.dumps({"action": action, "args": args, "reason": "résultat attendu"})


@pytest.mark.parametrize("action, args, mot", [
    ("check_text", {"text": ""}, "« text » vide"),
    ("check_text", {"text": "   \n"}, "« text » vide"),
    ("check_text", {"text": "", "absent": True}, "« text » vide"),
    ("check_url", {"contains": ""}, "« contains » vide"),
    ("check_url", {"contains": "  "}, "« contains » vide"),
    ("check_value", {"ref": 1, "value": "", "regex": True}, "accepte n'importe quelle valeur"),
    ("check_value", {"ref": 1, "value": ".*", "regex": True}, "accepte n'importe quelle valeur"),
    ("check_value", {"ref": 1, "value": "^.*$", "regex": True}, "accepte n'importe quelle valeur"),
    ("check_value", {"ref": 1, "value": r"\d*", "regex": True}, "accepte n'importe quelle valeur"),
])
def test_une_verification_vide_est_refusee_a_la_lecture(action, args, mot):
    with pytest.raises(ValueError, match=mot):
        parse_action(reponse(action, **args))


@pytest.mark.parametrize("action, args", [
    ("check_text", {"text": "Produits"}),
    ("check_url", {"contains": "inventory"}),
    ("check_value", {"ref": 1, "value": ""}),  # « le champ est vide » : une vraie vérification
    ("check_value", {"ref": 1, "value": r"^\d*$", "regex": True}),  # vide ou des chiffres : « abc » est refusé
    ("check_value", {"ref": 1, "value": ".+", "regex": True}),  # le champ est rempli
    ("check_value", {"ref": 1, "value": r"^CMD-\d{6}$", "regex": True}),
])
def test_une_vraie_verification_passe(action, args):
    assert parse_action(reponse(action, **args)).name == action
    assert verification_vide(action, args) is None


def test_une_verification_vide_ne_compte_jamais_a_l_execution(pw_page):
    """Un parcours gardé en mémoire avant cette version peut contenir une vérification vide : elle n'est plus vraie."""
    pw_page.set_content('<h1>Produits</h1><input id="code" value="CMD-123456">')
    observation = observe(pw_page)
    champ = next(element.ref for element in observation.elements if element.tag == "input")
    for action in (Action("check_text", {"text": ""}), Action("check_text", {"text": " ", "absent": True}),
                   Action("check_url", {"contains": ""}), Action("check_order", {"texts": ["Produits"]}),
                   Action("check_order", {"texts": ["Produits", ""]}), Action("check_count", {"text": "", "count": 0}),
                   Action("check_value", {"ref": champ, "value": ".*", "regex": True})):
        result = execute(pw_page, action, observation)
        assert result.ok is False and result.check is None, (action, result)
        assert result.detail.startswith("Vérification refusée : "), result.detail
    assert execute(pw_page, Action("check_text", {"text": "Produits"}), observation).check is True


CAS = """# CT-71 Deux résultats faux
URL : {url}/index.html

## Étapes
1. Ouvrir la page de connexion

## Résultats attendus
- Le message « Commande confirmée » s'affiche
- Le panier contient 3 articles
"""


def test_verifier_le_vide_ne_donne_plus_un_reussi(pw_page, demo_url, tmp_path):
    """Le modèle vérifie un texte vide puis conclut PASS, sur un cas dont les deux résultats attendus sont faux."""
    run = Agent(ScriptedProvider([
        {"action": "check_text", "args": {"text": ""}},
        {"action": "finish", "args": {"status": "PASS", "summary": "Tout est bon"}},
    ])).run(pw_page, parse_test_case(CAS.format(url=demo_url)), tmp_path / "rapport")
    assert run.status == "BLOQUE", (run.status, run.summary)
    assert not any(step.result is not None and step.result.check for step in run.steps)
