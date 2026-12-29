"""Mots de passe du cas de test : jamais envoyés au modèle, jamais écrits dans les fichiers produits.

Le testeur écrit le mot de passe dans le cas de test, entre guillemets, sur la ligne qui parle du
mot de passe : « Saisir « secret_sauce » dans le champ Mot de passe ». Le programme le remplace par
un repère, « [mot de passe] », dans tout ce qui part au modèle. Le modèle saisit ce repère, et le
programme tape le vrai mot de passe à sa place. Le rapport, la fiche d'anomalie et la mémoire ne
gardent que le repère.

Les tests générés, eux, rejouent sans le programme : ils lisent le mot de passe dans le fichier
.env du projet (exclu de Git), où l'agent l'écrit sous un nom comme MOT_DE_PASSE_SAUCEDEMO_COM.
Un même mot de passe sur un même site garde le même nom d'un cas de test à l'autre.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from . import fichier_env

if TYPE_CHECKING:
    from .actions import Action

PLACEHOLDER = "[mot de passe]"
ENV_PREFIX = "MOT_DE_PASSE_"
# Un secret déclaré par le testeur : {secret:NOM}, dont la valeur se lit dans la variable ALFRED_SECRET_NOM (fichier .env).
# Le préfixe est imposé : un cas ne peut pas faire lire une clé d'API, ni une autre variable de l'ordinateur.
ENV_SECRET = "ALFRED_SECRET_"
_DECLARE = re.compile(r"\{secret:([A-Za-z][A-Za-z0-9_]*)\}")
_KEYWORD = re.compile(r"mots? de passe|password|passwd|\bmdp\b|passcode|code secret|code pin|\bpin\b", re.IGNORECASE)
_QUOTED = re.compile(r"«\s*([^«»]+?)\s*»|\"([^\"]+)\"|“([^”]+)”")
_ARGS = ("text", "value")  # arguments d'une action qui peuvent contenir un mot de passe (fill, check_value)


_FIELD_WORDS = 5  # un nom de champ entre guillemets tient en quelques mots, sans point final (sinon, c'est un message)


def _isolated(line: str, match: re.Match) -> bool:
    """Le mot est entier : « champ Password » ou « new_password » oui, « SuperSecretPassword! » non."""
    before = line[match.start() - 1] if match.start() else " "
    rest = line[match.end():]
    rest = rest[1:] if rest[:1] == "s" else rest  # pluriel : « passwords »
    return not before.isalpha() and not rest[:1].isalpha()


def _field_name(value: str) -> bool:
    """Un nom de champ entre guillemets (« Mot de passe », "Password", « new_password »), pas une phrase affichée."""
    return len(value.split()) <= _FIELD_WORDS and not value.rstrip().endswith((".", "!", "?"))


# Ce qui tient déjà la place du mot de passe, hors des guillemets : un blanc (<mot de passe>) ou un repère
_REPERE = re.compile(r"<[^<>\n]{1,60}>|\{secret:[^{}\s]*\}|\[mots? de passe[^\]\n]*\]", re.IGNORECASE)
_ADRESSE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")  # la forme d'une adresse e-mail : un identifiant, pas un mot de passe
# Le mot qui présente la valeur d'après comme l'identifiant du compte : « identifiant « admin » », « le compte « x » »
_IDENTIFIANT = re.compile(r"(?:identifiants?|logins?|utilisateurs?|user ?names?|e-?mails?|courriels?|nom d'utilisateur|"
                          r"comptes?(?: de (?:test|d[ée]mo(?:nstration)?))?)\s*:?\s*$", re.IGNORECASE)


# « Saisir « x » dans le champ Mot de passe » : ce qu'on tape dans ce champ est écrit avant « dans », pas après.
# Quelques mots peuvent séparer « dans » du mot-clé (« dans le champ Nouveau mot de passe »), sans virgule ni « et ».
_VERS_LE_CHAMP = re.compile(r"\b(?:dans|in|into|sur)\s+(?:(?:le|la|les|the)\s+|l')?(?:(?:champ|zone|case|field)\s+)?"
                            r"((?:[^\s«»\"“”,;:.()]+\s+){0,3})[«\"“]?\s*$", re.IGNORECASE)
_LIAISON = re.compile(r"\b(?:et|puis|ou|and|then|or)\b", re.IGNORECASE)


def _vers_le_champ(avant: str) -> bool:
    """Le texte qui précède le mot « mot de passe » y mène par « dans » : c'est le nom du champ où l'on tape."""
    lien = _VERS_LE_CHAMP.search(avant)
    return lien is not None and _LIAISON.search(lien.group(1)) is None


def _lignes_des_resultats(case_text: str) -> set[str]:
    """Les lignes « Résultats attendus » d'un cas : elles disent ce que la page montre, personne n'y tape rien."""
    if "\n" not in case_text:
        return set()
    from .testcase import resultats_attendus  # ici : testcase.py n'a pas besoin du coffre, et l'inverse est rare

    return {" ".join(attendu.texte.split()) for attendu in resultats_attendus(case_text)} - {""}


def _values(case_text: str) -> list[str]:
    """Les mots de passe du cas : sur une ligne qui parle de mot de passe, la valeur entre guillemets la plus proche.

    Le mot « mot de passe » (ou « password ») qui compte est celui du nom du champ, hors des guillemets :
    « Saisir « SuperSecretPassword! » dans le champ Password » donne SuperSecretPassword!. Une phrase entre
    guillemets qui contient le mot (« Mot de passe incorrect ») n'est pas un mot de passe, ni le mot seul
    (« Password »). Quand le mot n'apparaît qu'entre guillemets (le champ "Password" d'un scénario Gherkin,
    « new_password »), ce qui le contient est le nom du champ : la valeur est à côté, si la ligne y tape quelque
    chose. Une ligne où le mot n'est que dans un message (« Your password is invalid! ») ne donne rien.

    Ne sont jamais pris pour un mot de passe : ce qui suit un mot comme « identifiant » ou « compte », une adresse
    e-mail, un libellé cité par un résultat attendu, et toute valeur d'une ligne où la place du mot de passe est
    déjà tenue par un blanc (<mot de passe>) ou par un repère ({secret:NOM}). Sans cela, l'identifiant du compte
    devenait « [mot de passe] » pour l'IA, et le programme le tapait dans le champ du mot de passe.
    """
    found: list[str] = []
    resultats = _lignes_des_resultats(case_text)
    for line in case_text.splitlines():
        if _KEYWORD.search(line) is None:
            continue
        if resultats and " ".join(_PUCE.sub("", line).split()) in resultats:
            continue  # un résultat attendu : le mot de passe d'une étape y sera caché quand même (Coffre.hide)
        quoted = [(match.start(), match.end(), next(group for group in match.groups() if group).strip())
                  for match in _QUOTED.finditer(line)]

        def dehors(position: int) -> bool:
            return not any(start <= position < end for start, end, _ in quoted)  # noqa: B023 (appelée dans ce tour)

        outside = [m for m in _KEYWORD.finditer(line) if dehors(m.start()) and _isolated(line, m)]
        names = [(start, end) for start, end, value in quoted if _KEYWORD.search(value) and _field_name(value)]
        if outside:
            anchor = (outside[0].start(), outside[0].end())
        elif names and (_TAPE.search(_QUOTED.sub(" ", line)) or _CONNECTE.search(_QUOTED.sub(" ", line))):
            anchor = names[0]  # « je saisis "x" dans le champ "Password" » : on y tape quelque chose
        else:
            continue  # le mot n'est que dans un message affiché, dans un mot plus long, ou dans un champ qu'on ne remplit pas

        def usable(start: int, value: str) -> bool:
            if not value or value.startswith("[") or _KEYWORD.fullmatch(value) or _DECLARE.fullmatch(value):
                return False  # vide, déjà un repère ([mot de passe], {secret:NOM}), ou le nom du champ
            if _ADRESSE.fullmatch(value) or _IDENTIFIANT.search(_QUOTED.sub(" ", line[:start]).rstrip() + " "):  # noqa: B023
                return False  # l'identifiant du compte
            if _KEYWORD.search(value):  # « Mot de passe incorrect » ; le nom du champ quand le mot n'est qu'entre guillemets
                return bool(outside) and not re.search(r"\s", value)  # noqa: B023 (appelée dans ce tour de boucle)
            return True

        # Ce qui peut tenir la place du mot de passe : une valeur entre guillemets, un blanc ou un repère déjà posé
        candidates = [(start, end, value) for start, end, value in quoted if usable(start, value)]
        candidates += [(m.start(), m.end(), None) for m in _REPERE.finditer(line) if dehors(m.start())]
        if not candidates:
            continue

        def ecart(candidate: tuple) -> tuple[int, int]:
            """La distance au mot « mot de passe » ; à égalité, ce qui le suit passe avant ce qui le précède."""
            start, end, _ = candidate
            if start >= anchor[1]:  # noqa: B023 (appelée dans ce tour de boucle)
                return start - anchor[1], 0  # noqa: B023
            return max(anchor[0] - end, 0), 1  # noqa: B023

        # « Saisir « a » dans le champ Mot de passe et « b » dans Ville » : le mot de passe est « a », tapé dans son champ
        tapes = [candidate for candidate in candidates if candidate[1] <= anchor[0]] if _vers_le_champ(line[:anchor[0]]) else []
        value = max(tapes, key=lambda candidate: candidate[1])[2] if tapes else min(candidates, key=ecart)[2]
        if value is not None and value not in found:  # None : la place est tenue par un blanc ou un repère, rien à cacher ici
            found.append(value)
    return found


# Une étape qui tape un mot de passe (« Saisir le mot de passe Tr0ub4dor ») ou qui connecte un compte en donnant ses
# identifiants (« Se connecter avec admin / Tr0ub4dor »), sans guillemets ni repère : le programme ne sait pas quoi cacher.
_TAPE = re.compile(r"\b(?:saisi[rsteaz]*|tap(?:e[rsz]?|ant)|entre[rz]?|renseigne[rz]?|rempli[rstz]*|[ée]cri(?:re|s|t|vez)|"
                   r"mett(?:re|ez)|type|enter|fill|input)\b", re.IGNORECASE)
_CONNECTE = re.compile(r"(?:\bse connecter|\bconnecte[zr]?-(?:toi|vous)|\bconnexion|\bs'identifier|\bs'authentifier|"
                       r"\blog ?in|\bsign ?in)\s+(?:avec|with|en tant qu[e']|as)\s*\S", re.IGNORECASE)
_PUCE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*")
ALERTE = ("Étape « {etape} » : je n'y vois aucun mot de passe à cacher. S'il est écrit sans guillemets, il part en clair "
          "vers l'IA et dans le rapport. Écrivez {{secret:NOM}} à sa place, avec sa valeur dans le fichier .env.")


def alertes(case_text: str) -> list[str]:
    """Les étapes du cas qui semblent taper un mot de passe que rien ne cache. Une phrase par étape, pour le testeur.

    Ce n'est qu'un signal : le programme ne comprend pas la phrase. Une connexion « avec » des identifiants n'est
    signalée que si le cas ne cache aucun mot de passe : sinon, il est sans doute donné à une autre étape.
    """
    from .testcase import resultats_attendus  # ici : testcase.py n'a pas besoin du coffre, et l'inverse est rare

    cache_deja = bool(_values(case_text)) or _DECLARE.search(case_text) is not None
    attendus = [" ".join(attendu.texte.split()) for attendu in resultats_attendus(case_text)]
    trouvees = []
    for line in case_text.splitlines():
        if line.lstrip().startswith("#"):
            continue  # le titre du cas ou d'une section (« # CT-11 Connexion avec les champs vides ») : pas une étape
        if _DECLARE.search(line) or _values(line):
            continue  # un mot de passe y est déclaré, ou deviné : il est caché
        if any(_KEYWORD.search(blanc.group(0)) for blanc in _REPERE.finditer(_QUOTED.sub(" ", line))):
            continue  # « <mot de passe> », « [mot de passe] » : aucun mot de passe n'est écrit ici, le cas est à compléter
        contenu = " ".join(_PUCE.sub("", line).split())
        if contenu and any(attendu and (attendu in contenu or contenu in attendu) for attendu in attendus):
            continue  # un résultat attendu décrit ce qu'on doit voir : personne n'y tape rien
        dehors = _QUOTED.sub(" ", line)
        tape = _TAPE.search(dehors) and any(_isolated(dehors, mot) for mot in _KEYWORD.finditer(dehors))
        connecte = not cache_deja and _CONNECTE.search(dehors)
        if tape or connecte:
            trouvees.append(ALERTE.format(etape=_PUCE.sub("", line).strip()))
    return trouvees


def _word(value: str) -> re.Pattern:
    """La valeur en mot entier : le mot de passe « admin » ne touche pas à « administrateur »."""
    return re.compile(rf"(?<![\w]){re.escape(value)}(?![\w])")


def variable(nom: str) -> str:
    """La variable du fichier .env qui garde la valeur de {secret:NOM} : ALFRED_SECRET_NOM."""
    return ENV_SECRET + nom.upper()


# Ce qu'un secret garde se lit dans son nom, mot entier par mot entier (les mots sont séparés par des tirets bas)
_MOT_DE_PASSE_DANS_LE_NOM = re.compile(r"(?:^|_)(?:MOT_DE_PASSE|MDP|PASSWORD|PASSWD|PASS|PWD)\d*(?:_|$)")
_IDENTIFIANT_DANS_LE_NOM = re.compile(
    r"(?:^|_)(?:IDENTIFIANT|LOGIN|UTILISATEUR|USER|USERNAME|E_?MAIL|MAIL|COURRIEL|COMPTE)\d*(?:_|$)")


def nature(nom: str) -> tuple[str, bool]:
    """Ce que garde un secret déclaré, d'après son nom : son libellé dans la page, et si sa saisie reste masquée.

    Un identifiant se tape en clair : masqué, une faute de frappe ne se voit pas, et la connexion échoue sans qu'on
    sache pourquoi. Un mot de passe est masqué, et tout le reste aussi : dans le doute, on cache.
    """
    nom = nom.upper()
    if _MOT_DE_PASSE_DANS_LE_NOM.search(nom):
        return "Mot de passe", True
    if _IDENTIFIANT_DANS_LE_NOM.search(nom):
        return "Identifiant", False
    return "Secret", True


def acces(case_text: str) -> list[dict]:
    """Les secrets qu'un cas déclare, dans l'ordre où il les nomme : la variable, ce qu'elle garde, et s'il lui
    manque sa valeur. La valeur elle-même n'y est jamais : la page sait qu'elle existe, pas ce qu'elle vaut."""
    vus: set[str] = set()
    liste = []
    for match in _DECLARE.finditer(case_text):
        nom = match.group(1).upper()
        if nom in vus:
            continue
        vus.add(nom)
        libelle, masque = nature(nom)
        liste.append({"variable": variable(nom), "libelle": libelle, "masque": masque,
                      "manque": not os.environ.get(variable(nom), "").strip()})
    return liste


_REPERE_TAPE = re.compile(r"\[mots? de passe(?: \d+)?\]|\{secret:[^{}\s]*\}", re.IGNORECASE)


def repere_sans_valeur(texte: str) -> str:
    """Le repère qui reste dans un texte à taper, une fois les mots de passe du cas remis : rien ne le remplace."""
    reste = _REPERE_TAPE.search(texte)
    return reste.group(0) if reste else ""


@dataclass
class Coffre:
    """Les mots de passe d'un cas de test : repère -> valeur.

    Deux sortes de repères. « [mot de passe] » : un mot de passe écrit dans le cas, que le programme a deviné (un
    mot-clé et des guillemets sur la ligne). « {secret:NOM} » : un secret que le testeur déclare ; le cas ne contient
    que ce repère, la valeur vient de la variable ALFRED_SECRET_NOM.
    """

    secrets: dict[str, str] = field(default_factory=dict)
    declares: dict[str, str] = field(default_factory=dict)  # repère {secret:NOM} -> variable qui garde sa valeur
    manquants: list[str] = field(default_factory=list)  # les NOM déclarés dont la variable n'a pas de valeur

    @classmethod
    def from_case(cls, case_text: str, *autres: str) -> Coffre:
        """autres : d'autres textes dont les mots de passe restent cachés aussi (le cas d'origine d'une variante)."""
        values = _values(case_text)
        for texte in autres:
            values += [value for value in _values(texte) if value not in values]
        if len(values) == 1:
            secrets = {PLACEHOLDER: values[0]}
        else:
            secrets = {f"[mot de passe {index}]": value for index, value in enumerate(values, 1)}
        declares, manquants = {}, []
        for texte in (case_text, *autres):
            for match in _DECLARE.finditer(texte):
                repere, nom = match.group(0), match.group(1)
                valeur = os.environ.get(variable(nom), "")
                if valeur.strip():
                    secrets[repere], declares[repere] = valeur, variable(nom)
                elif nom.upper() not in (autre.upper() for autre in manquants):
                    manquants.append(nom)
        return cls(secrets, declares, manquants)

    @classmethod
    def du_cas(cls, case) -> Coffre:
        """Les mots de passe d'un cas de test. Pour une variante du chasseur de bugs, ceux du cas d'origine aussi :
        elle peut les reprendre sur une ligne qui ne parle pas de mot de passe, et ils restent cachés quand même."""
        origine = getattr(case, "origine", None)
        return cls.from_case(case.text, *([origine.text] if origine is not None else []))

    def hide(self, text: str) -> str:
        """Le texte, avec un repère à la place de chaque mot de passe (le plus long d'abord)."""
        for placeholder, value in sorted(self.secrets.items(), key=lambda item: -len(item[1])):
            text = _word(value).sub(placeholder, text)
        return text

    def reveal(self, text: str) -> str:
        """Le texte d'un cas, tel que le testeur l'aurait écrit : un mot de passe deviné y retourne (il y était), un
        secret déclaré y reste un repère. Ce texte peut être écrit dans un fichier (une variante de chasse)."""
        for placeholder, value in self.secrets.items():
            if placeholder not in self.declares:
                text = text.replace(placeholder, value)
        return text

    def _a_taper(self, text: str) -> str:
        """Ce qui est tapé dans la page : la vraie valeur à la place de chaque repère, deviné ou déclaré."""
        for placeholder, value in self.secrets.items():
            text = text.replace(placeholder, value)
        return text

    def manque(self) -> str:
        """La phrase qui dit quel secret déclaré n'a pas de valeur, et quoi faire. Vide s'il n'en manque aucun."""
        if not self.manquants:
            return ""
        noms = [variable(nom) for nom in self.manquants]
        if len(noms) == 1:
            return (f"Secret manquant : le cas écrit {{secret:{self.manquants[0]}}}, mais la variable {noms[0]} n'a pas de valeur. "
                    f"Ajoutez la ligne {noms[0]}=… dans le fichier .env, puis relancez Alfred.")
        liste = ", ".join(noms[:-1]) + f" et {noms[-1]}"
        return (f"Secrets manquants : les variables {liste} n'ont pas de valeur. Ajoutez une ligne pour chacune dans le "
                "fichier .env (NOM=…), puis relancez Alfred.")

    def _with(self, action: Action, change) -> Action:
        args = {name: change(value) if name in _ARGS and isinstance(value, str) else value for name, value in action.args.items()}
        return replace(action, args=args) if args != action.args else action

    def hide_action(self, action: Action) -> Action:
        """L'action telle qu'elle est notée (historique, rapport, mémoire) : avec le repère, jamais le mot de passe."""
        return self._with(action, self.hide)

    def reveal_action(self, action: Action) -> Action:
        """L'action telle qu'elle est exécutée : avec le vrai mot de passe."""
        return self._with(action, self._a_taper)

    def placeholders_in(self, text: str) -> list[str]:
        return [placeholder for placeholder in self.secrets if placeholder in text]


# --- Le fichier .env, pour les tests générés ---------------------------------------------


def site_name(url: str) -> str:
    """Le site, pour nommer la variable : https://www.saucedemo.com/ donne SAUCEDEMO_COM."""
    host = (urlsplit(url).hostname or "site").lower()
    host = host[4:] if host.startswith("www.") else host
    return re.sub(r"[^A-Z0-9]+", "_", host.upper()).strip("_") or "SITE"


def _variables(texte: str) -> dict[str, str]:
    """Les variables MOT_DE_PASSE_* du contenu d'un fichier .env, comme les lit python-dotenv."""
    try:
        from dotenv import dotenv_values

        values = dotenv_values(stream=io.StringIO(texte), interpolate=False) if texte else {}
    except ImportError:
        values = {}
    return {name: value for name, value in values.items() if name.startswith(ENV_PREFIX) and value is not None}


def _env_line(name: str, value: str) -> str:
    if "'" not in value:
        return f"{name}='{value}'"  # entre apostrophes : aucun échappement (mais python-dotenv y remplace encore « ${NOM} »)
    return f'{name}="' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


_NOM_DE_SECRET = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
MAX_SECRET = 200  # caractères


def enregistrer(nom: str, valeur: object, env_path: Path | str = ".env") -> str:
    """Donne sa valeur à un secret déclaré ({secret:NOM}) : la ligne ALFRED_SECRET_NOM du fichier .env, et la variable
    de ce programme (le cas se lance tout de suite, sans relancer Alfred). Renvoie le nom de la variable.

    Le nom est imposé (préfixe ALFRED_SECRET_) : cette porte ne peut pas réécrire une clé d'API. La valeur tient sur
    une ligne : un retour à la ligne y glisserait une autre variable.
    """
    nom = str(nom or "").strip()
    if not _NOM_DE_SECRET.fullmatch(nom):
        raise ValueError("Nom de secret invalide : une lettre, puis des lettres, des chiffres ou des tirets bas (40 caractères au plus).")
    if not isinstance(valeur, str) or not valeur.strip():
        raise ValueError("Donnez une valeur au secret.")
    if valeur.splitlines() != [valeur] or any(ord(caractere) < 32 or ord(caractere) == 127 for caractere in valeur):
        raise ValueError("La valeur d'un secret tient sur une ligne, sans caractère invisible.")
    if len(valeur) > MAX_SECRET:
        raise ValueError(f"La valeur d'un secret ne dépasse pas {MAX_SECRET} caractères.")
    cle = variable(nom)
    ligne = _env_line(cle, valeur)
    if "${" in valeur:  # à la lecture du fichier, « ${NOM} » est remplacé par la variable NOM, même entre apostrophes
        raise ValueError("Alfred ne sait pas garder un secret qui contient « ${ » : le fichier .env le transformerait à la lecture.")
    if _relue(ligne) != {cle: valeur}:  # filet : ce que le fichier rendrait à la relance n'est pas ce qui a été donné
        raise ValueError("Le fichier .env ne sait pas garder cette valeur telle quelle.")

    def changement(avant: str) -> str:
        lignes = [autre for autre in avant.splitlines() if not autre.startswith(f"{cle}=")]
        return "\n".join([*lignes, ligne]) + "\n"

    fichier_env.changer(Path(env_path), changement)
    os.environ[cle] = valeur
    return cle


def _relue(ligne: str) -> dict:
    """Une ligne du fichier .env, lue comme Alfred la lit à son démarrage."""
    from dotenv import dotenv_values

    return dict(dotenv_values(stream=io.StringIO(ligne + "\n")))


def store(url: str, coffre: Coffre, placeholders: list[str], env_path: Path | str = ".env") -> dict[str, str]:
    """Nomme les mots de passe dont les tests générés ont besoin, et écrit ceux qui manquent dans le fichier .env.

    Renvoie repère -> nom de la variable. Un mot de passe déjà rangé pour ce site garde son nom.
    """
    base = ENV_PREFIX + site_name(url)
    names: dict[str, str] = {}

    def ranger(before: str) -> str:
        """Le contenu du .env avec les mots de passe qui manquent. Les noms se choisissent ici, sous le verrou du
        fichier : deux missions qui finissent ensemble ne prennent pas le même."""
        existing, added = _variables(before), []
        names.clear()
        for placeholder in placeholders:
            value = coffre.secrets.get(placeholder)
            if value is None:
                continue
            if placeholder in coffre.declares:  # un secret déclaré a déjà sa variable : rien à ranger
                names[placeholder] = coffre.declares[placeholder]
                continue
            name = next((key for key, known in existing.items()
                         if known == value and (key == base or key.startswith(base + "_"))), None)
            if name is None:
                name, index = base, 2
                while name in existing:
                    name, index = f"{base}_{index}", index + 1
                existing[name] = value
                added.append(_env_line(name, value))
            names[placeholder] = name
            os.environ.setdefault(name, value)  # les tests générés peuvent tourner tout de suite
        if not added:
            return before
        header = "" if ENV_PREFIX in before else "# Mots de passe de test, lus par les tests générés (jamais écrits dans les tests)\n"
        separator = "" if not before or before.endswith("\n") else "\n"
        return before + separator + header + "\n".join(added) + "\n"

    try:
        fichier_env.changer(Path(env_path), ranger)
    except OSError:  # dossier protégé, fichier illisible : les tests générés demanderont la variable
        if not names:
            ranger("")
    return names


def env_names(run) -> dict[str, str]:
    """Repère -> variable du fichier .env, pour les tests générés d'une exécution."""
    if run.coffre is None or not run.coffre.secrets:
        return {}
    known = run.secrets or {}
    return {placeholder: run.coffre.declares.get(placeholder) or known.get(placeholder) or default_name(run.case.url, placeholder)
            for placeholder in run.coffre.secrets}


def split(text: str, names: dict[str, str]) -> list[tuple[bool, str]]:
    """Le texte en morceaux : (False, texte tel quel) ou (True, variable du mot de passe)."""
    if not names or not any(placeholder in text for placeholder in names):
        return [(False, text)]
    pattern = re.compile("|".join(re.escape(placeholder) for placeholder in sorted(names, key=len, reverse=True)))
    parts, last = [], 0
    for match in pattern.finditer(text):
        if match.start() > last:
            parts.append((False, text[last:match.start()]))
        parts.append((True, names[match.group()]))
        last = match.end()
    if last < len(text):
        parts.append((False, text[last:]))
    return parts


def default_name(url: str, placeholder: str) -> str:
    """Nom de la variable quand le fichier .env n'a pas été consulté : MOT_DE_PASSE_SITE, MOT_DE_PASSE_SITE_2..."""
    index = re.search(r"(\d+)\]$", placeholder)
    suffix = f"_{index.group(1)}" if index and index.group(1) != "1" else ""
    return ENV_PREFIX + site_name(url) + suffix
