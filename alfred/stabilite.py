"""Test de stabilité : le même cas, joué plusieurs fois. Donne-t-il toujours le même résultat ?

Un test qui échoue une fois sur cinq sans que le site ait changé fait perdre confiance dans toute la
campagne. Alfred rejoue le cas (3 à 10 fois) et conclut, par des règles fixes :

- stable : réussi à chaque fois ;
- instable : tantôt réussi, tantôt en échec, avec l'endroit où il échoue le plus souvent ;
- échec constant : en échec à chaque fois, donc sans doute un vrai bug, ou un cas à corriger ;
- non concluant : trop peu de passages utiles (quota, arrêt, navigateur absent).

Les passages après le premier rejouent le parcours mémorisé, sans appel au modèle.
"""

from __future__ import annotations

from collections import Counter

from agent import couverture

MIN_FOIS, MAX_FOIS = 3, 10


def verifier_fois(valeur) -> int:
    try:
        fois = int(valeur)
    except (TypeError, ValueError):
        raise ValueError("Le nombre de passages doit être un nombre.") from None
    if not MIN_FOIS <= fois <= MAX_FOIS:
        raise ValueError(f"Le nombre de passages va de {MIN_FOIS} à {MAX_FOIS}.")
    return fois


def passage(result) -> dict:
    """Ce qu'il faut retenir d'une exécution (RunResult)."""
    lieu = ""
    if result.status != "PASS":
        ignorees = couverture.sans_effet(result)  # une vérification qui ne compte pas dans le verdict n'est pas « là où ça casse »
        rates = [s for s in result.steps if (s.result.check is False or not s.result.ok) and s.number not in ignorees]
        lieu = (rates[-1].result.detail if rates else result.summary or "").strip().splitlines()[0][:160] if (rates or result.summary) else ""
    return {"statut": result.status, "utile": result.interruption is None, "duree_s": round(result.duration_s, 1), "lieu": lieu,
            "repare": result.healed_at is not None}


def _fois(n: int) -> str:
    return "une fois" if n == 1 else f"{n} fois"


def conclure(passages: list[dict], prevus: int) -> dict:
    utiles = [p for p in passages if p["utile"]]
    reussis = sum(p["statut"] == "PASS" for p in utiles)
    rates = [p for p in utiles if p["statut"] != "PASS"]
    bilan = {"passages": len(passages), "utiles": len(utiles), "reussis": reussis, "prevus": prevus, "lieu": ""}
    if len(utiles) < MIN_FOIS and not (reussis and rates):
        return {**bilan, "verdict": "Non concluant",
                "phrase": f"Non concluant : seulement {len(utiles)} passage{'s' if len(utiles) > 1 else ''} utile{'s' if len(utiles) > 1 else ''} "
                          f"sur {prevus}. Relancez le test de stabilité."}
    if not rates:
        durees = [p["duree_s"] for p in utiles]
        texte = f"Test stable : réussi {_fois(reussis)} sur {len(utiles)}."
        if max(durees) >= 2 * min(durees) and max(durees) - min(durees) >= 5:
            texte += f" Sa durée varie beaucoup, de {min(durees):.0f} à {max(durees):.0f} secondes."
        repares = sum(p["repare"] for p in utiles)
        if repares:
            texte += f" L'IA a dû réparer le parcours {_fois(repares)} : à surveiller."
        return {**bilan, "verdict": "Stable", "phrase": texte}
    lieux = Counter(p["lieu"] for p in rates if p["lieu"])
    lieu, nombre = lieux.most_common(1)[0] if lieux else ("", 0)
    if not reussis:
        texte = (f"Échec à chaque fois, {len(rates)} sur {len(utiles)} : ce n'est pas un test instable, mais sans doute un vrai bug, "
                 "ou un cas de test à corriger.")
        return {**bilan, "verdict": "Échec constant", "lieu": lieu, "phrase": texte + (f" Il échoue ici : {lieu}" if lieu else "")}
    texte = f"Test instable : réussi {_fois(reussis)} sur {len(utiles)}, sans que le cas ait changé."
    if nombre == len(rates) and len(rates) > 1:
        texte += f" Il échoue toujours au même endroit : {lieu.rstrip('.')}. Souvent, une attente trop courte ou une donnée qui change."
    elif len(lieux) > 1:
        texte += " Il échoue à des endroits différents : regardez plutôt du côté de l'environnement (lenteur, données partagées)."
    elif lieu:
        texte += f" Il a échoué ici : {lieu.rstrip('.')}."
    return {**bilan, "verdict": "Instable", "lieu": lieu, "phrase": texte}
