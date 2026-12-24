"""Le README promet Python 3.10 ou plus. Les tests tournent avec une version plus récente : ce contrôle garde la promesse.

Depuis Python 3.12, une f-string accepte entre ses accolades une barre oblique inverse et le guillemet qui ouvre la
chaîne. Un Python plus ancien refuse le fichier entier dès la lecture : Alfred ne démarrerait plus.
"""

import io
import sys
import tokenize
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent


def ecritures_de_python_3_12(source: str) -> list[int]:
    """Les lignes qu'un Python d'avant la 3.12 refuse : entre les accolades d'une f-string, une barre oblique
    inverse, un commentaire, ou le guillemet qui ouvre la chaîne."""
    if sys.version_info < (3, 12):  # ce Python-là refuse déjà ces écritures : il suffit de lui faire lire le code
        try:
            compile(source, "<code>", "exec")
        except SyntaxError as exc:
            return [exc.lineno or 0]
        return []
    lignes, chaines = [], []  # chaines : pour chaque f-string ouverte, [son guillemet, profondeur des accolades]
    for jeton in tokenize.generate_tokens(io.StringIO(source).readline):
        dans_une_expression = bool(chaines) and chaines[-1][1] > 0
        if jeton.type == tokenize.FSTRING_START:
            guillemet = jeton.string.lstrip("rRfFbBuU")
            if dans_une_expression and chaines[-1][0] in guillemet:  # f"...{f"..."}..." ; dans une chaîne à trois guillemets, c'est permis
                lignes.append(jeton.start[0])
            chaines.append([guillemet, 0])
        elif jeton.type == tokenize.FSTRING_END:
            chaines.pop()
        elif chaines and jeton.type == tokenize.OP and jeton.string in ("{", "}"):
            chaines[-1][1] += 1 if jeton.string == "{" else -1
        elif dans_une_expression and jeton.type != tokenize.FSTRING_MIDDLE:
            meme_guillemet = jeton.type == tokenize.STRING and chaines[-1][0] in jeton.string
            if "\\" in jeton.string or jeton.type == tokenize.COMMENT or meme_guillemet:
                lignes.append(jeton.start[0])
    return sorted(set(lignes))


def test_le_controle_reconnait_les_ecritures_de_python_3_12():
    refusees = ["x = f'{d['cle']}'", 'x = f"{d["cle"]}"', "x = f'{sep.join(\"a\\n\")}'", "x = f'{nom(\"l\\'IA\")}'",
                'x = f"{f"{y}"}"']
    acceptees = ["x = f'{d[\"cle\"]}'", 'x = f"{d[\'cle\']}"', "x = f'l\\'IA : {nom}'", "x = f'{{pas une expression}} {y:.1f}'",
                 'x = f"""{d["cle"]}"""', "x = f'{y!r:>10}'", "x = f'{ {\"a\": 1}[\"a\"] }'", 'x = f"{f\'{y}\'}"',
                 "x = '\\\\'\ny = f'{x}'", 'x = f"""<ul>{"".join(f"<li>{y}</li>" for y in z)}</ul>"""']
    assert [ecritures_de_python_3_12(code) for code in refusees] == [[1]] * len(refusees)
    assert [ecritures_de_python_3_12(code) for code in acceptees] == [[]] * len(acceptees)


def test_code_lisible_par_le_python_promis():
    assert "Il te faut Python 3.10 ou plus." in (RACINE / "README.md").read_text(encoding="utf-8")
    fautes = {}
    for chemin in sorted(chemin for dossier in ("agent", "alfred", "tests") for chemin in (RACINE / dossier).glob("*.py")):
        lignes = ecritures_de_python_3_12(chemin.read_text(encoding="utf-8"))
        if lignes:
            fautes[chemin.relative_to(RACINE).as_posix()] = lignes
    assert fautes == {}
