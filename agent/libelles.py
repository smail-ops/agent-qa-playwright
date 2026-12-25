"""Les mots d'un testeur pour une action de l'agent : « Saisie de « Admin » dans le champ « Username » ».

Le journal d'Alfred, sa voix et le rapport d'une mission disent la même chose, avec les mêmes mots. Un mot de passe
n'est jamais écrit : « Saisie du mot de passe dans le champ « Password » ».
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .actions import STATE_LABELS, du, jusqua, key_label

if TYPE_CHECKING:
    from .actions import Action
    from .browser import Element

# Accord au féminin des états vérifiés (« la liste est grisée »)
_STATE_FEMININE = {"enabled": "active", "disabled": "grisée", "checked": "cochée", "unchecked": "décochée"}


def q(text: str) -> str:
    """Guillemets français avec espaces insécables : « inventory » ne se coupe pas en fin de ligne."""
    return f"«\u00a0{text}\u00a0»"


def is_secret(element: Element | None) -> bool:
    return element is not None and element.tag == "input" and (element.type or "").lower() == "password"


def element_name(element: Element | None) -> str:
    """« le champ « Username » », « le bouton « Login » », « le lien « Panier » »..."""
    if element is None:
        return "l'élément demandé"
    attrs = element.attrs or {}
    text = (element.text or "").strip()
    kind = (element.type or "").lower()
    if element.tag == "input" and kind in ("checkbox", "radio"):
        name = attrs.get("label") or attrs.get("aria") or attrs.get("name") or attrs.get("id") or attrs.get("test_id")
        noun = "la case" if kind == "checkbox" else "l'option"
        return f"{noun} {q(name)}" if name else noun
    if element.tag in ("input", "textarea") and kind not in ("submit", "button", "reset"):
        name = (attrs.get("label") or attrs.get("aria") or attrs.get("placeholder") or attrs.get("name")
                or attrs.get("id") or attrs.get("test_id"))
        return f"le champ {q(name)}" if name else "le champ"
    if element.tag == "select":
        name = attrs.get("label") or attrs.get("aria") or attrs.get("name") or attrs.get("id") or attrs.get("test_id")
        return f"la liste {q(name)}" if name else "la liste"
    if element.editable() or element.is_field():  # zone de texte riche, liste « maison » (une div focalisable)
        noun, _ = element.noun()
        return f"{noun} {q(element.label())}"
    # Un bouton dont le texte n'est qu'une icône (⚙, ×) se nomme par son aria-label
    shown = text if any(ch.isalnum() for ch in text) else ""
    label = shown or attrs.get("aria") or attrs.get("title") or text or attrs.get("test_id") or attrs.get("id")
    kind, _ = element.noun()  # le bouton, le lien, l'option d'une liste « maison », l'onglet...
    return f"{kind} {q(label)}" if label else kind


def state_word(state: str, element: Element | None) -> str:
    """« grisé » ou « grisée », selon le nom de l'élément."""
    feminine = element_name(element).startswith(("la ", "l'option"))
    return _STATE_FEMININE[state] if feminine else STATE_LABELS[state]


def times(count: int) -> str:
    return "une fois" if count == 1 else f"{count} fois"


def action_label(action: Action | None, element: Element | None = None, target: Element | None = None) -> str:
    """Libellé court d'une action, pour le journal de mission. target : l'élément où déposer (glisser-déposer)."""
    if action is None:
        return "Réponse illisible du modèle"
    args = action.args
    if action.name == "click" and args.get("double"):
        return f"Double-clic sur {element_name(element)}"
    if action.name == "click" and args.get("button") == "right":
        return f"Clic droit sur {element_name(element)}"
    if action.name == "press":
        where = f" dans {element_name(element)}" if "ref" in args else ""
        return f"Touche {q(key_label(args['key']))}{where}"
    if action.name == "hover":
        return f"Survol {du(element_name(element))}"
    if action.name == "scroll":
        if "ref" in args:
            return f"Défilement {jusqua(element_name(element))}"
        return "Défilement jusqu'en bas de la page" if args["to"] == "bottom" else "Retour en haut de la page"
    if action.name == "upload":
        return f"Fichier {q(args['file'])} joint dans {element_name(element)}"
    if action.name == "drag":
        return f"Glisser-déposer {du(element_name(element))} sur {element_name(target)}"
    if action.name == "switch_tab":
        return f"Passage à l'onglet n°{args['index']}"
    if action.name == "goto":
        return f"Ouverture de {args['url']}"
    if action.name == "cookies":
        return f"Bandeau de cookies accepté : {q(args['bouton'])}"
    if action.name == "fill":
        if is_secret(element):
            return f"Saisie du mot de passe dans {element_name(element)}"
        return f"Saisie de {q(args['text'])} dans {element_name(element)}"
    if action.name == "click":
        return f"Clic sur {element_name(element)}"
    if action.name == "select":
        return f"Choix de {q(args['value'])} dans {element_name(element)}"
    if action.name == "check_text":
        verb = "ne s'affiche pas" if args.get("absent") else "s'affiche"
        return f"Vérification : {'le titre ' if args.get('titre') else ''}{q(args['text'])} {verb}"
    if action.name == "check_url":
        verb = "ne contient pas" if args.get("absent") else "contient"
        return f"Vérification : l'URL {verb} {q(args['contains'])}"
    if action.name == "check_order":
        return "Vérification de l'ordre : " + ", puis ".join(q(text) for text in args["texts"])
    if action.name == "check_count":
        if args["count"] == 0:
            return f"Vérification : {q(args['text'])} n'apparaît pas"
        return f"Vérification : {q(args['text'])} apparaît {times(args['count'])}"
    if action.name == "wait":
        if "text" in args:
            return f"Attente de {q(args['text'])}, {args['seconds']} s au plus"
        return f"Pause de {args['seconds']} s"
    if action.name == "dialog":
        answer = "OK" if args["accept"] else "Annuler"
        typed = f", avec la saisie {q(args['text'])}" if "text" in args else ""
        return f"Réponse prévue à la prochaine fenêtre : {answer}{typed}"
    if action.name == "check_value":
        if is_secret(element):
            return f"Vérification du mot de passe saisi dans {element_name(element)}"
        if args.get("regex"):
            return f"Vérification : {element_name(element)} suit le motif {q(args['value'])}"
        if args["value"] == "":
            return f"Vérification : {element_name(element)} est vide"
        verb = "indique" if element is not None and element.tag == "select" else "contient"
        return f"Vérification : {element_name(element)} {verb} {q(args['value'])}"
    if action.name == "check_state":
        return f"Vérification : {element_name(element)} est {state_word(args['state'], element)}"
    if action.name == "check_visual":
        return f"Vérification visuelle par Oracle : {q(args['expected'])}"
    if action.name == "finish":  # une conclusion que le programme a refusée : elle reste dans les étapes
        return f"Conclusion proposée par l'IA : {'BLOQUÉ' if args['status'] == 'BLOQUE' else args['status']}"
    return action.name
