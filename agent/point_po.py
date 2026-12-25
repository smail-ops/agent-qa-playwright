"""Le point de recette pour le PO : la décision, les chiffres, la tendance et les preuves, sur une page.

Le point de recette complet (synthese.py) dit tout, cas par cas : c'est la page du testeur et du chef de projet. Un
PO, lui, doit décider vite. Cette page reprend les mêmes règles fixes, sans IA et sans rien calculer de plus, et les
montre : la décision proposée, la part des cas réussis, la tendance des derniers jours de tests, puis chaque
question avec les derniers passages du cas et la capture de l'étape qui échoue. Rien de technique (durées, appels à
l'IA) : cela reste dans la page complète.

La page n'exécute rien et ne charge rien d'ailleurs. Une capture ne vient que du dossier du rapport qu'elle prouve.
Le PDF (pdf) est cette page telle qu'elle s'imprime : fond blanc, et chaque point de la courbe porte sa valeur.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import NamedTuple

from . import synthese
from .bilan import RESULT_FILE, Execution
from .smoke import META_SECURITE, STYLE_RAPPORT, carre
from .synthese import Ligne, Synthese

SORTIE = "point_po.html"  # à côté de la page complète, dans le dossier des rapports
PDF = "point_po.pdf"
PREUVES = 6  # captures montrées au plus : la page et son PDF restent légers
MAX_ETAPE = 140  # caractères gardés du libellé d'une étape, sous sa capture

# Une capture telle que l'agent l'écrit dans le dossier d'un rapport : captures/etape-03.png, et rien d'autre
_CAPTURE = re.compile(r"captures/[\w.-]+\.(?:png|jpe?g)")
_CLASSES = {synthese.VALIDEE: "OK", synthese.EN_ECHEC: "KO", synthese.A_CONFIRMER: "reserves"}


class Preuve(NamedTuple):
    """La capture de l'étape qui fait échouer un passage."""

    numero: int
    capture: str  # depuis le dossier des rapports : « 20261225-091000_ct_02/captures/etape-03.png »
    etape: str  # ce que faisait l'étape, en mots de testeur


def preuve(rapports: str | Path, execution: Execution) -> Preuve | None:
    """La capture de l'étape qui fait échouer ce passage, comme dans la fiche d'anomalie : la première vérification
    en échec, sinon la dernière erreur, sinon la dernière étape.

    None si elle manque ou si resultat.json est abîmé : pas de preuve, plutôt qu'une fausse ou qu'un fichier d'ailleurs.
    """
    try:
        donnees = json.loads((Path(rapports) / execution.dossier / RESULT_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    etapes = donnees.get("etapes") if isinstance(donnees, dict) else None
    etapes = [etape for etape in etapes if isinstance(etape, dict)] if isinstance(etapes, list) else []
    if not etapes:
        return None
    fautive = next((etape for etape in etapes if etape.get("resultat") == "echec"), None)
    if fautive is None:
        erreurs = [etape for etape in etapes if etape.get("resultat") == "erreur"]
        fautive = erreurs[-1] if erreurs else etapes[-1]
    capture = fautive.get("capture")
    if not isinstance(capture, str) or not _CAPTURE.fullmatch(capture):
        return None
    if not (Path(rapports) / execution.dossier / capture).is_file():
        return None
    numero = fautive.get("numero")
    if not isinstance(numero, int) or isinstance(numero, bool):
        numero = etapes.index(fautive) + 1
    return Preuve(numero, f"{execution.dossier}/{capture}", synthese._court(str(fautive.get("libelle") or ""), MAX_ETAPE))


def part(reussis: int, total: int) -> int:
    """La part des cas réussis, en pour cent entiers. Jamais 100 % tant qu'un cas n'est pas réussi, ni 0 % si un cas l'est."""
    if total <= 0:
        return 0
    arrondi = int(100 * reussis / total + 0.5)
    return min(max(arrondi, 1 if reussis else 0), 100 if reussis == total else 99)


def _reussis(nombre: int, total: int) -> str:
    """« 0 cas réussi sur 2 », « 1 cas réussi sur 3 », « 2 cas réussis sur 3 »."""
    return f"{nombre} cas réussi{'s' if nombre > 1 else ''} sur {total}"


# --- La tendance ---------------------------------------------------------------------------------------


def chiffres_de_la_tendance(jours: list[tuple]) -> list[tuple]:
    """Les chiffres de la courbe, en tableau : (jour, cas joués, cas réussis, part des cas réussis)."""
    return [(f"{jour:%d/%m}", reussis + echecs + bloques, reussis, f"{part(reussis, reussis + echecs + bloques)} %")
            for jour, reussis, echecs, bloques in jours]


def tendance(jours: list[tuple]) -> str:
    """La part des cas réussis par jour de tests, en courbe : (jour, réussis, échecs, bloqués), du plus ancien au plus récent.

    En SVG, sans script. À l'écran, deux points portent leur valeur : le dernier, et celui qui s'en écarte le plus
    (le sommet d'où l'on vient, ou le creux d'où l'on remonte) ; les autres sont au survol et dans le tableau replié
    dessous. À l'impression, où rien ne se survole, chaque point porte la sienne.
    """
    largeur, gauche, droite, haut, plein = 960, 56, 16, 30, 150
    bas = haut + plein
    place = (largeur - gauche - droite) / len(jours)
    parts = [part(reussis, reussis + echecs + bloques) for _, reussis, echecs, bloques in jours]
    centres = [gauche + place * (rang + 0.5) for rang in range(len(jours))]
    hauteurs = [bas - plein * valeur / 100 for valeur in parts]
    dernier = len(jours) - 1
    autre = max(range(len(jours)), key=lambda rang: (abs(parts[rang] - parts[dernier]), -rang))  # à égalité : le plus ancien
    resume = ", ".join(f"{valeur} % le {jour:%d/%m}" for (jour, *_), valeur in zip(jours, parts))
    o = [f'<svg viewBox="0 0 {largeur} {bas + 26}" role="img" style="width:100%;height:auto;font-size:13px" '
         f'aria-label="Part des cas réussis par jour de tests : {resume}">']
    for repere in (0, 50, 100):
        y = bas - plein * repere / 100
        o.append(f'<line class="grille" x1="{gauche}" x2="{largeur - droite}" y1="{y:.1f}" y2="{y:.1f}"/>'
                 f'<text class="discret" x="{gauche - 8}" y="{y + 4:.1f}" text-anchor="end">{repere} %</text>')
    trace = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(centres, hauteurs))
    o.append(f'<polyline class="trait-1" fill="none" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" points="{trace}"/>')
    for rang, ((jour, reussis, echecs, bloques), valeur, x, y) in enumerate(zip(jours, parts, centres, hauteurs)):
        total = reussis + echecs + bloques
        classe = "valeur toujours" if rang in (dernier, autre) else "valeur"
        o.append(f'<g class="ligne"><title>{jour:%d/%m} : {_reussis(reussis, total)} ({valeur} %)</title>'
                 f'<rect class="zone" x="{gauche + place * rang:.1f}" y="0" width="{place:.1f}" height="{bas + 26}"/>'
                 f'<circle class="point-1 anneau" cx="{x:.1f}" cy="{y:.1f}" r="5" stroke-width="2"/>'
                 f'<text class="{classe}" x="{x:.1f}" y="{y - 12:.1f}" text-anchor="middle">{valeur} %</text>'
                 f'<text class="discret" x="{x:.1f}" y="{bas + 18}" text-anchor="middle">{jour:%d/%m}</text></g>')
    return "".join(o) + "</svg>"


# --- La page -------------------------------------------------------------------------------------------

_STYLE = STYLE_RAPPORT + """
.discret{color:var(--discret);font-size:.9rem}
.decision{border:1px solid var(--trait);border-left:6px solid var(--discret);border-radius:8px;background:var(--fond-2);
padding:1rem 1.2rem}
.d-OK{border-left-color:var(--ok)}.d-KO{border-left-color:var(--ko)}.d-reserves{border-left-color:var(--reserves)}
.decision .phrase{font-size:1.25rem;font-weight:600;margin:.7rem 0 .2rem}
.decision ul{margin:.3rem 0}.decision .discret{margin:.6rem 0 0}
.chiffres{display:flex;gap:.8rem;flex-wrap:wrap;align-items:stretch}
.hero{flex:0 0 auto;min-width:11rem;border:1px solid var(--trait);border-radius:8px;background:var(--fond-2);padding:.7rem 1.1rem}
.hero b{display:block;font-size:3.4rem;line-height:1.15;white-space:nowrap}.hero span{color:var(--discret)}
.chiffres .indicateurs{flex:1 1 18rem}
.carte{border-left-width:5px}
.c-OK{border-left-color:var(--ok)}.c-KO{border-left-color:var(--ko)}.c-reserves{border-left-color:var(--reserves)}.c-neutre{border-left-color:var(--discret)}
.barre{display:flex;gap:2px;height:14px;margin:.9rem 0 0}.barre span{border-radius:4px;min-width:6px}
.barre .OK{background:var(--plein-ok)}.barre .KO{background:var(--plein-ko)}.barre .reserves{background:var(--plein-reserves)}
.defile{overflow-x:auto}.defile svg{min-width:640px}
.defile.recent{direction:rtl}.defile.recent>svg{direction:ltr}
svg .zone{fill:transparent}
svg text.valeur{display:none}svg text.valeur.toujours{display:inline}
summary{cursor:pointer;color:var(--discret);font-size:.9rem}
ol.questions{padding-left:1.4rem}ol.questions>li{margin:0 0 1.3rem;padding-left:.2rem}
ol.questions>li>p:first-child{margin:0 0 .3rem;font-weight:600}ol.questions p.discret{margin:.3rem 0 0}
.suivi{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;margin:.35rem 0}.suivi .passages{margin:0}
figure{margin:.6rem 0 0}figcaption{color:var(--discret);font-size:.9rem;margin-top:.3rem}
img.capture{display:block;max-width:100%;max-height:340px;border:1px solid var(--trait);border-radius:6px}
.jauge{display:inline-block;width:9rem;max-width:45%;height:8px;border-radius:4px;overflow:hidden;vertical-align:middle;margin-right:.6rem}
.jauge i{display:block;height:100%;border-radius:4px}
.j-OK{background:color-mix(in srgb,var(--plein-ok) 25%,transparent)}.j-OK i{background:var(--plein-ok)}
.j-KO{background:color-mix(in srgb,var(--plein-ko) 25%,transparent)}.j-KO i{background:var(--plein-ko)}
.j-reserves{background:color-mix(in srgb,var(--plein-reserves) 25%,transparent)}.j-reserves i{background:var(--plein-reserves)}
@media print{body{margin:0;padding:0}svg text.valeur{display:inline}.lien,details{display:none}
.defile{overflow:visible}.defile svg{font-size:16px!important}img.capture{max-height:260px}h2{break-after:avoid}
.chiffres .indicateurs{grid-template-columns:repeat(4,1fr)}
li,figure,tr,.carte,.hero,.decision,.suivi{break-inside:avoid}}
@page{size:A4;margin:14mm}
"""


def _texte(valeur) -> str:
    return html.escape(str(valeur), quote=False)


def _attribut(valeur) -> str:
    """Pour un attribut écrit entre guillemets doubles : l'apostrophe y reste lisible."""
    return _texte(valeur).replace('"', "&quot;")


def _decision(bilan: Synthese) -> str:
    libelle, _, classe = synthese.FEUX[bilan.niveau]
    reserves = "<ul>" + "".join(f"<li>{_texte(reserve)}</li>" for reserve in bilan.reserves) + "</ul>" if bilan.reserves else ""
    return (f'<div class="decision d-{classe}"><span class="verdict {classe}">{_texte(libelle)}</span>'
            f'<p class="phrase">{_texte(bilan.phrase)}</p>{reserves}'
            '<p class="discret">C\'est une proposition : la décision reste humaine.</p></div>')


def _chiffres(bilan: Synthese) -> str:
    """Le grand chiffre (la part des cas réussis), les quatre cartes, et la barre qui montre le partage."""
    comptes = synthese.chiffres(bilan)
    reussis, total = comptes[0][1], len(bilan.lignes)
    cartes = "".join(f'<div class="carte c-{classe}"><b>{nombre}</b>{_texte(libelle)}</div>' for libelle, nombre, classe, _ in comptes)
    segments = "".join(f'<span class="{classe}" style="flex:{nombre}" title="{_attribut(libelle)} : {nombre}"></span>'
                       for libelle, nombre, classe, _ in comptes if nombre)
    resume = ", ".join(lettres for *_, lettres in comptes)
    return (f'<div class="chiffres"><div class="hero"><b>{part(reussis, total)} %</b><span>{_reussis(reussis, total)}</span></div>'
            f'<div class="indicateurs">{cartes}</div></div>'
            f'<div class="barre" role="img" aria-label="{_attribut(resume)}">{segments}</div>')


def _tendance(bilan: Synthese) -> str:
    jours = [tuple(jour) for jour in bilan.jours]
    rangees = "".join("<tr>" + "".join(f"<td>{_texte(cellule)}</td>" for cellule in rangee) + "</tr>"
                      for rangee in chiffres_de_la_tendance(jours))
    return ("<p>Part des cas réussis, par jour de tests. Chaque cas compte une fois par jour, avec son dernier verdict du jour.</p>"
            f'<div class="defile recent">{tendance(jours)}</div>'
            '<details><summary>Voir les chiffres</summary><div class="defile"><table>'
            "<tr><th>Jour</th><th>Cas joués</th><th>Cas réussis</th><th>Part des cas réussis</th></tr>"
            f"{rangees}</table></div></details>")


def _suivi(libelle: str, ligne: Ligne) -> str:
    """Les derniers passages d'un cas, un carré chacun, du plus ancien au plus récent."""
    carres = "".join(carre(passe.statut, f"{passe.debut:%d/%m à %H:%M}" if passe.debut else "date inconnue")
                     for passe in synthese.derniers_verdicts(ligne))
    suite = f'<span class="passages">{carres}</span>' if carres else '<span class="discret">aucun verdict pour l\'instant</span>'
    return f'<p class="suivi"><span class="discret">{_texte(libelle)}</span>{suite}</p>'


def _lien(ligne: Ligne, liens: str) -> str:
    """Le lien vers la fiche d'anomalie du passage, sinon vers son rapport."""
    detail = synthese._detail(ligne, liens)
    return f'<a href="{_attribut(detail.adresse)}">{_texte(detail.texte)}</a>' if isinstance(detail, synthese.Lien) else ""


def _capture(ligne: Ligne, trouvee: Preuve, liens: str) -> str:
    execution = ligne.execution
    image = _attribut(f"{liens}{trouvee.capture}")
    quoi = "du blocage" if execution.statut == "BLOQUE" else "de l'échec"
    alt = f"Capture {quoi} de {ligne.titre}, à l'étape {trouvee.numero}"
    legende = [f"Étape {trouvee.numero}" + (f" : {trouvee.etape}" if trouvee.etape else "")]
    if execution.debut is not None:
        legende.append(f"le {execution.debut:%d/%m à %H:%M}")
    legende = " · ".join(_texte(morceau) for morceau in legende)
    lien = _lien(ligne, liens)
    # Les liens sont à part, dans un élément que l'impression cache : rien de cliquable ne part dans le PDF
    return (f'<figure><img class="capture" src="{image}" alt="{_attribut(alt)}">'
            f'<figcaption>{legende}<span class="lien"> · <a href="{image}">agrandir</a>{" · " + lien if lien else ""}</span>'
            "</figcaption></figure>")


def _questions(bilan: Synthese, liens: str, rapports: Path | None) -> str:
    """Chaque question, puis ce qui aide à y répondre : les derniers passages du cas, et la capture de son échec."""
    items, montrees = [], 0
    for question in synthese.questions_detaillees(bilan.lignes):
        morceaux = [f"<p>{_texte(question.texte)}</p>"]
        if len(question.lignes) == 1:
            ligne = question.lignes[0]
            morceaux.append(_suivi("Ses derniers passages", ligne))
            # La capture prouve un échec ou un blocage : un cas réussi n'en a pas à montrer
            if rapports is not None and ligne.execution is not None and ligne.etat != synthese.REUSSI:
                trouvee = preuve(rapports, ligne.execution)
                if trouvee is not None and montrees < PREUVES:
                    morceaux.append(_capture(ligne, trouvee, liens))
                    montrees += 1
                elif trouvee is not None:
                    lien = _lien(ligne, liens)
                    article = "la" if lien.endswith("fiche d'anomalie</a>") else "le"
                    morceaux.append(f'<p class="discret lien">Capture dans {article} {lien}.</p>')
        else:
            morceaux += [_suivi(ligne.titre, ligne) for ligne in question.lignes[:synthese.NOMS]]
            reste = len(question.lignes) - synthese.NOMS
            if reste > 0:
                morceaux.append(f'<p class="discret">Et {reste} autre{"s" if reste > 1 else ""} cas, dans la page complète.</p>')
        items.append("<li>" + "".join(morceaux) + "</li>")
    return '<ol class="questions">' + "".join(items) + "</ol>"


def _changements(lignes: list[Ligne]) -> str:
    if not any(ligne.precedent is not None for ligne in lignes):
        return "<p>Aucun passage plus ancien de ces cas : rien à comparer.</p>"
    changes = synthese._changements(lignes) or ["Rien n'a changé : les mêmes cas réussissent."]
    return "<ul>" + "".join(f"<li>{_texte(ligne)}</li>" for ligne in changes) + "</ul>"


def _groupes(nom: str, groupes: list) -> str:
    """L'état de chaque exigence (ou de chaque site) : une jauge des cas réussis, le compte, et l'état en un mot."""
    site = nom == "Par site"
    rangees = []
    for groupe in groupes:
        etat = synthese.ETATS_GROUPE[groupe.etat]
        etat = etat.replace("Validée", "Validé") if site else etat  # une exigence est validée, un site est validé
        largeur = round(100 * groupe.reussis / groupe.cas) if groupe.cas else 0
        rangees.append(
            f'<tr><td>{_texte(groupe.nom)}</td><td><span class="jauge j-{_CLASSES[groupe.etat]}" role="img" '
            f'aria-label="{_reussis(groupe.reussis, groupe.cas)}"><i style="width:{largeur}%"></i></span>'
            f'<span class="d-un-bloc">{groupe.reussis} sur {groupe.cas}</span></td><td>{etat}</td></tr>')
    return (f'<div class="defile"><table><tr><th>{"Site" if site else "Exigence"}</th><th>Cas réussis</th><th>État</th></tr>'
            + "".join(rangees) + "</table></div>")


def page(bilan: Synthese, *, titre: str = "", liens: str = "", rapports: str | Path | None = None,
         complete: str = synthese.SORTIE) -> str:
    """La page du point pour le PO, en HTML, autonome.

    liens : chemin du dossier des rapports vu depuis la page (vide si elle y est rangée) ; rapports : ce dossier sur
    le disque, pour y trouver les captures (sans lui, la page n'en montre pas) ; complete : la page complète du point.
    """
    lignes = bilan.lignes
    nom = "Point de recette" + (f" : {titre}" if titre else "")
    joues = any(ligne.execution is not None for ligne in lignes)
    corps = [f"<h1>{_texte(nom)}</h1>",
             f'<p class="meta">{_texte(synthese.periode(bilan))} · {synthese._compte(len(lignes), ("cas", "cas"))} · '
             "calculé sans IA, par des règles fixes</p>",
             "<h2>Décision proposée</h2>", _decision(bilan),
             "<h2>En chiffres</h2>", _chiffres(bilan)]
    if len(bilan.jours) >= 2:  # une tendance demande au moins deux jours de tests
        corps += ["<h2>La tendance</h2>", _tendance(bilan)]
    if joues:
        corps += ["<h2>Questions pour le PO</h2>", _questions(bilan, liens, Path(rapports) if rapports is not None else None),
                  "<h2>Depuis le passage précédent</h2>", _changements(lignes)]
    for section, groupes in (("Par exigence", synthese.par_exigence(lignes)), ("Par site", synthese.par_site(lignes))):
        if groupes:
            corps += [f"<h2>{section}</h2>", _groupes(section, groupes)]
            break  # les exigences d'abord ; les sites seulement si aucun cas ne nomme son exigence
    corps += ["<h2>Comment lire ce point</h2>",
              "<ul><li>Le feu est une proposition, calculée sans IA par des règles fixes, à partir du dernier résultat de "
              "chaque cas : la décision reste humaine.</li>"
              "<li>Un échec est constaté par le programme, sur une vérification réelle. Sa gravité et sa cause sont des "
              "avis de l'IA : un testeur les confirme avant la décision.</li>"
              f'<li class="lien">Tous les cas un par un, et le détail technique : <a href="{_attribut(complete)}">la page complète</a>.'
              "</li></ul>"]
    return (f'<!DOCTYPE html>\n<html lang="fr"><head><meta charset="utf-8">{META_SECURITE}'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{_texte(nom.replace('Point de recette', 'Point de recette pour le PO', 1))}</title>"
            f"<style>{_STYLE}</style></head><body>\n" + "\n".join(corps) + "\n</body></html>\n")


def ecrire(bilan: Synthese, sortie: Path, *, rapports: Path, titre: str = "", complete: str = synthese.SORTIE) -> Path:
    """Écrit la page. Ses liens et ses captures mènent aux rapports depuis l'endroit où elle est rangée."""
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(page(bilan, titre=titre, liens=synthese.chemin_des_rapports(rapports, sortie), rapports=rapports,
                           complete=complete), encoding="utf-8")
    return sortie


def pdf(source: Path, sortie: Path) -> Path:
    """Le point en PDF, à joindre à un mail : la page telle qu'elle s'imprime, captures comprises.

    Un navigateur sans fenêtre l'imprime ; la page n'exécute rien (JavaScript coupé).
    """
    source, sortie = Path(source), Path(sortie)
    if not source.is_file():
        raise FileNotFoundError(f"La page du point n'existe pas : {source}")
    from playwright.sync_api import sync_playwright  # ici : écrire la page ne demande pas de navigateur

    with sync_playwright() as playwright:
        navigateur = playwright.chromium.launch()
        try:
            onglet = navigateur.new_page(java_script_enabled=False)
            onglet.goto(source.resolve().as_uri(), wait_until="load")
            onglet.pdf(path=str(sortie), print_background=True, prefer_css_page_size=True, tagged=True)
        finally:
            navigateur.close()
    return sortie
