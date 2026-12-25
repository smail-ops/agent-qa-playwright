"""Analyse d'un test en échec, et fiche d'anomalie prête à reporter dans Jira, Mantis ou Squash TM.

Quand un test échoue (FAIL) ou reste bloqué, l'agent rédige une fiche
d'anomalie, comme le ferait un testeur :

- un titre et un résumé ;
- l'environnement (site, navigateur, système) ;
- les étapes pour reproduire, tirées des actions réellement réalisées ;
- le résultat obtenu et le résultat attendu ;
- la capture d'écran au moment de l'échec.

Cette partie ne dépend pas de l'IA. En plus, si un vrai modèle a mené le
test, il reçoit les faits (cas de test, historique, état final de la page)
et propose un diagnostic : bug de l'application, problème du test ou de
l'environnement, avec une gravité et une explication. C'est une proposition,
présentée comme telle : le testeur garde la décision.
"""

from __future__ import annotations

import json
import platform
import re
from typing import TYPE_CHECKING

from . import documentation
from .actions import _extract_json, au, jusqua, key_label
from .masquage import mask
from .prompts import describe_step
from .providers import ProviderError
from .runner import STOPPED_SUMMARY

if TYPE_CHECKING:
    from .providers import Provider
    from .runner import RunResult, Step

NATURES = {"bug": "Bug de l'application", "test": "Problème du test", "environnement": "Problème d'environnement"}
GRAVITES = {"bloquante": "Bloquante", "majeure": "Majeure", "mineure": "Mineure"}
_ALIASES = {"application": "bug", "anomalie": "bug", "défaut": "bug", "env": "environnement", "environment": "environnement",
            "critique": "bloquante", "bloquant": "bloquante", "majeur": "majeure", "mineur": "mineure"}
MAX_FIELD = 600  # caractères gardés par champ du diagnostic

DIAGNOSIS_PROMPT = """Tu es un testeur logiciel expérimenté. Un test automatisé vient d'échouer ou de rester bloqué.
À partir des faits fournis, et seulement d'eux, rédige le diagnostic. Réponds uniquement avec un objet JSON :
{"nature": "bug" | "test" | "environnement", "gravite": "bloquante" | "majeure" | "mineure", "titre": "...", "explication": "...", "suggestion": "..."}

- nature : "bug" si l'application ne fait pas ce que le cas de test attend : c'est le cas dès qu'un résultat attendu n'est pas obtenu alors que les étapes ont été jouées comme elles sont écrites ; "test" seulement si les faits montrent que le test n'a pas été joué comme il est écrit (étape sautée ou mal suivie, mauvais élément, mauvaise donnée, option manquante comme la vision) ou que le cas se contredit lui-même ; "environnement" si le site était indisponible, lent ou inhabituel (page d'erreur, maintenance, réseau).
- Le résultat attendu écrit dans le cas de test fait foi. Tu ne juges pas s'il est voulu, logique ou à jour : c'est le rôle du testeur et du PO. Le nom de la page, son contenu ou son but apparent ne prouvent rien. Si tu doutes du résultat attendu, garde "bug" et dis ton doute dans la suggestion.
- gravite : "bloquante" si une fonction essentielle est impossible, "majeure" si elle donne un résultat faux, "mineure" sinon.
- titre : titre de la fiche d'anomalie, une phrase courte et factuelle, comme dans Jira.
- explication : deux ou trois phrases qui relient les faits observés à ta conclusion.
- suggestion : la prochaine action conseillée au testeur, en une phrase.
- sources (facultatif) : si des extraits numérotés de la documentation officielle sont fournis et t'ont servi, leurs numéros, par exemple [1, 2].
N'invente aucun fait. Écris en français."""


# Ajouté pour une variante de Batrang, le chasseur de bugs : ses résultats attendus viennent d'une IA, pas du testeur
VARIANTE_PROMPT = """
Exception : ce cas est une variante écrite par une IA (Batrang), pas par le testeur. Ses résultats attendus sont des hypothèses : ils ne font pas foi. Si le résultat attendu de la variante n'est pas ce que ferait une application correcte (une règle que rien n'annonce, un message inventé), réponds "test". Si l'application réagit mal à ce que la variante a fait, réponds "bug".
"""


def needs_analysis(run: RunResult) -> bool:
    """Fiche d'anomalie pour un échec, ou pour un blocage qui ne vient ni d'un arrêt demandé, ni du modèle,
    ni d'une session à enregistrer d'abord : ces exécutions sont à relancer, il n'y a pas d'anomalie à décrire."""
    if run.status == "FAIL":
        return True
    if getattr(run, "interruption", None):
        return False
    return run.status == "BLOQUE" and run.summary != STOPPED_SUMMARY and not run.summary.startswith("Le modèle n'a pas pu")


def expected_results(case_text: str) -> list[str]:
    """Les lignes de la partie « Résultats attendus » du cas de test."""
    lines, inside = [], False
    for raw in case_text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            inside = bool(re.match(r"#+\s*r[ée]sultats?\s+attendus?", line, flags=re.IGNORECASE))
            continue
        if inside and line:
            lines.append(re.sub(r"^([-*]|\d+[.)])\s+", "", line))
    return lines


def _failure_index(run: RunResult) -> int:
    """Position de l'étape qui fait échouer le test : première vérification en échec, sinon dernière erreur."""
    for index, step in enumerate(run.steps):
        if step.result.check is False:
            return index
    errors = [index for index, step in enumerate(run.steps) if not step.result.ok]
    return errors[-1] if errors else len(run.steps) - 1


def _quoted(value: str) -> str:
    return f"« {value} »"


def reproduction_step(step: Step) -> str | None:
    """Une étape pour reproduire, à l'infinitif comme dans un cas de test. None pour une vérification.

    La réponse à une fenêtre JavaScript accompagne l'action qui l'a ouverte.
    """
    action, result = step.action, step.result
    if action is None or action.name.startswith("check_") or action.name in ("finish", "dialog"):
        return None
    line = _action_line(action, result)
    if line is not None and result.opened_tab:
        line += ", ce qui ouvre un nouvel onglet"
    if line is not None and result.dialog is not None:
        answer = "OK" if result.dialog["accepted"] else "Annuler"
        line += f", puis répondre {answer} à la fenêtre {_quoted(' '.join(str(result.dialog['message']).split()))}"
    return line


def _action_line(action, result) -> str | None:
    args = action.args
    if action.name == "goto":
        return f"Ouvrir {args['url']}"
    if action.name == "cookies":
        return f"Accepter le bandeau de cookies ({_quoted(args['bouton'])})"
    if action.name == "switch_tab":
        return f"Revenir à l'onglet n°{args['index']}"
    if action.name == "scroll" and "ref" not in args:
        return "Faire défiler la page jusqu'en bas" if args["to"] == "bottom" else "Remonter en haut de la page"
    if action.name == "press" and "ref" not in args:
        return f"Appuyer sur la touche {key_label(args['key'])}"
    if action.name == "wait":
        if "text" in args:
            return f"Attendre l'affichage de {_quoted(args['text'])} ({args['seconds']} s au plus)"
        return f"Attendre {args['seconds']} secondes"
    element = result.element
    if element is not None:
        noun = element.noun()[0]
        target = f"{noun} {_quoted(element.label())}"
        if element.frame:
            target += f" du cadre {_quoted(element.frame_label())}"
    else:
        target = f"l'élément [{args.get('ref')}]"
    if action.name == "fill":
        return f"Saisir {_quoted(args['text'])} dans {target}"
    if action.name == "click":
        if args.get("double"):
            return f"Double-cliquer sur {target}"
        if args.get("button") == "right":
            return f"Faire un clic droit sur {target}"
        return f"Cliquer sur {target}"
    if action.name == "press":
        return f"Appuyer sur la touche {key_label(args['key'])} dans {target}"
    if action.name == "hover":
        return f"Survoler {target}"
    if action.name == "scroll":
        return f"Faire défiler la page {jusqua(target)}"
    if action.name == "upload":
        return f"Joindre le fichier {_quoted(args['file'])} {au(target)}"
    if action.name == "drag":
        destination = result.target
        where = f"{destination.noun()[0]} {_quoted(destination.label())}" if destination is not None else f"l'élément [{args['to']}]"
        return f"Glisser {target} sur {where}"
    if action.name == "select":
        return f"Choisir {_quoted(args['value'])} dans {target}"
    return None


def reproduction_steps(run: RunResult) -> list[str]:
    """Les actions réalisées jusqu'à l'échec. L'action qui échoue est gardée, avec son erreur."""
    stop = _failure_index(run)
    lines = []
    for step in run.steps[: stop + 1]:
        line = reproduction_step(step)
        if line is None or (not step.result.ok and step is not run.steps[stop]):
            continue  # une tentative ratée, puis corrigée par l'agent, n'aide pas à reproduire
        if not step.result.ok:
            line += f" (l'action échoue : {step.result.detail})"
        lines.append(line)
    return lines


def _system() -> str:
    if platform.system() == "Darwin" and platform.mac_ver()[0]:
        return f"macOS {platform.mac_ver()[0]}"
    return f"{platform.system()} {platform.release()}".strip()


def technical_error(run: RunResult) -> str | None:
    """Le message de la dernière erreur technique de Playwright pendant le test (délai dépassé, élément masqué...)."""
    errors = [step.result.detail for step in run.steps if not step.result.ok and "Erreur Playwright" in step.result.detail]
    return errors[-1] if errors else None


def read_documentation(run: RunResult) -> documentation.Lecture | None:
    """Pour une erreur technique, les extraits de la documentation officielle de Playwright qui en parlent."""
    error = technical_error(run)
    pages = documentation.error_pages(error) if error else []
    return documentation.read(error, pages) if pages else None


def build_diagnosis_request(run: RunResult, lecture: documentation.Lecture | None = None) -> str:
    """Les faits envoyés au modèle. Comme pendant le test, les données personnelles de la page sont masquées."""
    history = "\n".join(describe_step(step) for step in run.steps)
    failed = [step.result.detail for step in run.steps if step.result.check is False]
    page = run.final_page.to_prompt(max_text=2500) if run.final_page is not None else "(non disponible)"
    facts = (
        f"## Statut du test : {run.status}\n{run.summary}\n\n"
        f"## Actions réalisées\n{history}\n\n"
        f"## Vérifications en échec\n" + ("\n".join(f"- {d}" for d in failed) or "(aucune)") + "\n\n"
        f"## Page à la fin du test\n{page}\n\n"
    )
    docs = ""
    if lecture is not None and lecture.extraits:
        docs = ("## Documentation officielle de Playwright (extraits numérotés)\n\n"
                + "\n\n".join(extrait.to_prompt() for extrait in lecture.extraits) + "\n\n")
    hide = run.coffre.hide if run.coffre is not None else (lambda text: text)  # sans mot de passe, même affiché
    return f"## Cas de test\n{hide(run.case.text)}\n\n{mask(hide(facts), run.case.text)}{docs}Rédige le diagnostic en JSON."


def parse_diagnosis(raw: str) -> dict:
    """Contrôle la réponse du modèle : champs attendus, valeurs connues, longueur raisonnable."""
    try:
        data = json.loads(_extract_json(raw))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"réponse illisible ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError("un objet JSON est attendu")
    nature = str(data.get("nature", "")).strip().lower()
    gravite = str(data.get("gravite", data.get("gravité", ""))).strip().lower()
    nature, gravite = _ALIASES.get(nature, nature), _ALIASES.get(gravite, gravite)
    if nature not in NATURES:
        raise ValueError(f"nature « {nature} » inconnue")
    if gravite not in GRAVITES:
        raise ValueError(f"gravité « {gravite} » inconnue")
    fields = {}
    for name in ("titre", "explication", "suggestion"):
        value = " ".join(str(data.get(name) or "").split())
        if not value:
            raise ValueError(f"champ « {name} » vide")
        fields[name] = value if len(value) <= MAX_FIELD else value[: MAX_FIELD - 1] + "…"
    numbers = data.get("sources")
    cited = [n for n in numbers if isinstance(n, int) and not isinstance(n, bool)] if isinstance(numbers, list) else []
    return {"nature": nature, "gravite": gravite, **fields, "sources": cited}


def _failure_capture(run: RunResult) -> list[tuple[str, bytes]]:
    """Le modèle revoit la capture que l'IA a déjà reçue à l'étape qui échoue : celle d'Oracle, ou celle du pilote
    avec la vision. Les données personnelles y sont cachées.

    Jamais la capture du rapport (step.screenshot) : elle n'est pas masquée, elle ne part donc pas à l'IA.
    """
    if not run.steps:
        return []
    step = run.steps[_failure_index(run)]
    try:
        return [("image/jpeg", (run.out_dir / step.vu).read_bytes())] if getattr(step, "vu", None) else []
    except OSError:
        return []


def diagnose(run: RunResult, provider: Provider) -> tuple[dict | None, str]:
    """Demande le diagnostic au modèle. Renvoie (diagnostic, raison s'il manque)."""
    if provider.name == "scripted":
        return None, "démo sans IA : pas de diagnostic du modèle"
    lecture = read_documentation(run)  # erreur technique : la documentation officielle, lue par le programme
    try:
        consigne = DIAGNOSIS_PROMPT + (VARIANTE_PROMPT if getattr(run.case, "origine", None) is not None else "")
        raw = provider.complete(consigne, build_diagnosis_request(run, lecture), _failure_capture(run), 4000)
        run.model_calls += 1
        diagnosis = parse_diagnosis(raw)
        # Les liens viennent des extraits fournis par le programme : le modèle ne peut citer que ceux-là
        diagnosis["sources"] = documentation.cited(lecture, diagnosis["sources"]) if lecture is not None else []
        return diagnosis, ""
    except ProviderError as exc:  # quota, réseau : la fiche reste utile sans le diagnostic
        return None, f"le modèle n'a pas pu répondre ({str(exc)[:200]})"
    except ValueError as exc:
        return None, f"diagnostic inutilisable : {exc}"


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip() or " "


def _contenu(run: RunResult, diagnosis: dict | None, missing: str = "") -> dict:
    """Le contenu de la fiche, indépendant de sa forme : le texte (anomalie.md) et la page (anomalie.html) disent la même chose."""
    failing = run.steps[_failure_index(run)] if run.steps else None
    failed_checks = [step.result.detail for step in run.steps if step.result.check is False]
    obtenu = list(failed_checks) or ([failing.result.detail] if failing is not None else [])
    if run.final_page is not None:
        obtenu.append(f"Page affichée à la fin : {run.final_page.url} (titre : « {run.final_page.title} »)")
    case_text = run.coffre.hide(run.case.text) if run.coffre is not None else run.case.text  # sans mot de passe
    pieces = [(label, path.name, "il rejoue le parcours et reproduit l'échec")
              for path, label in ((run.script_path, "Test pytest"), (run.robot_path, "Test Robot Framework")) if path is not None]
    if run.feature_path is not None:
        pieces.append(("Scénario Gherkin", run.feature_path.name, "le parcours en langage métier, à joindre au ticket"))
    return {
        "genre": "Fiche d'anomalie" if run.status == "FAIL" else "Analyse du blocage",
        "titre": diagnosis["titre"] if diagnosis else (failed_checks[0] if failed_checks else run.summary),
        "nature": NATURES[diagnosis["nature"]] if diagnosis else "",  # "" : à qualifier
        "gravite": GRAVITES[diagnosis["gravite"]] if diagnosis else "",
        "environnement": ", ".join([run.browser or "Chromium (Playwright)", "fenêtre 1280 × 800", _system()]),
        "resume": run.summary or "Aucune conclusion.",
        "etapes": reproduction_steps(run) or ["Ouvrir " + run.case.url],
        "obtenu": obtenu,
        "attendu": expected_results(case_text) or ["Voir le cas de test ci-dessous."],
        "capture": (failing.number, failing.screenshot) if failing is not None and failing.screenshot else None,
        "pieces": pieces,
        "cas": case_text,
    }


def build_anomaly(run: RunResult, diagnosis: dict | None, missing: str = "") -> str:
    """La fiche d'anomalie en Markdown : à coller dans un ticket."""
    fiche = _contenu(run, diagnosis, missing)
    nature = f"{fiche['nature']} (avis de l'IA)" if fiche["nature"] else "À qualifier"
    lines = [
        f"# {fiche['genre']} : {fiche['titre']}",
        "",
        "| | |",
        "|---|---|",
        f"| Cas de test | {_cell(run.case.title)} |",
        f"| Statut du test | {'❌ FAIL' if run.status == 'FAIL' else '⚠️ BLOQUÉ'} |",
        f"| Gravité proposée | {fiche['gravite'] or 'À qualifier'} |",
        f"| Nature probable | {nature} |",
        f"| Date | {run.started_at:%d/%m/%Y %H:%M} |",
        f"| Site testé | {_cell(run.case.url)} |",
        f"| Environnement | {_cell(fiche['environnement'])} |",
        "",
        "## Résumé",
        "",
        fiche["resume"],
        "",
        "## Étapes pour reproduire",
        "",
    ]
    lines += [f"{number}. {line}" for number, line in enumerate(fiche["etapes"], 1)]
    lines += ["", "## Résultat obtenu", ""] + [f"- {line}" for line in fiche["obtenu"]]
    lines += ["", "## Résultat attendu", ""] + [f"- {line}" for line in fiche["attendu"]]
    if fiche["capture"]:
        numero, capture = fiche["capture"]
        lines += ["", "## Capture au moment de l'échec", "", f"![Étape {numero}]({capture})"]

    lines += ["", "## Diagnostic proposé par l'IA", ""]
    if diagnosis:
        lines += [
            f"**{NATURES[diagnosis['nature']]}**, gravité {GRAVITES[diagnosis['gravite']].lower()}.",
            "",
            diagnosis["explication"],
            "",
            f"**Suggestion :** {diagnosis['suggestion']}",
            "",
        ]
        if diagnosis.get("sources"):
            lines += ["**Dans la documentation officielle :**", ""]
            lines += [f"- [{source['titre']}]({source['url']})" for source in diagnosis["sources"]] + [""]
        lines.append(_A_CONFIRMER_MD)
    else:
        lines.append(f"Pas de diagnostic : {missing or 'non demandé'}.")

    lines += ["", "## Pièces jointes", "", "- [Rapport complet de l'exécution](rapport.md)"]
    lines += [f"- [{label}]({name}) : {note}" for label, name, note in fiche["pieces"]]
    lines += ["", "## Cas de test exécuté", "", "```markdown", fiche["cas"], "```", ""]
    return "\n".join(lines)


_A_CONFIRMER = "Diagnostic proposé par le modèle à partir des faits ci-dessus : à confirmer par un testeur."
_A_CONFIRMER_MD = f"_{_A_CONFIRMER}_"
PAGE = "anomalie.html"  # la fiche en page, à côté de anomalie.md
_STYLE_PAGE = """
body{overflow-wrap:break-word}
.avis{grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}.avis .carte b{font-size:1.25rem}
.capture{display:block;max-width:100%;border:1px solid var(--trait);border-radius:6px}
pre{white-space:pre-wrap;background:var(--fond-2);border:1px solid var(--trait);border-radius:6px;padding:.8rem;font-size:.85rem}
summary{cursor:pointer}
@media print{a{color:inherit}.capture{max-width:70%}}
"""


def build_anomaly_html(run: RunResult, diagnosis: dict | None, missing: str = "") -> str:
    """La même fiche en page : thème d'Alfred, fond blanc à l'impression, aucun script. Le texte du modèle et celui de la
    page testée y restent du texte. Ses liens s'ouvrent dans un onglet : dans Alfred, la fenêtre garde la fiche."""
    import html

    from .smoke import META_SECURITE, PASSAGE, STYLE_RAPPORT  # ici : smoke.py est lourd, et la fiche en texte n'en a pas besoin

    e = html.escape
    fiche = _contenu(run, diagnosis, missing)
    titre = f"{fiche['genre']} : {fiche['titre']}"
    mot, classe, _ = PASSAGE.get(run.status, PASSAGE["BLOQUE"])

    def liste(balise: str, lignes: list[str]) -> str:
        return f"<{balise}>" + "".join(f"<li>{e(ligne)}</li>" for ligne in lignes) + f"</{balise}>"

    gravite = (f'<b class="g-{e(fiche["gravite"])}">{e(fiche["gravite"])}</b>' if fiche["gravite"] else "<b>À qualifier</b>")
    nature = (f"<b>{e(fiche['nature'])}</b>Nature probable, selon l&#x27;IA" if fiche["nature"] else "<b>À qualifier</b>Nature probable")
    corps = [
        f"<h1>{e(titre)}</h1>",
        f'<p class="meta">{e(run.case.title)} · {run.started_at:%d/%m/%Y à %H:%M} · {e(run.case.url)}</p>',
        "<h2>En bref</h2>",
        f'<p><span class="verdict {classe}">{e(mot)}</span> {e(fiche["resume"])}</p>',
        f'<div class="indicateurs avis"><div class="carte">{gravite}Gravité proposée</div><div class="carte">{nature}</div></div>',
        f'<p class="meta">Environnement : {e(fiche["environnement"])}</p>',
        "<h2>Étapes pour reproduire</h2>", liste("ol", fiche["etapes"]),
        "<h2>Résultat obtenu</h2>", liste("ul", fiche["obtenu"]),
        "<h2>Résultat attendu</h2>", liste("ul", fiche["attendu"]),
    ]
    if fiche["capture"]:
        numero, capture = fiche["capture"]
        legende = f"La page à l'étape {numero}, au moment de l'échec"
        corps += ["<h2>Capture au moment de l&#x27;échec</h2>",
                  f'<p><a href="{e(str(capture))}"><img class="capture" src="{e(str(capture))}" alt="{e(legende)}"></a></p>']
    corps.append("<h2>Diagnostic proposé par l&#x27;IA</h2>")
    if diagnosis:
        corps += [f"<p><b>{e(NATURES[diagnosis['nature']])}</b>, gravité {e(GRAVITES[diagnosis['gravite']].lower())}.</p>",
                  f"<p>{e(diagnosis['explication'])}</p>", f"<p><b>Suggestion :</b> {e(diagnosis['suggestion'])}</p>"]
        sources = [source for source in diagnosis.get("sources") or [] if str(source.get("url", "")).startswith("https://")]
        if sources:
            corps.append("<p><b>Dans la documentation officielle :</b></p><ul>" + "".join(
                f'<li><a href="{e(source["url"])}" rel="noopener">{e(source["titre"])}</a></li>' for source in sources) + "</ul>")
        corps.append(f'<p class="meta">{e(_A_CONFIRMER)}</p>')
    else:
        corps.append(f"<p>Pas de diagnostic : {e(missing or 'non demandé')}.</p>")
    corps.append("<h2>Pièces jointes</h2><ul><li><a href=\"rapport.html\">Rapport complet de l&#x27;exécution</a></li>" + "".join(
        f'<li><a href="{e(name)}">{e(label)}</a> : {e(note)}</li>' for label, name, note in fiche["pieces"]) + "</ul>")
    corps.append(f"<details><summary>Cas de test exécuté</summary><pre>{e(fiche['cas'])}</pre></details>")
    return (f'<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">{META_SECURITE}'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><base target="_blank">\n'
            f"<title>{e(titre)}</title><style>{STYLE_RAPPORT}{_STYLE_PAGE}</style></head><body>\n" + "\n".join(corps)
            + "\n</body></html>\n")


def write_anomaly(run: RunResult, diagnosis: dict | None, missing: str = "") -> None:
    """Écrit la fiche deux fois : en texte (anomalie.md, à coller dans un ticket) et en page (anomalie.html, à lire)."""
    path = run.out_dir / "anomalie.md"
    path.write_text(build_anomaly(run, diagnosis, missing), encoding="utf-8")
    page = run.out_dir / PAGE
    page.write_text(build_anomaly_html(run, diagnosis, missing), encoding="utf-8")
    run.anomaly_path, run.anomaly_html_path, run.diagnosis = path, page, diagnosis
