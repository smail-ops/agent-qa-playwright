"""Rapport d'exécution en Markdown, lisible directement sur GitHub."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import couverture, postman
from .actions import STATE_LABELS, key_label
from .anomalie import GRAVITES, NATURES
from .solutions import phrase

if TYPE_CHECKING:
    from .runner import RunResult, Step

STATUS_LABELS = {"PASS": "✅ PASS", "FAIL": "❌ FAIL", "BLOQUE": "⚠️ BLOQUÉ"}


def oracle_label(run: RunResult) -> str:
    """Ce qu'Oracle, l'agent de vision, a fait pendant le test : le lecteur sait si une capture est partie à l'IA, et où."""
    regards = list(getattr(run, "regards", None) or [])
    if not regards:
        return "n'a pas regardé l'écran : aucune capture n'est partie à l'IA"
    ou = f"à l'étape {regards[0]}" if len(regards) == 1 else f"aux étapes {', '.join(map(str, regards[:-1]))} et {regards[-1]}"
    parties = "une capture est partie" if len(regards) == 1 else f"{len(regards)} captures sont parties"
    return f"a regardé l'écran {ou} : {parties} à {run.oracle}, données personnelles cachées"


def _cell(text: object) -> str:
    """Nettoie un texte pour une cellule de tableau Markdown."""
    return str(text).replace("|", "\\|").replace("\n", " ").strip() or " "


def _hidden(run: RunResult, text: str) -> str:
    """Le texte, sans les mots de passe du cas de test : un repère à leur place (voir coffre.py)."""
    return run.coffre.hide(text) if run.coffre is not None else text


def _target(step: Step) -> str:
    action, result = step.action, step.result
    if action is None:
        return " "
    args = action.args
    if result.element is not None:
        element = result.element
        selector = f"`{element.selector}`" + (f" (n°{element.nth + 1})" if element.nth is not None else "")
        if element.shadow:  # composant web : le sélecteur s'applique dans son Shadow DOM
            selector += f" dans `{element.shadow[-1]['css']}`"
        if element.frame:
            selector += f" (cadre « {element.frame_label()} »)"
        if action.name == "drag" and result.target is not None:
            return f"{selector} → `{result.target.selector}`"
        if action.name == "press":
            return f"{selector} ← touche « {key_label(args['key'])} »"
        if action.name == "upload":
            return f"{selector} ← fichier « {args['file']} »"
        if args.get("double"):
            return f"{selector} (double-clic)"
        if args.get("button") == "right":
            return f"{selector} (clic droit)"
        if "state" in args:
            return f"{selector} : {STATE_LABELS[args['state']]}"
        if action.name == "check_value" and args["value"] == "":
            return f"{selector} ← (vide)"
        value = args.get("text") or args.get("value")
        pattern = " (motif)" if args.get("regex") else ""
        return selector + (f" ← « {value} »{pattern}" if value else "")
    if action.name == "wait":
        return (f"« {args['text']} » ({args['seconds']} s au plus)" if "text" in args else f"{args['seconds']} s")
    if action.name == "press":
        return f"touche « {key_label(args['key'])} »"
    if action.name == "scroll":
        return "bas de la page" if args.get("to") == "bottom" else "haut de la page"
    if action.name == "switch_tab":
        return f"onglet n°{args['index']}"
    if action.name == "cookies":  # bandeau accepté par le programme
        return f"« {args['bouton']} » ({args['outil'] or 'bandeau du site'})"
    if action.name == "dialog":  # réponse prévue à la prochaine fenêtre JavaScript
        return ("OK" if args["accept"] else "Annuler") + (f" ← « {args['text']} »" if "text" in args else "")
    if "texts" in args:  # check_order
        return " puis ".join(f"« {text} »" for text in args["texts"])
    if "count" in args:  # check_count
        return f"« {args['text']} » ({args['count']} fois)"
    for key in ("url", "text", "contains", "expected", "ref"):
        if key in action.args:
            suffix = " (absent)" if action.args.get("absent") else " (titre)" if action.args.get("titre") else ""
            return f"« {action.args[key]} »{suffix}"
    return " "


def memory_note(run: RunResult) -> str | None:
    """Ce que la mémoire des parcours a apporté à cette exécution, en une phrase."""
    if run.healed_at is not None and getattr(run, "incomplet", False):  # le site n'a pas changé : il manquait des preuves
        note = (f"Parcours rejoué depuis la mémoire, puis complété par le modèle à partir de l'étape {run.healed_at} : "
                "il ne prouvait pas tous les résultats attendus")
        return note + (". Le parcours complété est enregistré." if run.memory_saved else ".")
    if run.healed_at is not None:
        note = f"Auto-réparation : le parcours mémorisé ne fonctionnait plus à l'étape {run.healed_at}, le modèle a pris le relais"
        return note + (". Le parcours réparé est enregistré." if run.memory_saved else ".")
    if run.memory_replayed:
        count = run.memory_replayed
        return f"Parcours rejoué depuis la mémoire, sans IA ({count} étape{'s' if count > 1 else ''})."
    if run.memory_saved:
        return "Parcours enregistré : la prochaine exécution se fera sans IA."
    return None


def _outcome(step: Step) -> str:
    if step.result.check is True:
        return "✅ vérifié"
    if step.result.check is False:
        return "❌ échec"
    if not step.result.ok:
        return f"⚠️ {step.result.detail}"
    if step.result.opened_tab:
        return "OK, nouvel onglet ouvert"
    dialog = step.result.dialog
    if dialog is not None:  # fenêtre JavaScript ouverte par l'action, et la réponse donnée
        message = " ".join(str(dialog["message"]).split())
        return f"OK, fenêtre « {message} » : {'OK' if dialog['accepted'] else 'Annuler'}"
    return "OK"


def _solutions(run: RunResult) -> list[str]:
    """Après un blocage ou un échec : ce qui a coincé et ce qui est proposé (solutions.py)."""
    proposees = getattr(run, "proposees", None) or []
    if not proposees:
        return []
    lines = ["## Solutions proposées", ""]
    for solution in proposees:
        avis = "Avis de l'IA : " if solution.source == "ia" else ""
        constat = f"{phrase(solution.constat)} " if solution.constat else ""
        copie = f" À copier : `{solution.a_copier}`" if solution.a_copier else ""
        lines.append(f"- {avis}{constat}**{phrase(solution.proposition)}**{copie}")
    return lines + [""]


_ETATS = {couverture.VERIFIE: "✅", couverture.EN_ECHEC: "❌", couverture.NON_VERIFIE: "⚠️"}


def _attendus(run: RunResult) -> list[str]:
    """Chaque résultat attendu du cas : prouvé, en échec ou non vérifié, et par quoi (couverture.py)."""
    lignes = couverture.du_run(run)
    if not lignes:
        return []
    bloc = ["## Résultats attendus", "", "| N° | Résultat attendu | État | Preuve |", "|---|---|---|---|"]
    bloc += [f"| {ligne.attendu.numero} | {_cell(ligne.attendu.texte)} | {_ETATS[ligne.etat]} {couverture.MOTS[ligne.etat]} | "
             f"{_cell(couverture.libelle(ligne))} |" for ligne in lignes]
    reserve = couverture.reserve(lignes)
    return [*bloc, "", *([reserve, ""] if reserve else [])]


def build_report(run: RunResult) -> str:
    lines = [
        f"# Rapport : {run.case.title}",
        "",
        "| | |",
        "|---|---|",
        f"| Statut | **{STATUS_LABELS.get(run.status, run.status)}** |",
        f"| Modèle | {run.provider} ({run.model}) |",
        f"| Appels au modèle | {'aucun (démo sans IA)' if run.provider == 'scripted' else run.model_calls} |",
        f"| Oracle | {_cell(oracle_label(run))} |",
    ]
    if run.browser:
        lines.append(f"| Navigateur | {_cell(run.browser)} |")
    lines += [f"| Solution appliquée | {_cell(solution)} |" for solution in getattr(run, "solutions", None) or []]
    lines += [
        f"| Date | {run.started_at:%d/%m/%Y %H:%M} |",
        f"| Durée | {run.duration_s:.0f} s |",
        f"| Actions | {len(run.steps)} |",
    ]
    if run.unique:
        lines.append(f"| Valeur unique | `{run.unique}` : remplace {{unique}} du cas de test pendant cette exécution. "
                     "Les tests générés créent leur propre valeur à chaque lancement |")
    if getattr(run, "ads_blocked", 0):
        count = run.ads_blocked
        lines.append(f"| Publicités | {count} requête{'s' if count > 1 else ''} de régies publicitaires bloquée"
                     f"{'s' if count > 1 else ''} : aucune publicité plein écran ne couvre la page |")
    if run.case.session:
        lines.append(f"| Session | « {run.case.session} » reprise : le test commence déjà connecté |")
    if run.session_saved is not None:
        lines.append(f"| Session enregistrée | « {run.case.save_session} » ({run.session_saved.as_posix()}) : les cas qui la "
                     "reprennent commencent déjà connectés |")
    if memory_note(run):
        lines.append(f"| Mémoire | {_cell(memory_note(run))} |")
    if run.closed_shadow:
        lines.append("| Composants fermés | Shadow DOM « closed » ouverts pour le test : l'agent et les tests générés y entrent |")
    lines += [
        "",
        f"**Conclusion :** {run.summary or 'aucune'}",
        "",
        *_attendus(run),
        *_solutions(run),
        "## Étapes",
        "",
        "| N° | Action | Cible | Résultat | Raison donnée par l'agent | Capture |",
        "|---|---|---|---|---|---|",
    ]
    ignorees = couverture.sans_effet(run)  # montrées, mais pas comme des échecs : elles ne comptent pas dans le verdict
    for step in run.steps:
        action = step.action.name if step.action else "réponse illisible"
        reason = step.action.reason if step.action else step.result.detail
        if step.source == "memoire":
            reason = f"Mémoire : {reason}"
        elif step.source == "programme":  # bandeau de cookies accepté par le programme
            reason = f"Sans IA : {reason}"
        capture = f"[voir]({step.screenshot})" if step.screenshot else " "
        lines.append(
            f"| {step.number} | {action} | {_cell(_target(step))} | "
            f"{'➖ ne compte pas' if step.number in ignorees else _cell(_outcome(step))} | {_cell(reason)} | {capture} |"
        )

    lines += ["", "## Vérifications", ""]
    if run.checks:
        lines += [f"- ➖ {s.result.detail} (ne compte pas dans le verdict)" if s.number in ignorees
                  else f"- {'✅' if s.result.check else '❌'} {s.result.detail}" for s in run.checks]
    else:
        lines.append("- Aucune vérification réalisée.")

    if run.anomaly_path is not None:
        lines += ["", "## Analyse de l'échec", ""]
        if run.diagnosis:
            nature, gravite = NATURES[run.diagnosis["nature"]], GRAVITES[run.diagnosis["gravite"]].lower()
            lines += [f"- Nature probable, selon l'IA : **{nature}**, gravité {gravite}.", f"- {run.diagnosis['explication']}"]
            lines += [f"- Documentation officielle : [{source['titre']}]({source['url']})"
                      for source in run.diagnosis.get("sources", [])]
        lines.append(f"- [Fiche d'anomalie]({run.anomaly_path.name}) : étapes pour reproduire, résultat obtenu et attendu, capture.")

    generated = [
        (run.script_path, "pytest et Playwright", "pytest"),
        (run.robot_path, "Robot Framework et Selenium", "robot"),
        (run.feature_path, "scénario Gherkin en français (BDD), à lire ou à reprendre dans Squash TM ou Cucumber", None),
        (run.bdd_path, "le scénario Gherkin, exécutable avec Robot Framework", "robot"),
    ]
    generated = [(path, tools, command) for path, tools, command in generated if path is not None]
    if generated:
        lines += ["", "## Tests générés", "", "Ils rejouent les actions réussies de l'agent, sans IA :", ""]
        lines += [f"- [`{path.name}`]({path.name}) : {tools}" for path, tools, _ in generated]
        lines += ["", "```"] + [f"{command} {path.name}" for path, _, command in generated if command] + ["```"]
    if getattr(run, "postman_path", None) is not None:  # les appels d'API de la page, en collection Postman
        count = len({(call.method, call.url, call.body) for call in run.api_calls or []})
        lines += ["", "## Collection Postman", "",
                  f"La page a fait {count} appel{'s' if count > 1 else ''} d'API pendant le test. Chacun est une requête "
                  f"de [`{run.postman_path.name}`]({run.postman_path.name}), avec ses tests (statut, format, champs de la "
                  f"réponse) ; l'adresse du site est dans [`{run.postman_env_path.name}`]({run.postman_env_path.name}). "
                  "À importer dans Postman, ou à rejouer avec Newman :", "",
                  "```", f"npx newman run {run.postman_path.name} -e {run.postman_env_path.name}", "```"]
        secrets = postman.secret_variables(run)
        if secrets:
            lines += ["", f"Variables secrètes laissées vides, à remplir dans Postman ou à donner à Newman "
                          f"(--env-var nom=valeur) : {', '.join(secrets)}."]

    lines += ["", "## Cas de test exécuté", "", "```markdown", _hidden(run, run.case.text), "```", ""]
    return "\n".join(lines)


def write_report(run: RunResult) -> None:
    path = run.out_dir / "rapport.md"
    path.write_text(build_report(run), encoding="utf-8")
    run.report_path = path
