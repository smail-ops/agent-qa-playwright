"""Le fichier .env n'a qu'une porte : un verrou, et une écriture d'un seul geste.

Il garde les clés d'API, les mots de passe de test, le prénom du testeur et les modèles choisis. Trois endroits le
relisaient puis l'écrasaient, chacun de son côté : une mission qui range un mot de passe pendant qu'un réglage
s'enregistre pouvait en perdre une ligne, et un arrêt au mauvais moment le laisser vide, clés d'API comprises.
"""

import os
import stat
import sys
import threading
import time

import pytest

from agent import coffre, fichier_env
from agent.coffre import Coffre
from alfred import maitre, modeles

CLES = "GEMINI_API_KEY=cle-de-test\nANTHROPIC_API_KEY=autre-cle-de-test\n"


def test_changer_remplace_le_fichier_d_un_seul_geste(tmp_path):
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    assert fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n") is True
    assert env.read_text(encoding="utf-8") == CLES + "ALFRED_MAITRE=Smail\n"
    assert [chemin.name for chemin in tmp_path.iterdir()] == [".env"]  # rien ne traîne à côté
    # Sans changement, le fichier n'est pas réécrit
    avant = env.stat().st_mtime_ns
    time.sleep(0.02)
    assert fichier_env.changer(env, lambda texte: texte) is False
    assert env.stat().st_mtime_ns == avant


def test_changer_cree_le_fichier_s_il_manque(tmp_path):
    env = tmp_path / ".env"
    assert fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n") is True
    assert env.read_text(encoding="utf-8") == "ALFRED_MAITRE=Smail\n"
    assert fichier_env.changer(tmp_path / "autre.env", lambda avant: avant) is False and not (tmp_path / "autre.env").exists()


def test_une_ecriture_qui_echoue_laisse_l_ancien_fichier_entier(tmp_path, monkeypatch):
    """Disque plein, programme arrêté en pleine écriture : les clés d'API ne sont jamais perdues."""
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    monkeypatch.setattr(fichier_env, "ESSAIS", 2)
    monkeypatch.setattr(fichier_env.time, "sleep", lambda secondes: None)

    def refus(source, cible):
        raise PermissionError("le fichier est pris")

    monkeypatch.setattr(fichier_env.os, "replace", refus)
    with pytest.raises(OSError, match="Le fichier .env n'a pas pu être écrit"):
        fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n")
    assert env.read_text(encoding="utf-8") == CLES
    assert [chemin.name for chemin in tmp_path.iterdir()] == [".env"]  # le fichier provisoire est retiré

    # L'écriture s'arrête à la moitié : c'est le fichier provisoire qui est abîmé, pas le .env
    monkeypatch.undo()
    vrai = os.fdopen

    def a_moitie(descripteur, *arguments, **options):
        fichier = vrai(descripteur, *arguments, **options)
        ecrire = fichier.write

        def coupe(texte):
            ecrire(texte[: len(texte) // 2])
            raise OSError("plus de place sur le disque")

        fichier.write = coupe
        return fichier

    monkeypatch.setattr(fichier_env.os, "fdopen", a_moitie)
    with pytest.raises(OSError):
        fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n")
    assert env.read_text(encoding="utf-8") == CLES
    assert [chemin.name for chemin in tmp_path.iterdir()] == [".env"]


def test_un_fichier_pris_un_instant_est_reessaye(tmp_path, monkeypatch):
    """Sous Windows, un antivirus ou la synchronisation du dossier tient parfois le fichier une fraction de seconde."""
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    vrai, essais, pauses = os.replace, [], []

    def pris_deux_fois(source, cible):
        essais.append(cible)
        if len(essais) < 3:
            raise PermissionError("le fichier est pris")
        return vrai(source, cible)

    monkeypatch.setattr(fichier_env.os, "replace", pris_deux_fois)
    monkeypatch.setattr(fichier_env.time, "sleep", pauses.append)
    assert fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n") is True
    assert env.read_text(encoding="utf-8") == CLES + "ALFRED_MAITRE=Smail\n"
    assert len(essais) == 3 and len(pauses) == 2


def test_un_seul_changement_a_la_fois(tmp_path):
    """Huit changements en même temps, chacun lent : aucun ne lit le fichier pendant qu'un autre le change."""
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")

    def ajouter(numero):
        def changement(avant):
            time.sleep(0.01)  # le temps qu'un autre lise le même fichier, s'il n'y avait pas de verrou
            return avant + f"LIGNE_{numero}=oui\n"
        fichier_env.changer(env, changement)

    fils = [threading.Thread(target=ajouter, args=(numero,)) for numero in range(8)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    lignes = env.read_text(encoding="utf-8").splitlines()
    assert lignes[:2] == CLES.splitlines()
    assert sorted(lignes[2:]) == [f"LIGNE_{numero}=oui" for numero in range(8)]


@pytest.mark.skipif(sys.platform == "win32", reason="les droits d'un fichier ne se règlent pas ainsi sous Windows")
def test_le_fichier_n_est_lisible_que_par_son_proprietaire(tmp_path):
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    env.chmod(0o644)
    fichier_env.changer(env, lambda avant: avant + "ALFRED_MAITRE=Smail\n")
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    nouveau = tmp_path / "nouveau.env"
    fichier_env.changer(nouveau, lambda avant: "A=1\n")
    assert stat.S_IMODE(nouveau.stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="un lien symbolique demande des droits particuliers sous Windows")
def test_un_env_qui_est_un_lien_reste_un_lien(tmp_path):
    """Un .env rangé ailleurs et relié par un lien : c'est le vrai fichier qui change, le lien reste."""
    vrai = tmp_path / "secrets" / "alfred.env"
    vrai.parent.mkdir()
    vrai.write_text(CLES, encoding="utf-8")
    lien = tmp_path / ".env"
    lien.symlink_to(vrai)
    fichier_env.changer(lien, lambda avant: avant + "ALFRED_MAITRE=Smail\n")
    assert lien.is_symlink() and vrai.read_text(encoding="utf-8") == CLES + "ALFRED_MAITRE=Smail\n"


def test_definir_et_retirer_une_ligne(tmp_path):
    env = tmp_path / ".env"
    env.write_text(CLES + "CLAUDE_MODEL=ancien\n# un commentaire\n", encoding="utf-8")
    fichier_env.definir(env, "CLAUDE_MODEL", "claude-sonnet-5-6")
    assert env.read_text(encoding="utf-8") == CLES + "# un commentaire\nCLAUDE_MODEL=claude-sonnet-5-6\n"
    fichier_env.definir(env, "CLAUDE_MODEL", None)  # la ligne disparaît, le reste ne bouge pas
    assert env.read_text(encoding="utf-8") == CLES + "# un commentaire\n"
    fichier_env.definir(env, "CLAUDE_MODEL", None)
    assert env.read_text(encoding="utf-8") == CLES + "# un commentaire\n"
    # Une clé dont le nom commence pareil n'est pas touchée
    env.write_text("CLAUDE_MODEL_ORACLE=x\nCLAUDE_MODEL=y", encoding="utf-8")  # sans retour à la ligne final
    fichier_env.definir(env, "CLAUDE_MODEL", "z")
    assert env.read_text(encoding="utf-8") == "CLAUDE_MODEL_ORACLE=x\nCLAUDE_MODEL=z\n"


# --- Les trois endroits qui écrivent le .env passent par cette porte ----------------------


def test_les_trois_ecritures_passent_par_la_meme_porte(tmp_path, monkeypatch):
    """Le prénom, le modèle et le mot de passe d'une mission : chacun passe par changer(), donc sous le même verrou."""
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    passages = []
    vrai = fichier_env.changer
    monkeypatch.setattr(fichier_env, "changer", lambda chemin, changement: passages.append(chemin) or vrai(chemin, changement))
    monkeypatch.setenv("ALFRED_MAITRE", "")
    maitre.enregistrer("Smail", env)
    modeles.enregistrer("claude", "claude-sonnet-5-6", env)
    noms = coffre.store("https://www.saucedemo.com/", Coffre({"[mot de passe]": "secret_sauce"}), ["[mot de passe]"], env)
    assert passages == [env, env, env] and noms == {"[mot de passe]": "MOT_DE_PASSE_SAUCEDEMO_COM"}
    lignes = env.read_text(encoding="utf-8").splitlines()
    assert lignes[:2] == CLES.splitlines()
    assert "ALFRED_MAITRE=Smail" in lignes and "MOT_DE_PASSE_SAUCEDEMO_COM='secret_sauce'" in lignes
    assert any(ligne.endswith("=claude-sonnet-5-6") for ligne in lignes)


def test_une_mission_et_deux_reglages_en_meme_temps_ne_perdent_rien(tmp_path, monkeypatch):
    """Des missions rangent leurs mots de passe pendant que le prénom et le modèle changent : toutes les lignes y sont."""
    env = tmp_path / ".env"
    env.write_text(CLES, encoding="utf-8")
    monkeypatch.setenv("ALFRED_MAITRE", "")
    for nom in [nom for nom in os.environ if nom.startswith("MOT_DE_PASSE_SITE")]:
        monkeypatch.delenv(nom)
    erreurs = []

    def sans_erreur(action):
        def tourner():
            try:
                for tour in range(25):
                    action(tour)
            except Exception as erreur:  # noqa: BLE001 : le test échoue plus bas, avec l'erreur
                erreurs.append(erreur)
        return tourner

    def ranger(site):
        return lambda tour: coffre.store(f"https://site{site}.example/", Coffre({"[mot de passe]": f"secret-{site}-{tour}"}),
                                         ["[mot de passe]"], env)

    fils = [threading.Thread(target=sans_erreur(ranger(site))) for site in range(3)]
    fils.append(threading.Thread(target=sans_erreur(lambda tour: maitre.enregistrer(f"Smail{'x' * (tour % 3)}", env))))
    fils.append(threading.Thread(target=sans_erreur(lambda tour: modeles.enregistrer("claude", f"modele-{tour}", env))))
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    assert erreurs == []
    lignes = env.read_text(encoding="utf-8").splitlines()
    assert lignes[:2] == CLES.splitlines()  # les clés d'API n'ont pas bougé
    secrets = [ligne for ligne in lignes if ligne.startswith("MOT_DE_PASSE_")]
    assert len(secrets) == 75 and len({ligne.split("=")[0] for ligne in secrets}) == 75  # 3 sites x 25, aucun nom en double
    assert sum(ligne.startswith("ALFRED_MAITRE=") for ligne in lignes) == 1
    assert [ligne for ligne in lignes if ligne.endswith("=modele-24")] != []


def test_un_env_illisible_ne_bloque_pas_les_tests_generes(tmp_path):
    """Le dossier refuse l'écriture, ou le .env est un dossier : les noms des variables sont donnés quand même."""
    env = tmp_path / ".env"
    env.mkdir()  # ni lisible ni inscriptible comme un fichier
    noms = coffre.store("https://www.saucedemo.com/", Coffre({"[mot de passe]": "secret_sauce"}), ["[mot de passe]"], env)
    assert noms == {"[mot de passe]": "MOT_DE_PASSE_SAUCEDEMO_COM"}
    with pytest.raises(OSError, match="Le fichier .env"):
        maitre.enregistrer("Smail", env)
