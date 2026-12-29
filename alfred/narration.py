"""Ce qu'Alfred affiche et dit, en français, à partir des actions de l'agent.

Deux registres : un libellé court pour le journal (« Clic sur le bouton
« Login » ») et une phrase à la première personne, lue à voix haute
(« Je clique sur le bouton « Login ». »). Les mots de passe ne sont jamais
affichés ni prononcés.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from agent import couverture
from agent.actions import key_label
from agent.libelles import action_label, element_name, is_secret, q, state_word, times  # noqa: F401 (repris par les tests)
from agent.runner import STOPPED_SUMMARY
from agent.solutions import phrase

if TYPE_CHECKING:
    from agent.actions import Action
    from agent.browser import Element, Observation
    from agent.runner import RunResult, Step

MAX_SPOKEN = 220  # au-delà, la phrase lue à voix haute est coupée
MAX_VERDICT = 260  # la phrase du verdict est plus longue : elle dit d'abord ce qui a été constaté

# Nature probable de l'échec, selon le diagnostic du modèle
_NATURE_SPEECH = {"bug": "d'un bug de l'application", "test": "d'un problème du test lui-même",
                  "environnement": "d'un problème d'environnement, par exemple le site indisponible"}


def find_element(action: Action, observation: Observation | None, arg: str = "ref") -> Element | None:
    """Élément visé par l'action (ou, avec arg="to", celui où déposer), retrouvé grâce à son numéro."""
    if observation is None or arg not in action.args:
        return None
    return next((e for e in observation.elements if e.ref == action.args[arg]), None)


def action_speech(action: Action, element: Element | None = None, number: int = 0) -> str:
    """Ce qu'Alfred annonce avant d'agir."""
    args = action.args
    if action.name == "click" and args.get("double"):
        return f"Je double-clique sur {element_name(element)}."
    if action.name == "click" and args.get("button") == "right":
        return f"Je fais un clic droit sur {element_name(element)}."
    if action.name == "press":
        return f"J'appuie sur la touche {key_label(args['key'])}."
    if action.name == "hover":
        return f"Je survole {element_name(element)}."
    if action.name == "scroll":
        return "Je fais défiler la page." if args.get("to") != "top" else "Je remonte en haut de la page."
    if action.name == "upload":
        return f"Je joins le fichier {q(args['file'])}."
    if action.name == "drag":
        return f"Je glisse {element_name(element)} pour le déposer."
    if action.name == "switch_tab":
        return f"Je passe sur l'onglet {args['index']}."
    if action.name == "goto":
        return "J'ouvre la page du cas de test." if number == 1 else "J'ouvre une nouvelle page."
    if action.name == "cookies":
        return "J'accepte le bandeau de cookies."
    if action.name == "fill":
        if is_secret(element):
            return "Je saisis le mot de passe."
        return f"Je saisis {q(args['text'])} dans {element_name(element)}."
    if action.name == "click":
        return f"Je clique sur {element_name(element)}."
    if action.name == "select":
        return f"Je choisis {q(args['value'])}."
    if action.name == "check_text":
        verb = "ne s'affiche pas" if args.get("absent") else "s'affiche"
        return f"Je vérifie que {'le titre ' if args.get('titre') else ''}{q(args['text'])} {verb}."
    if action.name == "check_url":
        return "Je vérifie l'adresse de la page."
    if action.name == "check_order":
        texts = args["texts"]
        if len(texts) == 2:
            return f"Je vérifie que {q(texts[0])} apparaît avant {q(texts[1])}."
        return f"Je vérifie l'ordre de {len(texts)} éléments, en commençant par {q(texts[0])}."
    if action.name == "check_count":
        if args["count"] == 0:
            return f"Je vérifie que {q(args['text'])} n'apparaît pas."
        return f"Je vérifie que {q(args['text'])} apparaît {times(args['count'])}."
    if action.name == "wait":
        if "text" in args:
            return f"J'attends que {q(args['text'])} s'affiche."
        return f"J'attends {args['seconds']} secondes."
    if action.name == "dialog":
        return f"À la prochaine fenêtre, je répondrai {'OK' if args['accept'] else 'Annuler'}."
    if action.name == "check_value":
        if is_secret(element):
            return "Je vérifie le mot de passe saisi."
        if args.get("regex"):
            return f"Je vérifie le format de {element_name(element)}."
        if args["value"] == "":
            return f"Je vérifie que {element_name(element)} est vide."
        return f"Je vérifie le contenu de {element_name(element)}."
    if action.name == "check_state":
        return f"Je vérifie que {element_name(element)} est {state_word(args['state'], element)}."
    if action.name == "check_visual":
        return f"Ce résultat se vérifie à l'œil : {args['expected']}."
    return ""


def step_speech(step: Step) -> str | None:
    """Ce qu'Alfred dit une fois l'étape réalisée : seulement ce qui compte."""
    result = step.result
    if step.action is None:
        return "Je n'ai pas compris la réponse du modèle. Je lui redemande."
    if result.check is True:
        return "C'est vérifié."
    if result.check is False:
        return f"La vérification a échoué. {result.detail}"
    if not result.ok:
        return "L'action n'a pas abouti. Je cherche une autre solution."
    if result.opened_tab:
        return "Un nouvel onglet s'est ouvert : je continue dedans."
    if result.dialog is not None:  # fenêtre JavaScript ouverte par l'action
        answer = "OK" if result.dialog["accepted"] else "Annuler"
        return _cut(f"Une fenêtre affichait {q(' '.join(str(result.dialog['message']).split()))}. J'ai répondu {answer}.")
    return None


def memory_speech(steps: int) -> str:
    """Annonce du rejeu d'un parcours mémorisé."""
    return f"Je connais déjà ce parcours, en {steps} étape{'s' if steps > 1 else ''}. Je le rejoue sans faire appel à l'IA."


def heal_speech(number: int, provider_label: str, incomplet: bool = False) -> str:
    """Annonce de l'auto-réparation : le site a changé, le modèle prend le relais.

    incomplet : le site n'a pas changé. Le parcours en mémoire ne prouvait pas tous les résultats attendus (un parcours
    gardé avant que le verdict l'exige) : le modèle vérifie ce qui manque.
    """
    if incomplet:
        return (f"Le parcours en mémoire ne prouve pas tous les résultats attendus. Je demande à {provider_label} "
                "de vérifier ce qui manque.")
    return f"Le site a changé à l'étape {number}. Je demande à {provider_label} de trouver le nouveau chemin."


def oracle_speech() -> str:
    """Un résultat se vérifie à l'œil : l'agent de vision regarde l'écran."""
    return "Je demande à Oracle de regarder l'écran."


def analysis_speech() -> str:
    return "J'analyse l'échec pour rédiger la fiche d'anomalie."


def wait_speech(seconds: float) -> str:
    """Annonce d'une pause imposée par le quota de l'API."""
    n = max(1, round(seconds))
    return f"Le quota du modèle est atteint pour cette minute. Je patiente {n} seconde{'s' if n > 1 else ''}, puis je reprends."


def start_speech(title: str, provider_label: str) -> str:
    return f"Très bien. Je lance {title}, avec {provider_label}."


def done_speech(run: RunResult, stopped: bool, proposees: list | tuple = ()) -> str:
    """Annonce du verdict. proposees : les solutions proposées après un blocage ou un échec (agent/solutions.py)."""
    if stopped and run.summary == STOPPED_SUMMARY:
        return "Mission arrêtée, comme demandé. Le rapport des étapes réalisées est prêt."
    if run.status == "PASS" and run.healed_at is not None and getattr(run, "incomplet", False):
        return ("Mission accomplie. J'ai complété le parcours en mémoire avec les vérifications qui manquaient. "
                "Les tests générés sont prêts.")
    if run.status == "PASS" and run.healed_at is not None:
        return "Mission accomplie. J'ai réparé le parcours et mis ma mémoire à jour. Les tests générés sont prêts."
    if run.status == "PASS" and run.memory_replayed and run.model_calls == 0:
        return "Mission accomplie, sans aucun appel à l'IA : j'ai rejoué le parcours en mémoire."
    if run.status == "PASS":
        return "Mission accomplie : le test est réussi. Les tests pytest, Robot Framework et Gherkin sont prêts."
    # Un échec ou un blocage : la raison d'abord, puis l'avis de l'IA et la fiche s'ils tiennent en entier
    failed = run.status == "FAIL"
    opening = "Le test a échoué." if failed else "Je n'ai pas pu aller au bout."
    sheet = "La fiche d'anomalie est prête." if failed else "L'analyse du blocage est prête."
    opinion = f"D'après mon analyse, il s'agit probablement {_NATURE_SPEECH[run.diagnosis['nature']]}." if run.diagnosis else ""
    room = MAX_VERDICT - (len(opinion) + 1 if opinion else 0)
    finding = _finding(run)  # une vérification en échec donne toujours un échec, jamais un blocage (voir final_status)
    if finding:
        start = _shorten(f"{opening[:-1]} : {finding}", room - 1)
        start += "" if start.endswith("…") else "."
    else:
        start = f"{opening} {_sentences(run.summary, room - len(opening) - 1)}".strip()
    return _fit(start, opinion, sheet if run.diagnosis or run.anomaly_path is not None else "", proposal_speech(proposees))


def _finding(run: RunResult) -> str:
    """Ce qui fait échouer le test, tel qu'il a été constaté : la première vérification en échec, en une phrase.
    Seulement celles qui comptent dans le verdict (couverture.echecs)."""
    failed = [step.result for step in couverture.echecs(run)]
    if not failed:
        return ""
    first = failed[0]
    # « Avis de l'IA sur la capture d'écran (non conforme) : Les deux images... » se dit « à l'écran, les deux images... »
    text = f"à l'écran, {_lower(first.detail.partition(' : ')[2])}" if first.by_ai and " : " in first.detail else first.detail
    others = len(failed) - 1
    more = f", et {others} autre{'s' if others > 1 else ''} vérification{'s' if others > 1 else ''} en échec" if others else ""
    return _lower(_split_sentences(text)[0].rstrip(".")) + more


def _lower(text: str) -> str:
    """Après deux-points, une minuscule : « Texte absent » devient « texte absent », « L'adresse » devient « l'adresse ».
    Un sigle (« URL ») reste tel quel."""
    return text[0].lower() + text[1:] if len(text) > 1 and (text[1].islower() or text[1] in "'’") else text


def _split_sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+", " ".join(text.split())) if part] or [""]


def _sentences(text: str, limit: int) -> str:
    """Les premières phrases du texte qui tiennent dans la limite ; si la première est trop longue, elle est coupée à un mot."""
    kept = ""
    for sentence in _split_sentences(text):
        if len(kept) + len(sentence) + (1 if kept else 0) > limit:
            break
        kept += (" " if kept else "") + sentence
    return kept or _shorten(_split_sentences(text)[0], limit)


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(limit - 1, 1)].rsplit(" ", 1)[0] + "…"


def _fit(start: str, *more: str) -> str:
    """La phrase du verdict : le début toujours, puis chaque suite si elle tient en entier."""
    text = start
    for sentence in more:
        if sentence and len(text) + 1 + len(sentence) <= MAX_VERDICT:
            text += " " + sentence
    return text


def _cut(text: str) -> str:
    return text if len(text) <= MAX_SPOKEN else text[: MAX_SPOKEN - 1].rsplit(" ", 1)[0] + "…"


# --- Relance des tests en échec : plusieurs missions à la suite ------------------------------


def _code(title: str) -> str:
    """« CT-20 Formulaire de contact » donne « CT-20 » ; un titre sans code reste entier."""
    first = title.split()[0] if title.split() else title
    return first if any(ch.isdigit() for ch in first) and "-" in first else title


def _liste(items: list[str]) -> str:
    """« CT-04 », « CT-04 et CT-14 », « CT-04, CT-14 et CT-20 »."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " et " + items[-1]


def relaunch_speech(titles: list[str], skipped: int = 0) -> str:
    """Annonce de la relance : combien de tests, lesquels."""
    codes = [_code(title) for title in titles]
    shown = codes if len(codes) <= 5 else codes[:5] + [f"{len(codes) - 5} autres"]
    text = (f"Je relance le test en échec : {codes[0]}." if len(codes) == 1
            else f"Je relance les {len(codes)} tests en échec, l'un après l'autre : {_liste(shown)}.")
    if skipped:
        text += f" {skipped} autre{'s' if skipped > 1 else ''} n'{'ont' if skipped > 1 else 'a'} pas de démo sans IA."
    return text


def nothing_to_relaunch_speech() -> str:
    return "Aucun test en échec dans les derniers résultats : il n'y a rien à relancer."


# --- Solutions en cas de pépin (agent/solutions.py) : proposées à la fin, appliquées par le testeur ---

MAX_PROPOSITION = 110  # caractères : au-delà, la proposition se lit mieux qu'elle ne s'écoute


def proposal_speech(proposees: list | tuple) -> str:
    """La fin du verdict : la première solution qu'Alfred peut appliquer, si elle se dit vite. Sinon, elle est à l'écran.
    L'avis de l'IA, seul, n'ajoute rien : le verdict le dit déjà (« D'après mon analyse... »)."""
    proposees = [solution for solution in proposees if solution.source == "programme"]
    if not proposees:
        return ""
    premiere = next((solution for solution in proposees if solution.applicable), None)
    dite = f"Je propose : {_geste(premiere)}" if premiere is not None else ""
    return dite if dite and len(dite) <= MAX_PROPOSITION else "Ma proposition est à l'écran."


def _geste(solution) -> str:
    """Ce que la solution fait, sans la suite de la proposition (elle est à l'écran) : « Relancer. Si l'erreur revient... »
    donne « relancer. », « Relancer avec une pause de 2 secondes entre les actions : la page... » s'arrête aux deux-points."""
    return _lower(phrase(_split_sentences(phrase(solution.proposition))[0].split(" : ")[0]))


def solution_speech(solution) -> str:
    """Le testeur a cliqué sur « Appliquer »."""
    return f"J'applique la solution : {_geste(solution)}"


def solution_note(solution) -> str:
    """La note du journal, au départ de la relance."""
    return f"Solution appliquée : {_geste(solution)}"


def solution_trace(solution) -> str:
    """La trace dans le rapport de la relance : ce qui a été appliqué, et le pépin qui l'a demandé."""
    return f"{phrase(solution.proposition)} Pépin d'avant : {phrase(solution.constat)}"


# --- Solution appliquée : la session que le cas reprend n'est pas enregistrée ------------------------


def prerequisite_speech(session: str, prealable: str, demande: str) -> str:
    """Annonce de la solution : le cas qui enregistre la session est joué d'abord."""
    return (f"La session « {session} » n'est pas encore enregistrée. Je lance d'abord {_code(prealable)}, qui l'enregistre, "
            f"puis {_code(demande)}.")


def prerequisite_note(session: str, prealable: str, demande: str, position: int) -> str:
    """La ligne du journal, pour chacune des deux missions."""
    if position == 1:
        return (f"Solution appliquée : la session « {session} » manquait. {_code(prealable)} est lancé d'abord pour l'enregistrer, "
                f"puis {_code(demande)}.")
    return f"Cas demandé : {_code(demande)}, avec la session « {session} » enregistrée à l'instant par {_code(prealable)}."


def prerequisite_next_speech(session: str, prealable: str, demande: str, position: int, reussi: bool, suite: bool) -> str:
    """Après le cas préalable : la suite, ou pourquoi il n'y en a pas. Après le cas demandé : rien, son verdict suffit."""
    if position > 1:
        return ""
    if suite:
        return f"La session « {session} » est enregistrée. Je lance maintenant {_code(demande)}."
    if reussi:  # arrêt demandé entre les deux
        return f"Je ne lance pas {_code(demande)}, comme demandé."
    return f"{_code(prealable)} n'a pas réussi : la session « {session} » n'est pas enregistrée, je ne lance pas {_code(demande)}."


def prerequisite_trace(session: str, prealable: str) -> str:
    """La trace gardée dans le rapport du cas demandé."""
    return f"La session « {session} » manquait : {_code(prealable)} a été lancé d'abord pour l'enregistrer."


def series_start_speech(position: int, total: int) -> str:
    return f"Test {position} sur {total}."


def series_next_speech(position: int, total: int) -> str:
    return f"Je passe au test suivant, {position} sur {total}."


def series_done_speech(results: list[tuple[str, str]], total: int, stopped: bool = False) -> str:
    """Bilan de la relance : réussis, et ceux qui échouent encore."""
    passed = sum(1 for _, status in results if status == "PASS")
    still = [_code(title) for title, status in results if status != "PASS"]
    if stopped and len(results) < total:
        text = f"Relance arrêtée après {len(results)} test{'s' if len(results) > 1 else ''} sur {total}."
    else:
        text = "Relance terminée."
    text += f" {passed} réussi{'s' if passed > 1 else ''} sur {len(results)}."
    if still:
        text += f" Toujours en échec : {_liste(still[:5])}." if len(still) <= 5 else f" {len(still)} échouent encore."
    return _cut(text)


# --- Batrang, le chasseur de bugs : une seconde IA écrit des variantes, Alfred les joue ------------


def batrang_proposal_speech(count: int, title: str, discarded: int = 0) -> str:
    """Les variantes sont prêtes. Rien ne se joue tant que le testeur n'a pas coché."""
    text = (f"J'ai une variante pour {_code(title)}. Rien ne part sans votre accord : cochez-la pour que je la joue." if count == 1
            else f"J'ai {count} variantes pour {_code(title)}. Rien ne part sans votre accord : cochez celles que je dois jouer.")
    if discarded:
        text += (" Le programme en a écarté une : la raison est dans la fenêtre." if discarded == 1
                 else f" Le programme en a écarté {discarded} : les raisons sont dans la fenêtre.")
    return text


def batrang_start_speech(count: int, title: str) -> str:
    return (f"Je joue la variante de {_code(title)}." if count == 1
            else f"Je joue {count} variantes de {_code(title)}, l'une après l'autre.")


def variant_note(position: int, total: int, name: str, technique: str = "") -> str:
    """La ligne du journal au départ d'une variante : « Batrang, variante 2 sur 3 : V4 Mot de passe vide (champ vide). »"""
    return f"Batrang, variante {position} sur {total} : {name}" + (f" ({technique})" if technique else "") + "."


def variant_start_speech(position: int, total: int, title: str) -> str:
    return _cut(f"Variante {position} sur {total} : {title.rstrip('.')}.")


def variant_done_speech(word: str, finding: str, severity: str = "") -> str:
    """Ce qu'a donné une variante : le mot de la chasse (« Bug à confirmer »), puis ce qui a été constaté."""
    start = f"{word} : {_lower(_shorten(finding.rstrip('.'), MAX_SPOKEN))}."
    return _fit(start, f"Gravité {severity}, selon l'IA." if severity else "")


def batrang_done_speech(sentence: str, classe: str, stopped: bool, written: bool = True) -> str:
    """La fin de la chasse : son résultat, et le rappel qu'un défaut trouvé par une variante reste à confirmer."""
    return " ".join(part for part in ("Chasse arrêtée." if stopped else "Chasse terminée.", sentence,
                                      "Ce sont des pistes, à confirmer par un testeur." if classe == "KO" else "",
                                      "La page de la chasse est prête." if written
                                      else "La page de la chasse n'a pas pu être écrite.") if part)


# Après une chasse, le testeur décide de chaque bug à confirmer : rejouer, confirmer, fausse piste


def batrang_replay_start_speech(number: int, title: str, headed: bool) -> str:
    return f"Je rejoue la variante V{number} de {_code(title)}" + (", fenêtre visible." if headed else ".")


def replay_note(name: str, technique: str = "") -> str:
    """La ligne du journal au départ d'un rejeu : « Batrang, rejeu de la variante V4 Mot de passe vide (champ vide). »"""
    return f"Batrang, rejeu de la variante {name}" + (f" ({technique})" if technique else "") + "."


def replay_start_speech(title: str) -> str:
    return _cut(f"Je rejoue la variante : {title.rstrip('.')}.")


def batrang_replay_done_speech(state: str, stopped: bool, noted: bool) -> str:
    """La fin d'un rejeu. Il informe : la décision reste au testeur, et se prend dans la fenêtre des bugs à confirmer."""
    end = "Rejeu arrêté" if stopped else "Rejeu terminé"
    if state not in ("bug", "rien"):
        return f"{end}, sans réponse nette : vous pouvez le relancer."
    return " ".join(part for part in (f"{end}.", "" if noted else "Je n'ai pas pu le noter dans la chasse d'origine.",
                                      "À vous de décider : confirmer, ou fausse piste.") if part)


def batrang_decision_speech(decision: str) -> str:
    """Fausse piste, ou retour en arrière (une décision vide)."""
    return ("C'est noté : fausse piste. Cette variante sort des bugs à confirmer." if decision
            else "Décision annulée : ce bug est de nouveau à confirmer.")


def batrang_confirm_speech(title: str, filed: bool) -> str:
    """Le bug confirmé est devenu un cas de test. filed : son exécution a pu être rangée avec les résultats du testeur."""
    return (f"Bug confirmé. J'en ai fait le cas de test {_code(title)} : il échouera tant que le défaut est là. "
            + ("Son exécution est rangée avec vos résultats." if filed
               else "Son exécution n'a pas pu être rangée avec vos résultats : le dossier de la variante n'existe plus."))


# --- Propositions : user stories et cas de test -------------------------------------------


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count > 1 else ''}"


def stories_speech(analysis, count: int) -> str:
    """Après l'analyse d'un site : ce qu'Alfred a vu, et ce qu'il propose."""
    pages, regards = len(analysis.pages), getattr(analysis, "regards", 0)
    if regards and regards == pages:  # Oracle, l'agent de vision, a regardé chaque page analysée
        vues = ", Oracle l'a regardée," if pages == 1 else ", Oracle les a regardées,"
    else:
        vues = f", Oracle en a regardé {regards}," if regards else ""
    text = f"J'ai analysé {_plural(pages, 'page')}{vues} et je vous propose {count} user stor{'ies' if count > 1 else 'y'}."
    if analysis.username and not analysis.logged_in:
        text += " La connexion avec le compte de test n'a pas abouti : je n'ai vu que les pages publiques."
    return text + " Cochez celles que vous voulez garder."


def cases_speech(count: int, story: str = "", sans_cas: list[str] = ()) -> str:
    """sans_cas : les critères d'acceptation qu'aucun cas proposé ne vérifie. Alfred les signale avant tout le reste."""
    target = f" pour {q(story)}" if story else ""
    debut = f"Voici un cas de test{target}." if count == 1 else f"Voici {count} cas de test{target}."
    if len(sans_cas) == 1:
        return f"{debut} Un critère d'acceptation n'a pas de cas : {q(sans_cas[0])}."
    if sans_cas:
        return f"{debut} {len(sans_cas)} critères d'acceptation n'ont pas de cas."
    return debut + (" Gardez-le s'il vous convient." if count == 1 else " Gardez ceux qui vous conviennent.")


def saved_speech(stories: int, cases: int) -> str:
    parts = []
    if stories:
        parts.append(f"{stories} user stor{'ies' if stories > 1 else 'y'} en Gherkin")
    if cases:
        parts.append(f"{cases} cas de test")  # « cas » ne prend pas de s
    return f"C'est enregistré : {' et '.join(parts)}, dans le dossier cas de test. Vous pouvez les lancer."
