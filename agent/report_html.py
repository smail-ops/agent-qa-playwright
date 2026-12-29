"""Le rapport d'une mission, pour un testeur, un PO ou un chef de projet : rapport.html, à côté de rapport.md.

Le verdict d'abord, puis des chiffres, la frise des étapes (où le temps est parti), les étapes dites en français
avec leur capture, les vérifications. Les sélecteurs et le cas de test sont dans une annexe repliée.
La page porte le thème d'Alfred (smoke.STYLE_RAPPORT), passe sur fond blanc à l'impression et ne contient
aucun script : le texte d'une page testée y reste du texte.
"""

from __future__ import annotations

import html
from datetime import datetime
from statistics import median
from typing import TYPE_CHECKING

from . import couverture
from .anomalie import GRAVITES, NATURES
from .report import memory_note, oracle_label
from .resultat import etapes, read_results
from .solutions import phrase
from .smoke import META_SECURITE, PASSAGE, STYLE_RAPPORT, carre

if TYPE_CHECKING:
    from .runner import RunResult

FILE = "rapport.html"
# L'état d'une étape : (mot, classe de couleur, signe dans la frise). Jamais la couleur seule.
ETATS = {"verifie": ("Vérifié", "e-ok", "✓"), "echec": ("Échec", "e-ko", "✗"), "erreur": ("Non fait", "e-reserves", "!"),
         "ok": ("Fait", "", ""), "sans_effet": ("Ne compte pas", "", "")}  # en échec, sans toucher un résultat attendu
_COURT = 44  # caractères d'un libellé dans la frise
_PASSAGES = 12  # derniers passages du même cas montrés dans « Ce cas dans le temps »

_STYLE = STYLE_RAPPORT + """
body{overflow-wrap:break-word}
.defile{overflow-x:auto}.defile svg{min-width:640px}.defile table{min-width:720px}
.etapes{list-style:none;padding:0;margin:0}
.etapes li{display:grid;grid-template-columns:2.2rem minmax(0,1fr) auto 120px;gap:.8rem;align-items:start;padding:.6rem 0;
border-bottom:1px solid var(--trait)}
.etapes .numero{color:var(--discret);font-variant-numeric:tabular-nums}
.etapes p{margin:0}.etapes .libelle{font-weight:600}
.etapes img{width:120px;border:1px solid var(--trait);border-radius:4px;display:block}
.etiquette{font-size:.8rem;font-weight:400;color:var(--discret);border:1px solid var(--trait);border-radius:999px;
padding:0 .5rem;margin-left:.4rem;white-space:nowrap}
.fait{color:var(--discret);font-size:.9rem}
pre{white-space:pre-wrap;background:var(--fond-2);border:1px solid var(--trait);border-radius:6px;padding:.8rem;font-size:.85rem}
summary{cursor:pointer}
svg .e-ok{fill:var(--ok)}svg .e-reserves{fill:var(--reserves)}svg .e-ko{fill:var(--ko)}
@media(max-width:700px){.etapes li{grid-template-columns:2rem minmax(0,1fr)}.etapes .etat,.etapes .fait,.etapes a{grid-column:2}}
@media print{.etapes li{break-inside:avoid}.defile{overflow-x:visible}.defile table{min-width:0}}
"""


def duree(secondes: float) -> str:
    """« 0,8 s », « 14 s », « 2 min 05 s »."""
    if secondes >= 60:
        return f"{int(secondes // 60)} min {int(secondes % 60):02d} s"
    return f"{secondes:.0f} s" if secondes >= 10 else f"{secondes:.1f} s".replace(".", ",")


def _graduations(total: float) -> list[float]:
    """Des repères ronds sur l'axe du temps : 8 au plus."""
    pas = next((p for p in (0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600) if total / p <= 8), 1200)
    return [n * pas for n in range(int(total / pas) + 1)]


def _repere(secondes: float) -> str:
    """Un repère de l'axe : « 0 », « 0,5 s », « 5 s », « 1 min 30 s ». Sans la décimale inutile de « 5,0 s »."""
    if not secondes:
        return "0"
    return duree(secondes) if secondes >= 60 else f"{secondes:g} s".replace(".", ",")


def frise(lignes: list[dict], total: float) -> str:
    """Une ligne par étape, sur l'axe du temps : la réflexion de l'IA et le temps passé dans le navigateur.

    En SVG, sans script : lisible imprimée. Chaque ligne a son détail au survol, et le tableau de l'annexe
    donne les mêmes temps en chiffres.
    """
    e = html.escape
    largeur, gauche, droite, rang, haut = 960, 330, 80, 24, 6
    total = max(total, max((ligne["debut_s"] + ligne["observation_s"] + ligne["ia_s"] + ligne["action_s"] for ligne in lignes),
                           default=0), 0.1)
    bas = haut + rang * len(lignes)
    x = lambda secondes: gauche + (largeur - gauche - droite) * secondes / total  # noqa: E731
    o = [f'<svg viewBox="0 0 {largeur} {bas + 26}" role="img" style="width:100%;height:auto;font-size:13px" '
         f'aria-label="Temps de chaque étape : réflexion de l\'IA et navigateur">']
    for repere in _graduations(total):
        o.append(f'<line class="grille" x1="{x(repere):.1f}" x2="{x(repere):.1f}" y1="{haut}" y2="{bas}"/>'
                 f'<text class="discret" x="{x(repere):.1f}" y="{bas + 17}" text-anchor="middle">{_repere(repere)}</text>')
    for indice, ligne in enumerate(lignes):
        y = haut + rang * indice
        mot, classe, signe = ETATS[ligne["resultat"]]
        nom = ligne["libelle"] if len(ligne["libelle"]) <= _COURT else ligne["libelle"][:_COURT - 1].rstrip() + "…"
        numero = f'{ligne["numero"]}. ' if ligne["numero"] else ""
        temps = [("lecture de la page", ligne["observation_s"]), ("réflexion de l'IA", ligne["ia_s"]), ("action", ligne["action_s"])]
        detail = ", ".join(f"{quoi} {duree(combien)}" for quoi, combien in temps if combien >= 0.05) or "moins de 0,1 s"
        o.append(f'<g class="ligne"><rect class="survol" x="0" y="{y}" width="{largeur}" height="{rang}"/>'
                 f'<title>{e(numero + ligne["libelle"])} : {e(detail)}{". " + mot if signe else ""}</title>')
        if signe:
            o.append(f'<text class="{classe}" x="{gauche - 12}" y="{y + 16}" text-anchor="end" font-weight="700">{signe}</text>')
        o.append(f'<text x="{gauche - (30 if signe else 12)}" y="{y + 16}" text-anchor="end">{e(numero + nom)}</text>')
        depart = ligne["debut_s"]
        for serie, combien in ((2, ligne["observation_s"]), (1, ligne["ia_s"]), (2, ligne["action_s"])):
            if combien > 0:
                o.append(f'<rect class="aire-{serie} anneau" x="{x(depart):.1f}" y="{y + 5}" '
                         f'width="{max(x(depart + combien) - x(depart), 2):.1f}" height="14" rx="3" stroke-width="1.5"/>')
            depart += combien
        fin = ligne["debut_s"] + ligne["observation_s"] + ligne["ia_s"] + ligne["action_s"]
        o.append(f'<text class="discret" x="{x(fin) + 8:.1f}" y="{y + 16}">'
                 f'{duree(ligne["observation_s"] + ligne["ia_s"] + ligne["action_s"])}</text></g>')
    return "".join(o) + "</svg>"


def historique(run: RunResult) -> str:
    """Ce cas passe-t-il d'habitude, et en combien de temps ? Les passages précédents sont lus dans le dossier des rapports."""
    avant = [r for r in read_results(run.out_dir.parent, limit=500)
             if r.get("titre") == run.case.title and r.get("dossier") != run.out_dir.name]
    if not avant:
        return ""
    avant.sort(key=lambda r: str(r.get("debut") or ""))  # str : une date abîmée (un nombre) ne casse pas le tri
    durees = [r["duree_s"] for r in avant if isinstance(r.get("duree_s"), (int, float))]
    reussis = sum(1 for r in avant if r["statut"] == "PASS") + (run.status == "PASS")
    carres = []
    for r in avant[-(_PASSAGES - 1):]:
        try:
            quand = datetime.fromisoformat(r["debut"]).strftime("%d/%m à %H:%M")
        except (TypeError, ValueError):
            quand = "date inconnue"
        carres.append(carre(r["statut"], quand, f", {duree(r['duree_s'])}" if isinstance(r.get("duree_s"), (int, float)) else ""))
    carres.append(carre(run.status, f"{run.started_at:%d/%m à %H:%M}", ", ce passage"))
    total = len(avant) + 1
    habitude = f" Durée habituelle : {duree(median(durees))}." if durees else ""
    return (f"<p>Ce cas dans le temps : {total} passages, {reussis} réussi{'s' if reussis > 1 else ''}.{habitude}</p>"
            f'<p class="passages" role="img" aria-label="Verdict des {len(carres)} derniers passages, du plus ancien au plus '
            f'récent">{"".join(carres)}</p>')


def _lignes_de_la_frise(run: RunResult, liste: list[dict]) -> list[dict]:
    lignes = list(liste)
    if run.conclusion:  # la dernière réponse du modèle : sa conclusion
        lignes.append({"numero": 0, "libelle": "Conclusion de l'IA", "resultat": "ok", "action_s": 0.0,
                       **{nom: round(valeur, 2) for nom, valeur in run.conclusion.items()}})
    return lignes


_ATTENDU = {couverture.VERIFIE: ("e-ok", "✓"), couverture.EN_ECHEC: ("e-ko", "✗"), couverture.NON_VERIFIE: ("e-reserves", "!")}


def _attendus(run: RunResult) -> list[str]:
    """Sous le verdict : chaque résultat attendu du cas, s'il est prouvé, et par quoi (couverture.py)."""
    e = html.escape
    lignes = couverture.du_run(run)
    if not lignes:
        return []
    rangees = []
    for ligne in lignes:
        couleur, signe = _ATTENDU[ligne.etat]
        rangees.append(f"<tr><td>{ligne.attendu.numero}</td><td>{e(ligne.attendu.texte)}</td>"
                       f'<td><span class="etat {couleur}">{signe} {couverture.MOTS[ligne.etat]}</span></td>'
                       f"<td>{e(couverture.libelle(ligne))}</td></tr>")
    reserve = couverture.reserve(lignes)
    return ["<h3>Résultats attendus</h3>",
            "<table><tr><th>N°</th><th>Résultat attendu</th><th>État</th><th>Preuve</th></tr>" + "".join(rangees) + "</table>",
            *([f'<p class="meta">{e(reserve)}</p>'] if reserve else [])]


def build_report_html(run: RunResult) -> str:
    e = html.escape
    cache = run.coffre.hide if run.coffre is not None else str
    liste = etapes(run)
    lignes = _lignes_de_la_frise(run, liste)
    mot, classe, _ = PASSAGE.get(run.status, (run.status, "neutre", "?"))
    ignorees = couverture.sans_effet(run)
    verifications = [step for step in run.checks if step.number not in ignorees]  # celles qui comptent dans le verdict
    reussies = sum(1 for step in verifications if step.result.check)
    ia = sum(ligne["ia_s"] for ligne in lignes)
    navigateur = sum(ligne["observation_s"] + ligne["action_s"] for ligne in lignes)
    appels = "aucun (démo sans IA)" if run.provider == "scripted" else str(run.model_calls)
    cartes = [("Durée", duree(run.duration_s)), ("Étapes", str(len(run.steps))),
              ("Vérifications réussies", f"{reussies} sur {len(verifications)}" if verifications else "aucune"),
              ("Appels à l'IA", appels), ("Réflexion de l'IA", duree(ia)), ("Navigateur", duree(navigateur))]
    html_cartes = "".join(f'<div class="carte"><b>{e(valeur)}</b>{e(libelle)}</div>' for libelle, valeur in cartes)

    corps = [f"<h1>Rapport de mission : {e(run.case.title)}</h1>",
             f'<p class="meta">{e(run.started_at.strftime("%d/%m/%Y à %H:%M"))} · {e(run.case.url)} · '
             f"{e(run.provider)} ({e(run.model)})</p>",
             "<h2>1. Verdict</h2>",
             f'<p><span class="verdict {classe}">{e(mot)}</span> {e(cache(run.summary or "Aucune conclusion."))}</p>']
    if memory_note(run):
        corps.append(f'<p class="meta">{e(memory_note(run))}</p>')
    corps += _attendus(run)
    proposees = getattr(run, "proposees", None) or []
    if proposees:  # ce qui a coincé, et ce qui est proposé (solutions.py)
        corps.append('<h3>Solutions proposées</h3><ul class="solutions">' + "".join(
            "<li>" + ("<i>Avis de l'IA.</i> " if solution.source == "ia" else "")
            + (f"{e(phrase(solution.constat))} " if solution.constat else "") + f"<b>{e(phrase(solution.proposition))}</b>"
            + (f" À copier : <code>{e(solution.a_copier)}</code>" if solution.a_copier else "") + "</li>"
            for solution in proposees) + "</ul>")
    if run.anomaly_path is not None:
        corps.append("<h3>Analyse de l'échec</h3><ul>")
        if run.diagnosis:
            nature, gravite = NATURES[run.diagnosis["nature"]], GRAVITES[run.diagnosis["gravite"]].lower()
            corps.append(f"<li>Nature probable, selon l'IA : <b>{e(nature)}</b>, gravité {e(gravite)}.</li>"
                         f"<li>{e(cache(run.diagnosis['explication']))}</li>")
        fiche = run.anomaly_html_path or run.anomaly_path  # la fiche en page, comme ce rapport
        corps.append(f'<li><a href="{e(fiche.name)}">Fiche d\'anomalie</a> : étapes pour reproduire, résultat '
                     "obtenu et attendu, capture.</li></ul>")

    corps += ["<h2>2. En chiffres</h2>", f'<div class="indicateurs">{html_cartes}</div>', historique(run),
              "<h2>3. Où le temps est parti</h2>",
              '<p class="legende"><span><i class="l-1"></i>Réflexion de l\'IA</span>'
              '<span><i class="l-2"></i>Navigateur : lecture de la page, puis action</span></p>',
              f'<div class="defile">{frise(lignes, run.duration_s)}</div>']
    if lignes:
        longue = max(lignes, key=lambda ligne: ligne["observation_s"] + ligne["ia_s"] + ligne["action_s"])
        nom = f"l'étape {longue['numero']}" if longue["numero"] else "la conclusion de l'IA"
        total = longue["observation_s"] + longue["ia_s"] + longue["action_s"]
        corps.append(f"<p>Le plus long : {nom} ({duree(total)}, dont {duree(longue['ia_s'])} de réflexion de l'IA). "
                     "Un blanc entre deux étapes est la pause réglée entre deux actions.</p>")

    corps.append('<h2>4. Étapes</h2><p class="meta">Sur la capture d\'une vérification, le surlignage jaune marque ce qui a été '
                 "vérifié. Il est ajouté par Alfred sur l'image : le site ne l'affiche pas.</p>"
                 '<ol class="etapes">')
    for etape in liste:
        etat, couleur, _ = ETATS[etape["resultat"]]
        etiquette = {"memoire": "Mémoire, sans IA", "programme": "Sans IA"}.get(etape["source"])
        bloc = [f'<li><span class="numero">{etape["numero"]}</span><div><p class="libelle">{e(etape["libelle"])}'
                + (f'<span class="etiquette">{etiquette}</span>' if etiquette else "") + "</p>"]
        if etape["raison"]:
            bloc.append(f'<p class="meta">{e(etape["raison"])}</p>')
        if etape["resultat"] in ("echec", "erreur", "sans_effet") and etape["detail"]:
            bloc.append(f"<p>{e(etape['detail'])}</p>")
        elif etape["action"] == "check_visual" and etape["detail"]:  # un avis conforme se lit aussi : ce n'est pas une mesure
            bloc.append(f'<p class="meta">{e(etape["detail"])}</p>')
        if etape.get("vu"):  # ce que l'IA a reçu à cette étape, données personnelles cachées : le lecteur peut le voir
            qui = "Oracle" if etape["action"] == "check_visual" else "l'IA"
            bloc.append(f'<p class="meta"><a href="{e(etape["vu"])}">Capture vue par {qui}</a></p>')
        bloc.append("</div>" + (f'<span class="etat {couleur}">{etat}</span>' if couleur else f'<span class="fait">{etat}</span>'))
        if etape["capture"]:
            capture = e(etape["capture"])
            bloc.append(f'<a href="{capture}"><img src="{capture}" alt="Capture de l\'étape {etape["numero"]}"></a>')
        corps.append("".join(bloc) + "</li>")
    corps.append("</ol>")

    corps.append("<h2>5. Vérifications</h2>")
    if verifications:
        corps.append("<ul>" + "".join(
            f'<li><span class="etat {"e-ok" if step.result.check else "e-ko"}">{"✓" if step.result.check else "✗"}</span> '
            f"{e(cache(step.result.detail))}</li>" for step in verifications) + "</ul>")
    else:
        corps.append("<p>Aucune vérification réalisée.</p>")

    produits = [(run.script_path, "test pytest et Playwright"), (run.robot_path, "test Robot Framework et Selenium"),
                (run.feature_path, "scénario Gherkin en français"), (run.bdd_path, "scénario Gherkin, exécutable avec Robot Framework"),
                (getattr(run, "postman_path", None), "collection Postman des appels d'API de la page"),
                (run.report_path, "ce rapport en Markdown, lisible sur GitHub")]
    corps.append("<h2>6. Fichiers produits</h2><ul>" + "".join(
        f'<li><a href="{e(chemin.name)}">{e(chemin.name)}</a> : {quoi}</li>' for chemin, quoi in produits if chemin is not None)
        + "</ul><p class=\"meta\">Les tests générés rejouent les actions réussies de l'agent, sans IA.</p>")

    technique = "".join(
        f"<tr><td>{etape['numero']}</td><td>{e(etape['action'] or 'réponse illisible')}</td><td><code>{e(etape['technique'])}</code></td>"
        f"<td>{e(etape['detail'])}</td><td>{duree(etape['observation_s'])}</td><td>{duree(etape['ia_s'])}</td>"
        f"<td>{duree(etape['action_s'])}</td></tr>" for etape in liste)
    faits = [("Modèle", f"{run.provider} ({run.model})"), ("Oracle", oracle_label(run))]
    if run.browser:
        faits.append(("Navigateur", run.browser))
    if run.unique:
        faits.append(("Valeur unique", f"{run.unique} : remplace {{unique}} du cas de test pendant cette exécution"))
    if getattr(run, "ads_blocked", 0):
        faits.append(("Publicités", f"{run.ads_blocked} requête(s) de régies publicitaires bloquée(s)"))
    if run.case.session:
        faits.append(("Session", f"« {run.case.session} » reprise : le test commence déjà connecté"))
    faits += [("Solution appliquée", solution) for solution in getattr(run, "solutions", None) or []]
    corps += ["<h2>Annexe technique</h2>",
              "<table>" + "".join(f"<tr><th>{e(nom)}</th><td>{e(valeur)}</td></tr>" for nom, valeur in faits) + "</table>",
              '<details><summary>Détail technique des étapes : sélecteurs et temps</summary><div class="defile"><table><tr><th>N°</th>'
              "<th>Action</th><th>Cible</th><th>Résultat</th><th>Lecture de la page</th><th>Réflexion de l'IA</th><th>Action</th></tr>"
              f"{technique}</table></div></details>",
              f"<details><summary>Cas de test exécuté</summary><pre>{e(cache(run.case.text))}</pre></details>",
              '<p class="meta">Rapport généré par Alfred. Le verdict vient des vérifications faites par le programme, '
              "pas de l'avis de l'IA.</p>"]
    return ("<!DOCTYPE html>\n<html lang=\"fr\"><head><meta charset=\"utf-8\">" + META_SECURITE
            + "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            + "<base target=\"_blank\">"  # une capture ou un fichier s'ouvre dans un onglet : le rapport reste affiché
            + f"<title>Rapport : {e(run.case.title)}</title><style>{_STYLE}</style></head><body>\n"
            + "\n".join(corps) + "\n</body></html>\n")


def write_report_html(run: RunResult) -> None:
    path = run.out_dir / FILE
    path.write_text(build_report_html(run), encoding="utf-8")
    run.html_path = path
