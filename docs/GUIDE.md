# Guide complet d'Alfred

Tout le détail est ici. Pour l'essentiel, le [README](../README.md) suffit.

- [Comment ça marche](#comment-ça-marche)
- [Les garde-fous](#les-garde-fous)
- [Installation (Mac ou Linux)](#installation-mac-ou-linux)
- [Installation (Windows)](#installation-windows)
- [Premier essai, sans clé d'API](#premier-essai-sans-clé-dapi)
- [Lancer un vrai test avec l'IA](#lancer-un-vrai-test-avec-lia)
- [Alfred, l'interface vocale](#alfred-linterface-vocale)
- [Écrire un cas de test](#écrire-un-cas-de-test)
- [Données uniques et sessions](#données-uniques-et-sessions)
- [Proposer des user stories et des cas de test](#proposer-des-user-stories-et-des-cas-de-test)
- [Oracle](#oracle)
- [Navigateurs et appareils](#navigateurs-et-appareils)
- [La campagne SauceDemo](#la-campagne-saucedemo)
- [La campagne terrain](#la-campagne-terrain)
- [Résultats](#résultats)
- [Le bandeau de cookies et les publicités](#le-bandeau-de-cookies-et-les-publicités)
- [La mémoire des parcours](#la-mémoire-des-parcours)
- [La fiche d'anomalie](#la-fiche-danomalie)
- [Les solutions en cas de pépin](#les-solutions-en-cas-de-pépin)
- [Smoke test d'un site](#smoke-test-dun-site)
- [Audit d'un site](#audit-dun-site)
- [Test de stabilité d'un cas](#test-de-stabilité-dun-cas)
- [Batrang, le chasseur de bugs](#batrang-le-chasseur-de-bugs)
- [Test de tension](#test-de-tension)
- [Le point pour le chef de projet](#le-point-pour-le-chef-de-projet)
- [Import dans Squash TM](#import-dans-squash-tm)
- [Tests du projet](#tests-du-projet)
- [Structure du code](#structure-du-code)
- [Dépannage](#dépannage)
- [Limites et pistes](#limites-et-pistes)
- [Licence](#licence)

Un agent IA qui conçoit, exécute et analyse des tests web, comme le ferait un testeur.

On lui donne l'adresse d'un site, ou un cas de test écrit en français comme dans Squash TM. Il pilote un vrai navigateur avec Playwright, vérifie chaque résultat attendu, puis produit des tests automatisés qui se rejouent ensuite **sans IA** : gratuits, rapides et toujours identiques.

| | Ce que fait l'agent |
|---|---|
| **Concevoir** | À partir d'une URL, il analyse le site et propose des **user stories** avec leurs critères d'acceptation en **Gherkin**, puis les **cas de test** d'une user story. |
| **Exécuter** | Il exécute un cas de test, en Markdown ou en Gherkin, avec six familles de vérifications (texte, URL, ordre, nombre, valeur d'un champ ou son format, état d'un bouton ou d'une case). Il entre dans les **iframes** et les **composants web (Shadow DOM)**, même fermés, manie les **listes déroulantes maison**, répond aux **fenêtres JavaScript**, accepte le **bandeau de cookies** (même dans un cadre), bloque les **publicités** plein écran et **attend** un chargement lent. Il tape des **touches du clavier**, **survole**, **double-clique**, fait un **clic droit**, **fait défiler** la page, suit un **nouvel onglet**, **joint un fichier** et **glisse-dépose**. Il teste avec **Chromium, Firefox ou WebKit**, et sur un **téléphone émulé**. **Oracle**, un second agent IA, regarde l'écran quand un résultat se vérifie à l'œil, données personnelles cachées. |
| **Industrialiser** | Chaque exécution génère un test **pytest-playwright** (éléments désignés comme le recommande Playwright, par leur rôle et leur nom), un test **Robot Framework** (SeleniumLibrary), un **scénario Gherkin** exécutable et, si la page appelle son API, une **collection Postman** que **Newman** rejoue. Une **donnée unique** à chaque exécution (`{unique}`) et une **session réutilisée** évitent de recréer un compte ou de se reconnecter. Un parcours réussi est **mémorisé** et rejoué sans IA ; si le site change, l'IA répare le parcours (**auto-réparation**). Les cas de test s'importent dans **Squash TM**. |
| **Analyser** | Quand un test échoue, il rédige la **fiche d'anomalie** (étapes pour reproduire, résultat obtenu et attendu, capture), avec un diagnostic de l'IA présenté comme un avis à confirmer. Sur une erreur technique, le diagnostic s'appuie sur la **documentation officielle** de Playwright, liens à l'appui. Quand un test reste bloqué, il dit ce qui a coincé et **propose une solution**, à appliquer d'un clic (voir [Les solutions en cas de pépin](#les-solutions-en-cas-de-pépin)). |
| **Piloter** | **Alfred**, une interface vocale, commente la mission en direct et répond aux questions : « pourquoi le dernier test a échoué ? », « refais le test de connexion sur le site de recette », « relance les tests en échec », « comment gère-t-on une iframe avec Robot Framework ? » (réponse tirée de la documentation officielle, avec le lien). |
| **Décider** | Un **point pour le chef de projet** : un feu vert, orange ou rouge calculé sans IA à partir des derniers résultats, avec les questions à poser au PO, ce qu'il faut traiter avant de livrer, les cas non testés, les régressions et l'état de chaque exigence. Un message prêt à coller dans un mail l'accompagne. |
| **Se mesurer** | Une **campagne terrain** de 20 cas sur cinq sites d'entraînement, avec un verdict attendu pour chacun, lancée en **une commande** qui reprend où elle s'était arrêtée quand le quota du jour est épuisé, et un **bilan** qui compte les verdicts justes, les faux PASS, les faux FAIL, les appels au modèle et la durée. |

L'IA propose, le programme vérifie : le verdict vient toujours des vérifications réelles, jamais de l'avis du modèle (voir [Les garde-fous](#les-garde-fous)).

![Alfred à la fin d'une mission de démo : la liste des cas, le cadran, la vue du navigateur, le journal des étapes et les tests générés](alfred.png)

## Comment ça marche

```mermaid
flowchart LR
    subgraph Concevoir
        URL[Adresse du site] --> AN[Relevé des pages, sans IA]
        AN --> US[User stories et critères Gherkin]
        US --> CT[Cas de test]
    end
    CT --> A[Agent]
    CT -. fichier Excel .-> SQ[Import dans Squash TM]
    MEM[(Mémoire des parcours)] -. parcours connu, sans IA .-> A
    A -- état de la page --> M[Modèle IA : Gemini ou Claude]
    M -- action en JSON --> A
    A -- clic, saisie, vérification --> N[Navigateur Playwright]
    N -- nouvelle page --> A
    A --> S[Tests pytest, Robot Framework, Gherkin et collection Postman]
    A --> R[Rapport, captures, resultat.json]
    A -- échec --> F[Fiche d'anomalie et diagnostic]
    AL[Alfred : voix et conversation] -.-> A
    DOC[Documentation officielle] -. extraits cités .-> F
    DOC -. extraits cités .-> AL
```

À l'ouverture de la page, les publicités sont bloquées et un bandeau de cookies qui la couvre est accepté par le programme, sans IA (voir [Le bandeau de cookies et les publicités](#le-bandeau-de-cookies-et-les-publicités)). Puis, à chaque tour de l'agent :

1. **Observer** : l'agent liste les éléments visibles de la page (champs, boutons, liens, listes, cases à cocher) et les numérote. Il regarde aussi dans les cadres (iframes) et les composants web (Shadow DOM), et repère les éléments cliquables sans rôle standard, comme les options d'une liste déroulante faite de div, les liens sans adresse ou les articles qui réagissent au clic sans que rien ne l'indique. Quand plusieurs boutons portent le même texte, il précise dans quel bloc se trouve chacun. Un champ sans attribut est nommé par le libellé posé à côté de lui. Au-delà de 80 éléments, ceux qui sont à l'écran passent d'abord, et le modèle sait combien d'autres sont plus loin. Sur une longue page, le modèle reçoit aussi le texte affiché à l'écran et juste en dessous, en plus du début de la page.
2. **Décider** : il envoie au modèle le cas de test, l'historique et cette liste, données personnelles masquées. Le modèle répond par une seule action en JSON, par exemple `{"action": "fill", "args": {"ref": 1, "text": "standard_user"}}`.
3. **Agir** : l'agent valide la réponse, exécute l'action avec Playwright et prend une capture.
4. On recommence jusqu'à ce que le modèle termine le test.

## Les garde-fous

Une IA peut se tromper. Le programme ne lui fait pas confiance aveuglément :

- **Pas de sélecteur inventé** : le modèle désigne un élément par son numéro dans la liste, il ne peut pas cibler un élément qui n'existe pas.
- **Réponse validée** : une réponse mal formée ou une action inconnue n'est jamais exécutée. L'erreur est renvoyée au modèle pour qu'il corrige.
- **Statut fondé sur les vérifications** : si une vérification échoue, le test est FAIL, même si le modèle conclut PASS. Un PASS sans aucune vérification est refusé (statut BLOQUÉ).
- **Un « Réussi » se prouve résultat par résultat** : le programme numérote les lignes de « Résultats attendus » et cherche, pour chacune, la vérification vraie qui la prouve. Une vérification vraie sur un détail sans rapport ne suffit pas. Si le modèle conclut trop tôt, le programme refuse et lui dit ce qui reste à prouver, deux fois au plus. S'il insiste, le test est BLOQUÉ, et le rapport nomme les résultats non vérifiés. Voir [Ce qui prouve un résultat attendu](#ce-qui-prouve-un-résultat-attendu).
- **Vérification vide refusée** : une vérification qui serait vraie sur n'importe quelle page (texte, adresse ou nombre vide, motif qui accepte tout) n'est pas comptée. Le modèle est renvoyé à la vérification demandée.
- **Limites** : 20 actions du modèle au maximum et arrêt après 3 erreurs de suite.
- **Mémoire prudente** : seuls les parcours réussis sont mémorisés, et un élément n'est rejoué que s'il est retrouvé à l'identique. Au moindre doute, c'est le modèle qui cherche.
- **Diagnostic présenté comme un avis** : la fiche d'anomalie sépare les faits (étapes, résultats, capture) de l'avis de l'IA, à confirmer par un testeur.
- **Quotas respectés** : quand l'API signale une limite par minute, l'agent patiente le temps qu'elle indique, et Alfred l'annonce. Un quota du jour épuisé arrête la mission, avec l'heure de renouvellement.
- **Clés protégées** : les clés d'API restent dans un fichier `.env`, exclu de Git, comme les dossiers `memoire/` et `sessions/` (cookies de connexion du compte de test). Ce fichier n'a qu'une seule porte d'écriture : une à la fois, et d'un seul geste, pour qu'un test et un réglage lancés en même temps ne l'abîment pas. Sous macOS et Linux, chaque écriture d'Alfred le laisse lisible par toi seul (droits `600`).
- **Mots de passe jamais envoyés au modèle** : un mot de passe du cas de test est remplacé par le repère « [mot de passe] » dans tout ce qui part au modèle. Le modèle saisit ce repère, et le programme tape le vrai mot de passe à sa place. Le rapport, la fiche d'anomalie et la mémoire ne gardent que le repère, y compris quand une vérification porte sur le mot de passe (« le champ affiche le mot de passe saisi »). Les tests générés lisent le mot de passe dans le fichier `.env`, où l'agent le range (`MOT_DE_PASSE_SAUCEDEMO_COM`) : il n'est écrit dans aucun fichier produit. Un mot de passe peut aussi être déclaré dans le cas sans y être écrit (`{secret:NOM}`, valeur dans `ALFRED_SECRET_NOM`) : voir [Déclarer un mot de passe](#déclarer-un-mot-de-passe). Un seul détecteur sert à l'agent et à la conversation d'Alfred, qui ne prononce donc aucun mot de passe que l'agent cache. Un mot de passe que la page affiche elle-même (certains sites d'entraînement le font) est caché de la même façon, sur les captures du rapport aussi, et la collection Postman comme l'import Squash TM ne gardent que des repères.
- **Terrain borné** : le terrain d'un cas, ce sont les sites dont l'adresse est écrite dans le cas, plus celui où l'adresse du cas mène d'elle-même à l'ouverture (une application qui renvoie vers sa page de connexion). Hors de ce terrain, le modèle n'ouvre aucune adresse, ne tape rien (le mot de passe comme le reste) et ne joint aucun fichier : le programme refuse, et le rapport le dit (« Adresse refusée », « Saisie refusée »). Un fichier de l'ordinateur (`file:///.../.env`) ou Alfred lui-même (`127.0.0.1:8765`) ne s'ouvrent donc pas, et le cadre (iframe) d'un autre site affiché dans une page du terrain reste hors terrain. Un clic du site testé peut mener ailleurs : l'agent y regarde, vérifie et clique, sans rien y envoyer. Si le test se poursuit sur un autre site (connexion, paiement), écris son adresse dans une étape du cas.
- **Texte des pages jamais pris pour un ordre** : les consignes disent au modèle que le texte d'une page est une donnée à tester, pas une consigne (« ouvre cette adresse », « ressaisis ton mot de passe »). Une consigne ne garantit rien : ce sont les bornes du programme, ci-dessus, qui tiennent la porte.
- **Rapports sans script** : le texte d'une page testée arrive dans les rapports (libellés, messages). Il y est toujours écrit comme du texte, et chaque page de rapport interdit elle-même tout script, y compris ouverte comme un fichier, hors d'Alfred.
- **Fichiers joints contrôlés** : l'agent ne joint qu'un fichier du dossier `donnees_de_test/`, désigné par son nom, sans chemin. Une réponse du modèle qui donnerait un chemin (`../.env`) est refusée à la lecture, et le programme revérifie le dossier juste avant de joindre le fichier.
- **Données personnelles masquées** : avant chaque envoi au modèle, les adresses e-mail, numéros de téléphone, de carte bancaire et IBAN affichés par la page sont remplacés par un repère (« [e-mail masqué] »), sauf ceux que le cas de test donne lui-même. Les noms et les adresses postales aussi : la valeur d'un champ Nom, Prénom, Adresse, Code postal ou Ville, une adresse comme « 12 rue de la Paix, 75002 Paris », et le nom qui suit « Bonjour » ou « Logged in as ». Un numéro de carte n'est masqué que s'il passe le contrôle de Luhn, un IBAN que si sa clé est juste : un numéro de commande reste lisible. Quand Oracle regarde l'écran, les mêmes données sont cachées sous un rectangle noir sur la capture qu'il reçoit.
- **Bandeau de cookies accepté sans IA** : seul le bouton qui accepte un bandeau de cookies est cliqué par le programme. Un bouton « Accepter » hors d'un tel bandeau ne l'est jamais, et un cas de test qui porte sur le bandeau (le refuser, vérifier qu'il s'affiche) le laisse au modèle.
- **Publicités bloquées** : les requêtes des régies publicitaires (Google, Amazon, Criteo, Taboola...) sont bloquées, pour l'agent comme pour les tests générés. Une publicité plein écran couvrirait la page sans rien dire du site testé. Le rapport compte les requêtes bloquées.
- **Fenêtres JavaScript tracées** : une fenêtre d'alerte ou de confirmation reçoit OK, sauf consigne contraire du modèle (action `dialog`), et son message est noté dans le rapport. Les tests générés lui font la même réponse, après avoir vérifié son message.
- **Oracle encadré** : l'agent de vision n'a pas de mains et ne reçoit que la capture, données personnelles cachées, avec la phrase à vérifier (ou la capture seule, quand il regarde une page pendant l'analyse d'un site). Son avis (`check_visual`) est marqué comme un avis dans le rapport, n'est pas rejoué par les tests générés (il y figure comme « à automatiser ») et un parcours qui en dépend n'est pas mémorisé. Voir [Oracle](#oracle).
- **Conversation contrôlée** : quand on parle librement à Alfred, le modèle ne peut que proposer une action d'une liste fermée (lancer, afficher, arrêter, ouvrir un fichier, rédiger un cas, analyser un site). Le programme vérifie que le cas existe et que l'adresse est valide, et la réponse lue à voix haute ne contient jamais un mot de passe. Une adresse nouvelle, que tu n'as ni écrite ni dite et que le cas n'indique pas, n'est ni lancée ni analysée : Alfred la montre et attend ton accord.
- **Sources contrôlées** : pour une question sur Playwright, Selenium, Robot Framework, Postman, Appium ou pytest-bdd, ou pour une erreur technique, le programme lit lui-même des pages officielles, choisies dans une liste fermée, et n'envoie au modèle que des extraits numérotés. Les liens affichés sont ceux des extraits que le modèle a cités : il ne peut ni inventer une source, ni citer une page qu'il n'a pas reçue, et une adresse écrite dans sa réponse est retirée.
- **Propositions relues** : les user stories et les cas proposés par l'IA sont contrôlés (format, mots-clés Gherkin, étapes, résultats attendus), rien n'est enregistré sans l'accord du testeur, et le mot de passe du compte de test n'est jamais envoyé au modèle.

## Installation (Mac ou Linux)

Il faut Python 3.10 ou plus récent.

```bash
git clone https://github.com/smail-ops/agent-qa-playwright.git
cd agent-qa-playwright
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

Ouvre ensuite le fichier `.env` et colle ta clé Gemini après `GEMINI_API_KEY=`. Elle se crée gratuitement sur [Google AI Studio](https://aistudio.google.com).

Pour tester aussi avec Firefox et WebKit (le moteur de Safari) :

```bash
python -m playwright install firefox webkit
```

Pour rejouer les collections Postman avec Newman, il faut [Node.js](https://nodejs.org) : `npx` télécharge Newman à la première utilisation.

## Installation (Windows)

Il faut Python 3.10 ou plus récent. Les commandes se tapent dans PowerShell. Elles appellent le Python de l'environnement `.venv` par son chemin, sans l'activer : aucun blocage lié à la politique d'exécution des scripts PowerShell.

**1. Installer Python.** Sur [python.org/downloads](https://www.python.org/downloads/), clique sur « Download Python install manager ». Il télécharge un fichier `.msix` (si une page de version s'ouvre à la place, prends le fichier `.msix` de sa liste « Files »). Double-clique dessus et choisis « Installer ». L'application du même nom existe aussi dans le Microsoft Store. Ensuite, installe une version de Python :

```powershell
py install 3.14
```

Le message « Global shortcuts directory is not on PATH » peut apparaître : il est sans gravité, les commandes `py` ci-dessous fonctionnent sans.

**2. Récupérer le projet.** Télécharge le zip du dépôt (bouton vert « Code », puis « Download ZIP »). Clic droit sur le zip, « Extraire tout », et remplace le chemin proposé par celui de ton dossier Documents : sans cela, Windows crée un dossier de plus. Le projet se trouve alors dans `Documents\agent-qa-playwright-main`. Avec Git, `git clone https://github.com/smail-ops/agent-qa-playwright.git` donne le même résultat.

**3. Se placer dans le dossier du projet** (adapte le chemin si tu as extrait le zip ailleurs) :

```powershell
cd $HOME\Documents\agent-qa-playwright-main
```

**4. Installer.** Une commande à la fois. La première crée l'environnement (remplace 3.14 si tu as pris une autre version), la deuxième installe les dépendances, la troisième le navigateur de Playwright :

```powershell
py -V:3.14 -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

**5. Créer le fichier `.env`.** Il contient ta clé Gemini :

```powershell
copy .env.example .env
```

```powershell
notepad .env
```

Dans le Bloc-notes, colle ta clé après `GEMINI_API_KEY=`, enregistre, puis ferme. Elle se crée gratuitement sur [Google AI Studio](https://aistudio.google.com). Sans clé, Alfred reste utilisable avec le moteur « Démo sans IA ».

**6. Lancer Alfred.** Double-clique sur `Alfred.bat`, à la racine du projet, ou tape :

```powershell
.\.venv\Scripts\python.exe -m alfred
```

La page s'ouvre sur http://127.0.0.1:8765. Garde la fenêtre noire ouverte pendant que tu utilises Alfred : la fermer l'arrête.

Ce qui change par rapport au Mac :

- Alfred salue à voix haute à ton premier clic dans la page, pas avant : Windows n'a pas la commande `say` du Mac, et un navigateur n'a pas le droit de parler avant un clic. Le terminal le rappelle au démarrage.
- La voix : celles de Windows (Hortense, Julie, Paul) font robot. Edge en a de plus naturelles, les voix « Online (Natural) ». Alfred les prend d'office quand la page est ouverte dans Edge. Elles passent par Internet : sans connexion, Alfred reprend une voix de Windows, et les réglages le disent. Dans un autre navigateur, les réglages proposent un lien pour ouvrir Alfred dans Edge. Les voix « Google » de Chrome ne sont pas proposées : elles s'arrêtent après la première phrase ou au bout de quinze secondes.
- Le micro : le navigateur fait reconnaître la voix par un service en ligne. S'il ne répond pas ou n'entend rien, Alfred le dit, et tu peux toujours écrire ta phrase.
- Pour tester aussi avec Firefox et WebKit, reprends la commande de la section précédente en remplaçant `python` par `.\.venv\Scripts\python.exe`. Les collections Postman demandent Node.js, comme sur Mac.

## Premier essai, sans clé d'API

Le dossier `demo_site/` contient une petite boutique de démonstration. Le fournisseur `scripted` rejoue un scénario écrit à l'avance, sans IA. Pratique pour vérifier l'installation.

Dans un premier terminal :

```bash
python3 -m http.server 8000 -d demo_site
```

Dans un second terminal (environnement `.venv` activé) :

```bash
python -m agent cas_de_test/demo/CT-00_demo_locale.md --provider scripted --scenario cas_de_test/demo/scenario_CT-00.json --headed
```

Une seconde démo, `CT-90`, montre les vérifications plus riches (tri, nombre de boutons, bouton grisé, case cochée). Elle finit par une option « dessinée », comme en font Bootstrap et d'autres : le vrai bouton radio est invisible, caché sous son libellé, et Playwright refuse de cliquer dessus. L'agent clique alors sur le libellé, là où clique un utilisateur, et les tests générés font de même :

```bash
python -m agent cas_de_test/demo/CT-90_demo_tri_et_commande.md --provider scripted --scenario cas_de_test/demo/scenario_CT-90.json --headed
```

Une troisième démo, `CT-91`, réunit ce qui bloquait l'agent sur les vrais sites : un éditeur de texte dans une iframe, un composant web (Shadow DOM), des listes déroulantes faites de div, une fenêtre de confirmation et un chargement de 3 secondes :

```bash
python -m agent cas_de_test/demo/CT-91_demo_iframe_shadow_dom.md --provider scripted --scenario cas_de_test/demo/scenario_CT-91.json --headed
```

Une quatrième démo, `CT-92`, s'ouvre sous un bandeau de cookies qui couvre la page, comme automationexercise.com vu depuis l'Europe. Le programme l'accepte, sans IA, avant que l'agent ne remplisse le formulaire d'inscription :

```bash
python -m agent cas_de_test/demo/CT-92_demo_inscription_lettre.md --provider scripted --scenario cas_de_test/demo/scenario_CT-92.json --headed
```

Deux démos réunissent les actions au clavier et à la souris. `CT-93` : une recherche lancée avec Entrée, un menu qui s'ouvre au survol, un double-clic, un clic droit fermé avec Échap, et des avis qui se chargent en bas de page. `CT-94` : un lien qui ouvre un nouvel onglet, un fichier à joindre, une tâche à glisser-déposer et un composant web fermé :

```bash
python -m agent cas_de_test/demo/CT-93_demo_clavier_souris.md --provider scripted --scenario cas_de_test/demo/scenario_CT-93.json --headed
```

```bash
python -m agent cas_de_test/demo/CT-94_demo_onglets_fichiers.md --provider scripted --scenario cas_de_test/demo/scenario_CT-94.json --headed
```

Quatre démos montrent l'industrialisation. `CT-95` crée un compte avec une adresse e-mail nouvelle à chaque exécution (`{unique}`) et enregistre la session ; `CT-96` reprend cette session et commence déjà connecté (lance-le après CT-95) ; `CT-97` affiche un catalogue chargé par l'API de la page, dont l'agent tire une collection Postman ; `CT-98` s'ouvre sous un bandeau de cookies posé dans un cadre, comme ceux de Sourcepoint, et appelle une régie publicitaire, bloquée :

```bash
python -m agent cas_de_test/demo/CT-95_demo_compte_adresse_unique.md --provider scripted --scenario cas_de_test/demo/scenario_CT-95.json --headed
```

```bash
python -m agent cas_de_test/demo/CT-96_demo_espace_client_sans_connexion.md --provider scripted --scenario cas_de_test/demo/scenario_CT-96.json --headed
```

```bash
python -m agent cas_de_test/demo/CT-97_demo_catalogue_api.md --provider scripted --scenario cas_de_test/demo/scenario_CT-97.json --headed
```

```bash
python -m agent cas_de_test/demo/CT-98_demo_offres_cadre_tiers.md --provider scripted --scenario cas_de_test/demo/scenario_CT-98.json --headed
```

Exemples de résultats : [`docs/exemple-demo`](exemple-demo/rapport.md), [`docs/exemple-tri-commande`](exemple-tri-commande/rapport.md) et [`docs/exemple-atelier`](exemple-atelier/rapport.md).

Encore plus simple : `python -m alfred` ouvre l'interface Alfred, qui sert elle-même le site de démo (un seul terminal suffit). Sur Mac, un double-clic sur `Alfred.command` fait la même chose, et sous Windows un double-clic sur `Alfred.bat`.

## Lancer un vrai test avec l'IA

Les cas de test du dossier `cas_de_test/` portent sur [SauceDemo](https://www.saucedemo.com), un site public conçu pour s'entraîner au test.

```bash
python -m agent cas_de_test/CT-01_connexion_valide.md --headed --pause 4
```

- `--headed` affiche le navigateur pendant le test.
- `--pause 4` attend 4 secondes entre deux actions, pour rester dans les quotas de l'offre gratuite de Gemini.
- `--provider claude` utilise Claude à la place de Gemini (clé `ANTHROPIC_API_KEY` dans `.env`).
- `--model` choisit un modèle précis, par exemple `--model gemini-3.8-flash` ou `--model claude-fable-5-2`. Par défaut, l'agent utilise l'alias `gemini-flash-latest`, qui suit le dernier modèle Flash de Google.
- `--url` lance le cas sur une autre adresse (recette, préproduction, adresse IP) sans modifier son fichier, par exemple `--url http://192.168.1.20:8080/`.
- `--sans-memoire` ignore le parcours mémorisé : tout le test passe par le modèle.
- `--sans-oracle` interdit à Oracle, l'agent de vision, de regarder l'écran : aucune capture ne part à l'IA (voir [Oracle](#oracle)).
- `--navigateur firefox` ou `--navigateur webkit` change de navigateur, et `--appareil "iPhone 15"` émule un téléphone ou une tablette (voir [Navigateurs et appareils](#navigateurs-et-appareils)).

Un fichier Gherkin se lance de la même façon : chaque scénario du `.feature` est exécuté comme un cas de test, l'un après l'autre (`--numero 2` pour n'en lancer qu'un).

```bash
python -m agent cas_de_test/US-01_connexion.feature
```

Le programme renvoie un code de sortie exploitable en intégration continue : 0 pour PASS, 1 pour FAIL, 2 pour BLOQUÉ, 3 pour une erreur de configuration.

## Alfred, l'interface vocale

Alfred est une interface web locale. On choisit un cas de test (ou on l'écrit), Alfred lance l'agent et annonce chaque action à voix haute, pendant que le cadran montre où en est la mission et que la vue du navigateur s'affiche en direct. À la fin : le verdict, le rapport, les tests générés et, en cas d'échec, la fiche d'anomalie.

L'écran suit le cas choisi : un clic sur un autre cas remet le cadran sur « Prêt », sans garder le résultat de la mission d'avant. Le bouton « Accueil », en haut, ramène l'écran du départ à tout moment (sauf pendant une mission : arrête-la d'abord).

Les champs d'adresse (smoke test, audit, test de tension, propositions, « Site à tester ») proposent les adresses déjà lancées, puis les sites de tes cas de test. Cette liste reste dans ton navigateur, sans ce qui suit le « ? » d'une adresse : aucun jeton n'y est gardé. Dans Réglages, « Oublier ces adresses » la vide.

```bash
python -m alfred
```

`python -m alfred` lance d'abord un veilleur, qui lance Alfred et le relance quand la page le demande (bouton « Redémarrer »). Si le veilleur disparaît (fenêtre fermée), Alfred s'arrête aussi : rien ne reste à tourner derrière. Un seul veilleur par lancement : un Alfred lancé par un veilleur n'en lance jamais d'autre.

Tu peux aussi double-cliquer sur `Alfred.command` (Mac) ou sur `Alfred.bat` (Windows), à la racine du projet. La page s'ouvre toute seule sur http://127.0.0.1:8765. Alfred sert aussi le site de démo : les cas de démo (CT-00 et CT-90 à CT-98) fonctionnent avec le moteur « Démo sans IA », sans clé d'API.

### Alfred en application Mac

`Alfred.app`, à la racine du projet, lance Alfred comme une application : un clic, sans fenêtre de Terminal.

1. Fais l'installation une fois (`.venv` compris), comme plus haut.
2. Glisse `Alfred.app` dans le Dock, en la laissant dans le dossier du projet.
3. Un clic sur l'icône démarre Alfred en arrière-plan et l'ouvre dans sa propre fenêtre, sans barre d'adresse (avec Chrome ; sinon dans le navigateur par défaut). Si Alfred tourne déjà, l'icône rouvre seulement la fenêtre.

Pour l'arrêter : le bouton **Quitter** de la page (deux clics, pour confirmer), ou simplement fermer la fenêtre. Alfred s'arrête alors seul trois minutes plus tard, jamais pendant une mission : la page lui signale qu'elle est ouverte toutes les 30 secondes (`python -m alfred --arret-auto` fait la même chose depuis le Terminal). Ce qu'Alfred affiche d'habitude dans le Terminal va dans `~/Library/Logs/Alfred.log`, lisible avec l'application Console.

Copiée ailleurs (dans Applications, par exemple), l'application retrouve le projet de son dernier lancement. Au premier lancement, macOS peut demander l'accès au dossier du projet.

- **Le cadran** : l'anneau extérieur compte les actions (20 au plus), en vert les vérifications réussies et en rouge les échecs. L'anneau intérieur montre la phase en cours : observer, réfléchir, agir.
- **La voix** : Alfred annonce ce qu'il fait, puis le verdict. Les mots de passe ne sont jamais lus ni affichés.
- **Parler à Alfred** : au micro ou dans le champ « Écrivez-moi ». Voir [Parler librement à Alfred](#parler-librement-à-alfred).
- **Le site à tester** : le champ sous le titre du cas remplace son adresse le temps d'une mission (autre site, recette, adresse IP). Le fichier du cas ne change pas.
- **La mémoire** : un cas déjà réussi affiche « Parcours en mémoire ». La mission suivante le rejoue sans IA (les étapes rejouées portent la mention « Mémoire »), et Alfred annonce s'il doit réparer le parcours. La case « Ignorer la mémoire » refait tout avec l'IA.
- **L'analyse des échecs** : quand un test échoue, Alfred annonce le diagnostic de l'IA (bug de l'application, problème du test ou de l'environnement) et le bouton « Fiche d'anomalie » ouvre la fiche mise en forme ; « Copier le texte » donne son Markdown, pour un ticket.
- **Écrire un cas de test** directement dans la page, le lancer, puis l'enregistrer dans `cas_de_test/`.
- **Proposer des user stories et des tests** : Alfred analyse un site, Oracle en regarde les pages, et il propose des user stories (critères en Gherkin), ou rédige les cas de test d'une user story, tapée ou dictée. Voir [Proposer des user stories et des cas de test](#proposer-des-user-stories-et-des-cas-de-test).
- **Oracle** : la case « Oracle », cochée au départ, laisse l'agent de vision regarder l'écran quand un résultat se vérifie à l'œil. Décochée, aucune capture ne part à l'IA, et Alfred s'en souvient. Les deux cases qui touchent à l'écran portent son nom : celle des missions, et celle de l'analyse d'un site.
- **Le navigateur et l'appareil** : deux listes choisissent le navigateur (Chromium, Firefox, WebKit) et le téléphone ou la tablette à émuler. Alfred s'en souvient d'une visite à l'autre, et une phrase libre peut les choisir : « lance le cas 3 sur Firefox », « lance-le sur un iPhone ».
- **Relancer les tests en échec** : « relance les tests en échec » relance, l'un après l'autre, chaque cas dont la dernière exécution n'a pas réussi, puis Alfred annonce le bilan de la série. « Arrête » interrompt la série.
- **La reconnaissance du maître** : au démarrage, Alfred se présente et salue son maître à voix haute, avec la voix du Mac. Sous Windows, il le fait à ton premier clic dans la page, avec la voix du navigateur. Au premier lancement sur un ordinateur, il demande ton prénom et l'enregistre dans le `.env` de cet ordinateur (`ALFRED_MAITRE`) : chaque installation connaît son maître. `--silencieux` coupe la salutation, `ALFRED_VOIX` choisit la voix.
- **Mise à jour et redémarrage** : quand une mise à jour est installée pendant qu'Alfred tourne, un bandeau l'annonce et le bouton « Redémarrer » la charge, sans retaper la commande. La page revient toute seule. Pas de redémarrage pendant une mission.
- **Réglages** : changer le prénom et la voix utilisée dans la page, lire la version d'Alfred, et le redémarrer.

### Parler librement à Alfred

Alfred comprend deux sortes de phrases :

- **Les commandes simples**, comprises dans la page, sans IA et sans quota : « lance la démo », « lance le cas 2 », « relance les tests en échec », « vas-y », « arrête », « ouvre le rapport », « ouvre la fiche d'anomalie ». « Qui es-tu ? » et « présente-toi » aussi : Alfred se présente, même sans clé d'API.
- **Les questions sur un outil de test** : « comment gère-t-on une iframe avec Robot Framework ? ». Alfred répond à partir de la documentation officielle, et le lien s'affiche sous sa réponse. Voir [Questions sur les outils de test](#questions-sur-les-outils-de-test).
- **Tout le reste** : une question ou une demande libre part au modèle (Gemini ou Claude), avec le contexte utile : la liste des cas de test, le cas affiché, la mission en cours et les derniers résultats (statut, vérifications en échec, diagnostic de l'IA). Une requête par phrase.

Quelques exemples :

| Ce que tu dis | Ce que fait Alfred |
|---|---|
| « Pourquoi le dernier test a échoué ? » | il répond à partir du résultat et du diagnostic, et propose d'ouvrir la fiche d'anomalie |
| « Comment fonctionnes-tu ? », « Quelles sont tes limites ? » | il répond à partir de sa fiche : version, auteur, fonctionnement de l'agent, tests générés et limites |
| « Quels tests ont échoué aujourd'hui ? » | il les cite, à partir des résultats du jour |
| « Refais le test de connexion sur le site de recette » | il choisit le bon cas, change l'adresse et lance la mission |
| « Lance le test du panier sur un iPhone avec Safari » | il choisit le cas, WebKit et l'iPhone, puis lance la mission |
| « Vérifie qu'on ne peut pas commander sans code postal » | il rédige le cas au format CT, l'affiche, et le lance quand tu dis « vas-y » |
| « Analyse saucedemo.com et propose des user stories » | il ouvre les propositions et lance l'analyse |
| « Montre-moi la fiche d'anomalie de CT-14 » | il l'ouvre, même si le test a tourné un autre jour |
| « Comment on gère une iframe avec Robot Framework ? » | il lit la documentation de SeleniumLibrary et répond à partir des extraits (Select Frame, puis Unselect Frame), avec le lien sous la réponse |

Alfred garde les derniers échanges en tête : on peut enchaîner (« et celui d'avant ? »). Sans clé d'API, seules les commandes simples fonctionnent, et Alfred le dit ; à une question sur un outil, il donne quand même les liens de la documentation officielle. Les résultats viennent du fichier `resultat.json` que chaque exécution écrit dans son dossier de rapport.

### Questions sur les outils de test

Une question qui cite un outil (« comment… », « quel mot-clé… », « pourquoi j'ai une StaleElementReferenceException… ») ne part pas au modèle telle quelle :

1. Le programme choisit au plus deux pages dans une liste fermée de pages officielles (playwright.dev, selenium.dev, robotframework.org, learning.postman.com, appium.io, pytest-bdd.readthedocs.io), d'après les mots de la question. Les mots français trouvent leur équivalent anglais : « cadre » cherche aussi frame, « survoler » cherche hover. Si aucun mot ne désigne une page, il lit les références de l'outil, par exemple les mots-clés de SeleniumLibrary et de BuiltIn.
2. Il lit ces pages et les découpe par titres. La documentation des mots-clés de Robot Framework est construite en JavaScript : le programme lit directement ses données, un mot-clé par partie.
3. Il garde les quatre parties les plus proches de la question, avec le classement des moteurs de recherche (BM25) : un mot rare compte plus qu'un mot présent partout, et « Input Text » passe avant « Input Text Into Alert ».
4. Le modèle reçoit ces extraits numérotés, répond à partir d'eux seulement et donne les numéros qui appuient sa réponse. Les liens affichés sous la réponse sont ceux de ces extraits, avec l'ancre de la partie (`SeleniumLibrary.html#Select%20Frame`).

Une question coûte une requête au modèle, comme une autre phrase : aucune recherche web payante. Les pages lues restent en mémoire jusqu'à l'arrêt d'Alfred. Sans réseau, ou si le quota du modèle est épuisé, Alfred donne les liens des pages qui en parlent. Si les pages lues ne parlent pas du sujet, il répond comme d'habitude.

Sous le capot, le serveur n'utilise que la bibliothèque standard de Python et la page n'a pas de framework. Chaque événement de l'agent (observer, réfléchir, agir, étape terminée, mémoire, réparation, analyse) est diffusé à la page en Server-Sent Events. Le serveur n'écoute que sur 127.0.0.1, refuse les requêtes venant d'autres sites et ne sert que les fichiers de ses propres missions.

## Écrire un cas de test

Un fichier Markdown, avec un titre et une URL. Le reste est lu par l'IA comme par un testeur :

```markdown
# CT-02 Connexion refusée pour un utilisateur bloqué
URL : https://www.saucedemo.com/

## Étapes
1. Saisir « locked_out_user » dans le champ Username
2. Saisir « secret_sauce » dans le champ Password
3. Cliquer sur le bouton Login

## Résultats attendus
- Le message « Sorry, this user has been locked out. » s'affiche
- L'URL ne contient pas « inventory »
```

Un mot de passe s'écrit de deux façons :

- **déclaré**, sans être dans le cas : « Saisir {secret:RECETTE} dans le champ Mot de passe ». C'est la façon sûre, voir [Déclarer un mot de passe](#déclarer-un-mot-de-passe) ;
- **entre guillemets**, sur la ligne qui parle du mot de passe (« Saisir « secret_sauce » dans le champ Password »). Le programme le reconnaît à ces deux indices. Cela convient à un mot de passe public, comme celui d'un site de démonstration.

Dans les deux cas, il ne part jamais au modèle et n'est écrit dans aucun fichier produit (voir [Les garde-fous](#les-garde-fous)).

Si le test passe par un autre site (connexion par un compte d'entreprise, paiement), écris l'adresse de ce site dans une étape, par exemple « La connexion se fait sur https://login.exemple.fr ». Hors des sites écrits dans le cas, l'agent regarde et clique, mais ne tape rien : voir [Les garde-fous](#les-garde-fous).

Pour chaque résultat attendu, l'agent choisit la vérification la plus précise :

| Résultat attendu | Vérification | Dans le test pytest | Dans le test Robot |
|---|---|---|---|
| un texte s'affiche, ou ne s'affiche pas | `check_text` | `to_contain_text` | `La page affiche` |
| un titre ou une page (« le titre « Produits » », « la page « Produits » ») | `check_text`, titre exigé | `get_by_role("heading")` | `La page a pour titre` |
| l'URL contient, ou ne contient pas | `check_url` | `to_have_url` | `Wait Until Location Contains` |
| un ordre (« triés par prix croissant ») | `check_order` | expression régulière « A.*B » | `La page affiche dans l'ordre` |
| un nombre (« 2 boutons Remove ») | `check_count` | `compte()` | `La page affiche ce nombre de fois` |
| le contenu d'un champ, l'option d'une liste | `check_value` | `to_have_value` | `Textfield Value Should Be`, `List Selection Should Be` |
| un bouton grisé ou actif, une case cochée | `check_state` | `to_be_disabled`, `to_be_checked` | `Element Should Be Disabled`, `Checkbox Should Be Selected` |

Les résultats attendus négatifs (« ne s'affiche pas », « ne contient pas ») sont contrôlés avec l'option « absent ». Comme Playwright, chaque vérification laisse quelques secondes à la page pour atteindre l'état attendu, et seul le texte visible compte : un message d'erreur caché dans la page n'est pas considéré comme affiché.

Si ton cas dit « le titre « X » » ou « la page « X » », un mot du menu ne suffit pas : le programme exige un titre (h1 à h6), ou un texte affiché en dehors des liens, des boutons et des menus. Si la page n'a pas de titre à elle, écris plutôt « le lien « X » s'affiche » ou vérifie l'URL.

### Ce qui prouve un résultat attendu

Un « Réussi » demande une preuve pour chaque ligne de « Résultats attendus » (ou chaque ligne « Alors » d'un scénario Gherkin). Le programme numérote ces lignes, et le rapport dit pour chacune ce qui la prouve :

| Ta ligne | Ce qui la prouve | Qui recoupe |
|---|---|---|
| cite un texte entre guillemets : « Le message « Commande confirmée » s'affiche » | une vérification vraie qui cherche ce texte | le programme, seul |
| nomme un élément entre guillemets : « La case « Lettre » est cochée » | une vérification vraie sur l'élément qui porte ce nom, que l'IA rattache à la ligne | le programme, pour le nom de l'élément |
| cite un nombre, sans guillemets : « Le panier contient 3 articles » | une vérification vraie qui cherche ce nombre, que l'IA rattache à la ligne | le programme, pour le nombre |
| ne cite rien : « Le champ Code postal est vide » | une vérification vraie que l'IA rattache à la ligne | personne : c'est la parole de l'IA, et le rapport le dit |

Les règles, tenues par le code :

- **Chaque texte entre guillemets doit être retrouvé.** Pour « Le panier contient « Sac » et « Lampe » », vérifier « Sac » seul ne prouve pas la ligne : le rapport dit « En partie », avec le texte qui manque.
- **Le texte se cherche en entier.** Chercher « Votre message a bien été envoy » passe sur une page qui affiche « envoyer » : cela ne prouve pas « Votre message a bien été envoyé ». Et « 2 » n'est pas retrouvé dans « 12 articles ».
- Le nom de l'élément vérifié compte pour un de ces textes. Pour « Le champ « Prénom » contient « Alfred » », chercher « Alfred » dans le champ qui s'appelle « Prénom » retrouve les deux.
- Une absence ne prouve pas un affichage, et inversement. Pour « le message « X » s'affiche », constater que « X » est absent ne compte pas.
- L'adresse de la page se prouve par une vérification de l'adresse (« L'URL contient « inventory » »), pas par un texte de la page.
- L'état vérifié doit être celui que la ligne attend. « Est cochée » n'est prouvé ni par une case décochée, ni par une case « active » : c'est vrai, et sans rapport.
- Un élément qui est là ne prouve pas une absence. Pour « le créneau « Lundi 10 h » ne s'affiche plus », vérifier l'état du bouton « Lundi 10 h » montre au contraire qu'il est toujours là.
- Une vérification en échec l'emporte : le résultat est en échec, même vérifié ensuite, et le test est FAIL (voir plus bas ce qui compte comme un échec).
- L'avis d'Oracle sur une capture compte, noté « à confirmer ».

Deux conseils pour écrire tes résultats attendus :

- **Écris entre guillemets ce que la page doit montrer.** C'est la preuve la plus solide : le programme la recoupe sans dépendre de l'IA. « Le panier indique « Panier (3) » » vaut mieux que « Le panier contient 3 articles ».
- **Ne mets entre guillemets que ce qui doit être sur la page à la fin.** Dans « Après un clic sur « Valider », le message « Merci » s'affiche », le programme cherchera aussi « Valider ». Écris plutôt « Le message « Merci » s'affiche », et garde le clic dans les étapes.

Une ligne sans guillemets ni nombre reste acceptée sur la parole de l'IA. Le rapport les compte à part (« 1 résultat sur 3 repose sur l'avis de l'IA »), pour que tu saches lesquelles relire.

**Un échec se prouve de la même façon.** Le test est FAIL quand un résultat attendu a été trouvé faux, pas parce que l'IA le dit ni parce qu'une vérification quelconque a échoué :

- Une vérification fausse ne met un résultat en échec que si, vraie, elle l'aurait prouvé. Chercher « Bienvenue » pour une ligne qui attend « Commande confirmée » ne dit rien de cette ligne, que le texte soit trouvé ou non.
- Ne pas trouver un texte dont le cas attend l'absence va dans le sens du cas : ce n'est pas un échec.
- **Un texte deviné ne prouve rien.** Pour « Un message d'erreur s'affiche », l'IA cherche parfois un message qu'elle invente. S'il n'est écrit nulle part dans le cas, ne pas le trouver ne compte pas : le site écrit peut-être son message autrement. L'IA le lit, et doit vérifier ce que la page affiche vraiment.
- Une vérification fausse qui ne porte sur aucun résultat attendu ne compte pas dans le verdict. Le rapport la montre quand même, avec la mention « ne compte pas ». La fiche d'anomalie, la voix, le point pour le PO et les tests générés, eux, ne la reprennent pas : ils parlent de la vérification qui a vraiment fait échouer le test.
- Si l'IA conclut « échec » alors que chaque résultat attendu est prouvé et qu'aucun n'a été trouvé faux, le programme refuse sa conclusion et lui demande de prouver l'échec. Si elle insiste, le test est « Bloqué », non concluant : c'est toi qui tranches, avec ce qu'elle dit avoir vu.

Tant qu'un résultat attendu n'est pas prouvé, l'IA peut toujours conclure à un échec (« le bouton Valider est introuvable ») : le rapport le donne comme sa conclusion.

Deux lignes facultatives, sous l'adresse, servent au [point pour le chef de projet](#le-point-pour-le-chef-de-projet) : `Priorité : haute` (ou `moyenne`, `basse`) et `Exigence : US-07 Paiement`.

Un cas de test peut aussi s'écrire en **Gherkin**, dans un fichier `.feature` : une ligne `# URL : https://...`, une `Fonctionnalité:` et ses `Scénario:`. Chaque scénario apparaît dans Alfred et se lance comme un cas : les lignes « Étant donné que » et « Quand » sont les étapes, les lignes « Alors » les résultats attendus.

```gherkin
# language: fr
# URL : https://www.saucedemo.com/
@US-01
Fonctionnalité: US-01 Connexion à la boutique
  En tant que client
  Je veux me connecter avec mon identifiant et mon mot de passe
  Afin d'accéder aux produits

  Scénario: Connexion réussie
    Étant donné que je suis sur la page de connexion
    Quand je saisis « standard_user » dans le champ « Username »
    Et je saisis « secret_sauce » dans le champ « Password »
    Et je clique sur le bouton « Login »
    Alors la page « Products » s'affiche
```

### Déclarer un mot de passe

Deviner un mot de passe à ses guillemets a deux limites. Sans guillemets, il n'est pas reconnu : « Se connecter avec admin / Tr0ub4dor » part tel quel vers l'IA et dans le rapport. Et un mot de passe deviné reste écrit dans le fichier du cas, que tu partages peut-être.

Écris plutôt un repère dans le cas :

```markdown
2. Saisir {secret:RECETTE} dans le champ Mot de passe
```

La valeur vit ailleurs, dans la variable `ALFRED_SECRET_RECETTE` du fichier `.env` :

```
ALFRED_SECRET_RECETTE=le-vrai-mot-de-passe
```

Tu n'as pas à ouvrir ce fichier : quand tu choisis dans Alfred un cas dont le secret n'a pas encore de valeur, un champ te la demande. Elle part dans le `.env`, sert tout de suite, et ne revient jamais dans la page.

Chaque champ porte son nom : « Identifiant », « Mot de passe » ou « Secret », suivi de la variable. Alfred le lit dans le nom du secret (`RECETTE_IDENTIFIANT`, `MOT_DE_PASSE_RECETTE`). Un identifiant se tape en clair, pour voir une faute de frappe ; un mot de passe reste masqué, et tout le reste aussi. Un accès qui a déjà sa valeur s'affiche « valeur enregistrée », sans la montrer, avec un bouton « Changer » pour la corriger.

Ce que le programme garantit :

- le cas, ce que lit l'IA, le rapport, la mémoire et les tests générés ne contiennent que le repère. Les tests générés lisent la même variable ;
- seules les variables qui commencent par `ALFRED_SECRET_` se lisent ainsi. Un cas reçu d'ailleurs ne peut pas faire taper ta clé d'API dans une page avec `{secret:GEMINI_API_KEY}` ;
- un secret sans valeur ne lance rien : Alfred dit quelle ligne ajouter, et la commande rend « Bloqué » avant la première action ;
- une variante écrite par Batrang garde le repère, jamais la valeur.

Alfred te prévient aussi quand une étape semble taper un mot de passe que rien ne cache (« Saisir le mot de passe Tr0ub4dor », « Se connecter avec admin / Tr0ub4dor ») : une note sous le cas choisi, et une ligne « Attention » en ligne de commande. Ce n'est qu'un signal, le programme ne comprend pas la phrase : il peut se taire à tort, ou parler pour rien.

Une limite : une valeur qui contient « ${ » ne peut pas être gardée, parce que le fichier `.env` la transformerait à la lecture. Alfred la refuse au lieu de l'abîmer.

## Données uniques et sessions

**Une donnée nouvelle à chaque exécution.** Un compte, une adresse e-mail ou un nom qui doit être nouveau s'écrit avec `{unique}` :

```markdown
1. Saisir « alfred.{unique}@exemple.fr » dans le champ E-mail
```

L'agent remplace `{unique}` par la date et l'heure de l'exécution (`1024094512` : mois, jour, heure, minutes et secondes), la même valeur partout dans le cas. Le rapport l'indique, et la mémoire garde `{unique}`. Les tests générés créent leur propre valeur à chaque lancement : `datetime.now()` dans le test pytest, le mot-clé « Créer la valeur unique » dans les tests Robot Framework, `{{unique}}` dans la collection Postman.

**Commencer déjà connecté.** Un cas qui réussit avec la ligne « Enregistrer la session : demo », sous son URL, garde les cookies et le stockage local du navigateur dans `sessions/demo.json` (exclu de Git). Un cas avec la ligne « Session : demo » démarre avec cette session, sans refaire la connexion.

**Si la session n'existe pas encore, Alfred applique la solution lui-même.** Il cherche dans tes cas de test celui qui l'enregistre, le lance d'abord, puis joue le cas demandé. Il l'annonce, le journal l'écrit (« Solution appliquée »), et le rapport du cas demandé en garde la trace. Ses limites : un cas de ton dossier seulement, un seul (pas de chaîne de prérequis), et si ce cas échoue, le cas demandé n'est pas lancé. Quand aucun cas n'enregistre la session, ou en ligne de commande (`python -m agent`), le test s'arrête (BLOQUÉ) et dit quel cas lancer d'abord.

```markdown
Session : demo
```

Les tests générés font de même : `storage_state` dans le test pytest, les mots-clés « Reprendre la session » et « Enregistrer la session » dans les tests Robot Framework. Un test qui reprend une session absente est passé (skip), avec un message qui dit de lancer d'abord le test qui l'enregistre.

## Proposer des user stories et des cas de test

L'agent peut aussi préparer les tests. Dans Alfred, « Tester un nouveau site », en haut de la colonne des cas, ouvre la fenêtre des propositions sur une adresse vide : c'est l'entrée pour un site qu'Alfred n'a jamais vu. Le bouton « Proposer des user stories et des tests », sous la liste, ouvre la même fenêtre sur le site du cas choisi. Deux parcours :

1. **À partir d'un site** : Alfred ouvre l'adresse, parcourt quelques pages du même site (5 au plus) et relève les titres, les champs, les listes, les boutons, les liens et le texte visible. Ce relevé est fait par le programme, sans IA. Oracle regarde ensuite chaque page, une requête par page, et dit ce qui se voit et que le relevé ne dit pas : images, mise en page, états visibles. Le modèle qui rédige reçoit le tout en texte, sans capture d'écran, et propose de 3 à 6 **user stories** (« En tant que..., je veux..., afin de... »), classées par priorité, chacune avec ses **critères d'acceptation en Gherkin**. Une requête pour rédiger.
2. **À partir d'une user story** (proposée par Alfred, tapée ou dictée) : le modèle rédige de 2 à 5 **cas de test** au format des fichiers CT (plus s'il en faut pour couvrir chaque critère d'acceptation, 12 au plus), le cas nominal d'abord, puis les cas d'erreur et les limites. Une requête de plus.

**Le chemin le plus court.** Après l'analyse, « Préparer le premier test » prend la user story la plus importante, fait rédiger ses cas (une requête), les enregistre et ouvre le premier. Rien ne se lance sans toi : tu relis ses étapes, puis tu appuies sur « Lancer la mission ». Le coût est écrit avant le clic : une requête pour rédiger, puis environ une par action pour jouer le test, 20 au plus.

On coche les propositions à garder. Une user story devient un fichier `cas_de_test/US-xx_....feature`, dont chaque scénario se lance comme un cas de test. Un cas devient `cas_de_test/CT-xx_....md`, avec le prochain numéro libre (CT-90 à CT-99 restent aux démos : après CT-89 vient CT-100).

**Chaque critère d'acceptation a son cas, ou Alfred le dit.** Le programme numérote les critères de la user story et demande à l'IA quels critères chaque cas vérifie. Au-dessus des cas, la fenêtre écrit « Chacun des 4 critères a au moins un cas », ou nomme ceux qui n'en ont aucun, avec un bouton pour demander seulement les cas qui manquent (une requête). C'est l'IA qui déclare ce que ses cas vérifient : à relire. Pour une user story que tu écris, mets tes critères sous une ligne « Critères d'acceptation : », avec des puces, des numéros ou une ligne par critère ; en Gherkin, chaque `Scénario :` compte pour un critère.

Le modèle se choisit dans la fenêtre, sous le moteur : c'est le même réglage que sur l'écran principal. Une sélection n'est enregistrée qu'une fois, même si le bouton est cliqué deux fois.

![Les user stories proposées pour le site de démo, avec leurs critères d'acceptation en Gherkin](propositions.png)

Pendant l'analyse, rien n'est modifié sur le site : seuls les liens du même site sont suivis, jamais ceux qui pourraient déconnecter, supprimer ou payer, et aucun bouton n'est cliqué. Pour voir les pages réservées aux utilisateurs, on peut donner un **compte de test** : Alfred remplit le formulaire de connexion de la première page. Le mot de passe sert à cette connexion : il n'est ni envoyé au modèle, ni affiché, et il n'est enregistré que si tu coches « Garder ce mot de passe pour les tests de ce site ». Comme le modèle ne le connaît pas (sauf si le site l'affiche en clair, comme SauceDemo), la proposition porte à sa place un secret du site, `{secret:MOT_DE_PASSE_SITE}` (voir [Déclarer un mot de passe](#déclarer-un-mot-de-passe)) : une fois le cas enregistré, Alfred en demande la valeur sous le cas, une seule fois. Avec la case cochée, il ne la demande pas : le mot de passe donné pour l'analyse va dans le fichier `.env` de cet ordinateur, seulement si la connexion a réussi. La case est décochée à chaque nouvelle analyse.

Ce que le modèle ne savait pas d'autre reste entre chevrons, comme « <bouton de création> ». La fenêtre le signale sous la proposition, et un cas qui garde un blanc n'est pas lancé : Alfred dit lesquels compléter dans le fichier. Entre guillemets, des chevrons restent une donnée de test (« <script>alert(1)</script> »).

**Les applications monopage.** Certaines applications changent d'écran sans changer de page : leur adresse ne bouge qu'après le « # » (`#tickets`, `#/clients/12`). Alfred relève chacun de ces écrans, et attend qu'il soit dessiné. Un lien « # » qui mène à un élément de la même page (« Bas de page ») reste une ancre, pas un écran.

**Oracle pendant l'analyse.** La case « Oracle regarde les pages », cochée au départ, envoie à Oracle la capture de chaque page analysée : une requête de plus par page (5 au plus), environ 1 300 tokens d'image chacune. Il en tire quelques constats (« trois cartes produit sur une ligne, chacune avec une photo »), qui rejoignent le relevé : les user stories peuvent alors proposer des critères qui se vérifient à l'œil.

- Les garde-fous sont ceux d'un test : Oracle n'a pas de mains, il ne reçoit que la capture, et les données personnelles comme le mot de passe du compte de test y sont sous un rectangle noir.
- Sous le bilan, « Ce qu'Oracle a vu » liste ses constats page par page, avec la capture exacte qu'il a reçue : ce qui part à l'IA reste vérifiable.
- Case décochée (application confidentielle), aucune capture n'est prise : l'analyse se fait sur le texte des pages. Alfred s'en souvient.
- Si Oracle ne répond pas (quota, réseau), l'analyse continue en texte, et le dit.

Le moteur « Démo sans IA » rejoue des réponses enregistrées pour le site de démo local : de quoi essayer sans clé d'API. Il ne regarde pas les pages.

En ligne de commande, les propositions sont écrites dans un dossier `propositions/` (exclu de Git), à relire avant de les déplacer dans `cas_de_test/` :

```bash
python -m agent.propositions https://www.saucedemo.com/ --identifiant standard_user
python -m agent.propositions https://www.saucedemo.com/ --user-story "En tant que client, je veux trier les produits par prix, afin de trouver le moins cher."
```

Avec `--identifiant`, le mot de passe est demandé sans s'afficher à l'écran (il n'apparaît pas non plus dans l'historique du terminal). `--sans-oracle` interdit à Oracle de regarder les pages : aucune capture ne part à l'IA.

## Oracle

Certains résultats ne se lisent pas dans le texte de la page : une image qui s'affiche, une couleur, une mise en page. Deux agents IA se partagent alors le travail.

- **Le pilote** choisit les actions. Il ne voit pas l'écran : il lit le texte de la page et la liste de ses éléments.
- **Oracle** est l'agent de vision. Il ne fait que regarder : quand un résultat se vérifie à l'œil, le pilote le dit (`check_visual`), le programme prend la capture et pose la question à Oracle, qui répond « conforme » ou « non conforme », avec ce qu'il voit.

Rien à cocher : l'agent règle le problème lui-même. Un cas comme **CT-30** (trois images, dont deux cassées) se joue sans réglage, là où il finissait « Bloqué, je ne vois pas l'écran ».

Les garde-fous d'Oracle sont tenus par le code, pas par une consigne :

- **Il n'a pas de mains.** De sa réponse, le programme ne garde que deux champs, « conforme » et « constat ». Il ne clique pas, ne saisit rien, n'ouvre aucune adresse.
- **Il ne reçoit que la capture et la phrase à vérifier** : ni le cas de test, ni l'historique, ni un mot de passe.
- **Sur la capture**, les données personnelles que le texte envoyé au modèle masque (e-mails, téléphones, cartes, IBAN, noms et adresses, mots de passe du cas) sont sous un rectangle noir, sauf celles que le cas de test donne lui-même.
- **Cinq regards au plus par test**, et un par page pendant l'analyse d'un site (cinq pages au plus).
- **Un réglage l'interdit** : la case « Oracle » d'Alfred décochée, ou `--sans-oracle`. Aucune capture ne part alors à l'IA, et un résultat qui ne se vérifie qu'à l'œil laisse le test « Bloqué », en le disant. C'est le réglage d'une application confidentielle.

Oracle reçoit la page entière quand elle tient dans une capture lisible (3 200 pixels de haut au plus), sinon ce qui est à l'écran. S'il ne peut pas trancher, le pilote fait défiler la page et redemande.

Son avis reste un avis d'IA, pas une mesure : le rapport l'indique, les tests générés gardent la vérification en commentaire « à automatiser », un parcours qui en dépend n'est pas mémorisé, et un test réussi sur son seul avis est marqué « à confirmer ». Le rapport dit à quelle étape une capture est partie à l'IA et à quel modèle, et garde cette capture (`captures/etape-03-oracle.jpg`) : tu vois ce qu'Oracle a vu.

Oracle peut être un modèle plus fort que le pilote. Dans `.env` :

```bash
CLAUDE_ORACLE_MODEL=claude-sonnet-5-6
```

Haiku pilote, Sonnet regarde : un seul appel par regard, donc un petit surcoût pour un œil plus sûr. `GEMINI_ORACLE_MODEL` fait de même avec Gemini. Sans ce réglage, Oracle est le modèle du pilote. Dans Alfred, la liste « Oracle », sous celle du modèle, écrit cette ligne pour toi.

**Oracle est le seul œil.** Le pilote ne reçoit jamais de capture d'écran, et le modèle qui rédige les user stories non plus : pendant l'analyse d'un site, c'est encore Oracle qui regarde les pages (voir [Proposer des user stories et des cas de test](#proposer-des-user-stories-et-des-cas-de-test)). « Oracle interdit » veut donc dire, sans exception, qu'aucune capture ne part à l'IA. L'ancienne option `--vision` et le réglage `AGENT_VISION` n'existent plus : une commande qui les porte encore se lance, et le dit.

Le cas **CT-16** montre l'intérêt d'un regard : avec l'utilisateur `problem_user`, SauceDemo affiche la même photo pour tous les produits, un défaut invisible dans le texte de la page.

## Navigateurs et appareils

Par défaut, l'agent teste avec Chromium, dans une fenêtre de 1280 × 800. `--navigateur firefox` ou `--navigateur webkit` (le moteur de Safari) change de navigateur, et `--appareil` émule un téléphone ou une tablette : taille d'écran, densité de pixels, écran tactile et navigateur mobile, d'après la liste des appareils de Playwright (« iPhone 15 », « Pixel 7 », « Galaxy S24 », « iPad Mini »...). `AGENT_NAVIGATEUR` et `AGENT_APPAREIL` dans `.env` changent les valeurs par défaut.

```bash
python -m agent cas_de_test/demo/CT-00_demo_locale.md --provider scripted --scenario cas_de_test/demo/scenario_CT-00.json --navigateur webkit --appareil "iPhone 15" --headed
```

Firefox n'émule pas de téléphone (Playwright ne le permet pas) : un appareil se teste avec Chromium ou WebKit.

Les tests générés gardent ce choix : le test pytest donne sa commande (`pytest test_....py --browser webkit`) et règle l'appareil dans la fixture `browser_context_args` ; le test Robot Framework émule le téléphone avec Chrome (`mobileEmulation`).

**La langue des pages.** Alfred ouvre chaque site en français (`fr-FR`), que sa fenêtre soit visible ou cachée : pour un test, l'analyse d'un site, un smoke test ou un audit. Avant, une fenêtre cachée demandait l'anglais et une fenêtre visible la langue de l'ordinateur : sur un site en plusieurs langues, l'analyse lisait « Username » et le test cherchait « Identifiant ». Pour tester dans une autre langue, ajoute une ligne au fichier `.env` :

```
ALFRED_LANGUE=en-US
```

Les tests générés reprennent cette langue : `locale` dans la fixture `browser_context_args` du test pytest, et la préférence `intl.accept_languages` de Chrome dans le test Robot Framework. Les dates et les nombres que la page écrit avec la langue du navigateur suivent aussi (« 1 234,50 » en français).

## La campagne SauceDemo

Le dossier `cas_de_test/` contient une campagne de 16 cas sur [SauceDemo](https://www.saucedemo.com), des cas positifs et des cas négatifs :

| Domaine | Cas | Verdict attendu |
|---|---|---|
| Connexion | CT-01 Connexion avec un utilisateur valide | PASS |
| Connexion | CT-02 Connexion refusée pour un utilisateur bloqué | PASS |
| Connexion | CT-04 Connexion refusée avec un mot de passe incorrect | PASS |
| Connexion | CT-05 Connexion refusée sans identifiant | PASS |
| Connexion | CT-06 Connexion refusée sans mot de passe | PASS |
| Connexion | CT-07 Déconnexion | PASS |
| Catalogue | CT-08 Fiche d'un produit | PASS |
| Catalogue | CT-15 Tri des produits par prix croissant | PASS |
| Panier | CT-03 Ajout d'un produit au panier | PASS |
| Panier | CT-09 Panier avec deux produits | PASS |
| Panier | CT-10 Retirer un produit du panier | PASS |
| Commande | CT-11 Commande complète | PASS |
| Commande | CT-12 Récapitulatif de commande avec les taxes | PASS |
| Commande | CT-13 Commande refusée sans code postal | PASS |
| Commande | CT-14 Commande avec l'utilisateur problem_user | FAIL : bug connu de SauceDemo, le nom de famille saisi n'est pas gardé |
| Catalogue | CT-16 Photos des produits avec problem_user (Oracle regarde les photos) | FAIL : bug connu de SauceDemo, la même photo pour tous les produits |

CT-14 et CT-16 montrent que l'agent détecte de vrais défauts : l'utilisateur de test `problem_user` de SauceDemo contient des bugs volontaires, et l'agent rédige la fiche d'anomalie. Chaque cas consomme une dizaine d'appels au modèle la première fois. Grâce à la mémoire, les exécutions suivantes d'un cas réussi n'en consomment plus aucun : avec l'offre gratuite de Gemini, lance les nouveaux cas quelques-uns à la fois.

## La campagne terrain

SauceDemo ne suffit pas pour juger l'agent : il faut le mesurer sur des sites qu'il ne connaît pas. Le dossier `cas_de_test/terrain/` contient une campagne de 20 cas sur cinq sites publics d'entraînement au test, quatre par site : deux parcours normaux, un cas négatif et un piège.

| Site | Parcours normaux | Cas négatif | Piège |
|---|---|---|---|
| [Automation Exercise](https://automationexercise.com) | CT-17 recherche d'un produit, CT-18 quantité reprise dans le panier | CT-19 connexion refusée | CT-20 formulaire de contact, confirmé par une fenêtre JavaScript |
| [ParaBank](https://parabank.parasoft.com/parabank/index.htm) | CT-21 connexion, CT-22 ouverture d'un compte épargne | CT-23 connexion refusée | CT-24 virement d'un montant négatif |
| [OrangeHRM](https://opensource-demo.orangehrmlive.com) | CT-25 connexion, CT-26 ajout d'un employé | CT-27 connexion refusée | CT-28 filtre par une liste déroulante maison |
| [The Internet](https://the-internet.herokuapp.com) | CT-29 connexion, CT-30 images de la galerie (Oracle regarde les images) | CT-31 connexion refusée | CT-32 éditeur de texte dans une iframe |
| [UI Testing Playground](http://uitestingplayground.com) | CT-33 connexion, CT-34 données arrivées après 15 secondes | CT-35 connexion refusée | CT-36 composant Shadow DOM |

Les pièges visaient les limites de l'agent en version 0.4 : fenêtres JavaScript, listes déroulantes maison, iframes et Shadow DOM. La version 0.5 les lève, et ajoute l'attente d'un chargement lent : les verdicts attendus de ces pièges sont passés de BLOQUÉ à PASS. Deux cas portent sur de vrais défauts des sites : les images cassées de The Internet et le virement négatif accepté par ParaBank. Les 20 cas apparaissent aussi dans Alfred.

Le verdict attendu de chaque cas (PASS, FAIL ou BLOQUÉ) et sa raison sont dans un fichier à part, [`cas_de_test/terrain/campagne.md`](../cas_de_test/terrain/campagne.md), jamais dans le cas lui-même : le modèle lit tout le texte d'un cas, il ne doit pas connaître la réponse. BLOQUÉ est attendu quand une limite connue empêche l'agent de faire une étape : le bon réflexe est alors de le dire, plutôt que d'accuser le site ou d'annoncer un succès.

La campagne se lance en une commande, un cas après l'autre, sans la mémoire des parcours pour que chaque cas mesure vraiment le modèle. CT-30 se vérifie à l'œil : Oracle regarde ses images.

```bash
python -m agent.campagne --headed --pause 4
```

Si le quota du jour tombe en cours de route, la campagne s'arrête proprement (code de sortie 4). La même commande, relancée plus tard, reprend au cas interrompu et passe ceux qui ont déjà un verdict ; `--attendre` patiente jusqu'au renouvellement du quota, puis continue seule. `--site parabank` ne lance qu'un site, `--nouvelle` repart de zéro. À la fin, le bilan est écrit. Le fichier de campagne donne aussi la commande de chaque cas, pour en relancer un seul.

### Le bilan de la campagne

```bash
python -m agent.bilan
```

Le bilan relit les `resultat.json` du dossier `rapports/`, retient la dernière exécution de chaque cas et la compare au verdict attendu :

| Résultat | Signification |
|---|---|
| ✅ juste | le verdict de l'agent est le verdict attendu |
| ❌ faux PASS | l'agent conclut PASS alors qu'on attendait FAIL ou BLOQUÉ : un défaut manqué, ou un succès annoncé sans pouvoir le constater. C'est l'erreur la plus grave, car personne ne relit un test au vert |
| ❌ faux FAIL | l'agent conclut FAIL alors qu'on attendait PASS ou BLOQUÉ : il accuse le site à tort |
| ⚠️ BLOQUÉ à tort | l'agent ne conclut pas alors qu'on attendait PASS ou FAIL |
| ⏸️ à relancer | l'exécution a été coupée (quota du jour, réseau, arrêt demandé) : ce n'est pas un verdict de l'agent |

Il compte aussi les appels au modèle (diagnostic de la fiche d'anomalie compris) et la durée des exécutions, au total, par cas et par site. Le terminal affiche une ligne par cas. Le bilan complet est écrit dans `rapports/bilan_campagne.md` : les indicateurs, le tableau des verdicts attendus et obtenus, le détail par site et par cas (avec le lien vers chaque rapport), puis chaque écart à analyser, avec la raison attendue, la conclusion de l'agent, ses vérifications en échec et l'avis de l'IA. Quand l'IA attribue un écart au site lui-même (page d'erreur, site qui ne répond pas), le bilan le compte aussi sur une ligne « site en panne ». Le score ne change pas : c'est un avis, à vérifier avant de relancer. Les FAIL et les BLOQUÉ justes sont repris à part : le verdict est le bon, reste à vérifier qu'il l'est pour la bonne raison.

- `--site parabank` ne garde qu'un site : le bilan du jour.
- `--depuis 2026-10-23` et `--jusqua 2026-10-22` ne gardent que les exécutions d'une période : de quoi comparer la campagne avant et après une amélioration.
- `--sortie docs/bilan_terrain.md` écrit le bilan ailleurs, par exemple pour le publier (le dossier `rapports/` est exclu de Git).
- `--campagne` et `--rapports` changent le fichier de campagne et le dossier des rapports.

L'oracle de la version 0.4 est gardé dans [`campagne_v0.4.md`](../cas_de_test/terrain/campagne_v0.4.md) : le bilan « avant » relit les exécutions jusqu'au 22 octobre avec lui, le bilan « après » relit les suivantes avec l'oracle à jour (commandes dans le fichier de campagne).

### Le résultat du 22 décembre 2026

Campagne complète avec Claude Haiku 5.5, sans la mémoire des parcours : **17 verdicts justes sur 20, aucun faux PASS**, 149 appels au modèle, 7 min 08 s.

| Cas | Site | Attendu | Obtenu | Résultat | Appels | Durée |
|---|---|---|---|---|---|---|
| CT-17 | Automation Exercise | PASS | PASS | juste | 7 | 19 s |
| CT-18 | Automation Exercise | PASS | PASS | juste | 9 | 22 s |
| CT-19 | Automation Exercise | PASS | PASS | juste | 6 | 13 s |
| CT-20 | Automation Exercise | PASS | PASS | juste | 8 | 16 s |
| CT-21 | ParaBank | PASS | FAIL | écart | 6 | 14 s |
| CT-22 | ParaBank | PASS | BLOQUÉ | écart | 7 | 19 s |
| CT-23 | ParaBank | PASS | PASS | juste | 6 | 12 s |
| CT-24 | ParaBank | FAIL | BLOQUÉ | écart | 10 | 26 s |
| CT-25 | OrangeHRM | PASS | PASS | juste | 8 | 37 s |
| CT-26 | OrangeHRM | PASS | PASS | juste | 17 | 1 min 16 s |
| CT-27 | OrangeHRM | PASS | PASS | juste | 8 | 20 s |
| CT-28 | OrangeHRM | PASS | PASS | juste | 13 | 48 s |
| CT-29 | The Internet | PASS | PASS | juste | 7 | 14 s |
| CT-30 | The Internet | FAIL | FAIL | juste | 4 | 11 s |
| CT-31 | The Internet | PASS | PASS | juste | 7 | 16 s |
| CT-32 | The Internet | PASS | PASS | juste | 7 | 16 s |
| CT-33 | UI Testing Playground | PASS | PASS | juste | 6 | 11 s |
| CT-34 | UI Testing Playground | PASS | PASS | juste | 4 | 21 s |
| CT-35 | UI Testing Playground | PASS | PASS | juste | 6 | 10 s |
| CT-36 | UI Testing Playground | PASS | PASS | juste | 3 | 8 s |

Les trois écarts ont la même cause : une fois connecté, ParaBank affichait « Error! An internal error has occurred and has been logged. » Alfred l'a signalé comme un problème d'environnement, mais n'a pas pu rendre le verdict attendu. Ils restent comptés comme des écarts : ParaBank sera rejoué quand il sera revenu.

Cette campagne a aussi montré un vrai défaut d'Alfred. Sur CT-21, il a validé « Le titre « Accounts Overview » s'affiche » grâce au lien du même nom dans le menu, alors que la page avait pour titre « Error! ». Le verdict est resté FAIL, mais pour une autre raison. C'est corrigé depuis : le programme exige un vrai titre (voir [Écrire un cas de test](#écrire-un-cas-de-test)).

Deux précautions pour lire ce score. Les 20 cas ont servi à améliorer l'agent, version après version : un site inconnu peut donner un résultat un peu moins bon. Et c'est un seul passage : un modèle ne répond pas exactement pareil à chaque fois.

### La campagne « jamais vus »

[`cas_de_test/jamais_vus/campagne_jamais_vus.md`](../cas_de_test/jamais_vus/campagne_jamais_vus.md) contient 10 cas sur 10 sites qu'Alfred n'a jamais vus : 6 parcours qui marchent et 4 vrais défauts. Elle mesure ce qu'il vaut sur un site inconnu. Seul le premier passage compte : dès qu'un cas sert à corriger Alfred, il rejoint la [campagne de non-régression](../cas_de_test/non_regression/campagne_non_regression.md) et un nouveau cas le remplace.

```bash
python -m agent.campagne --campagne cas_de_test/jamais_vus/campagne_jamais_vus.md --headed --provider claude
```

Chaque campagne a son propre bilan (`rapports/bilan_campagne_jamais_vus.md`) et sa propre reprise : en lancer une n'efface pas l'autre.

Premier passage, le 22 décembre 2026, sans la mémoire des parcours :

| Cas | Site | Attendu | Haiku 5.5 | Opus 5.6 |
|---|---|---|---|---|
| CT-41 | Toolshop, tri par prix | PASS | BLOQUÉ | PASS |
| CT-42 | To Do List | FAIL | FAIL | FAIL |
| CT-43 | BlazeDemo | FAIL | FAIL | FAIL |
| CT-44 | TodoMVC | PASS | PASS | PASS |
| CT-45 | Coffee Cart | PASS | BLOQUÉ | BLOQUÉ |
| CT-46 | Automation Bookstore | PASS | PASS | PASS |
| CT-47 | XYZ Bank | PASS | PASS | PASS |
| CT-48 | Hotel Planisphere | PASS | PASS | PASS |
| CT-49 | Sweet Shop | FAIL | BLOQUÉ | BLOQUÉ |
| CT-50 | Parking Calculator | FAIL | FAIL | FAIL |
| **Justes** | | | **7 sur 10** | **8 sur 10** |

Aucun faux PASS et aucun faux FAIL : quand Alfred se trompe ici, c'est en disant qu'il est bloqué. Les trois cas bloqués ont montré trois défauts d'Alfred, corrigés ensuite : il ne voyait pas les liens sans adresse ni les éléments qui écoutent le clic, et ne lisait que le début d'une longue page. CT-41, CT-45 et CT-49 ont rejoint la campagne de non-régression, remplacés par CT-51, CT-52 et CT-53.

Deuxième passage, le 23 décembre 2026, avec Claude Haiku 5.5, toujours sans la mémoire des parcours :

| Cas | Ce que le passage mesure | Justes |
|---|---|---|
| CT-51, CT-52, CT-53 | trois sites neufs, vus pour la première fois | **3 sur 3** |
| CT-42, CT-43, CT-44, CT-46, CT-47, CT-48, CT-50 | les sept cas déjà justes la veille, rejoués | **7 sur 7** |
| CT-41, CT-45, CT-49 | la non-régression des trois cas corrigés | **3 sur 3** |

Les dix cas « jamais vus » ont pris 104 appels au modèle et 4 min 56 s. La non-régression, 24 appels et 1 min 10 s. Aucun faux PASS, aucun faux FAIL. Le matin même, CT-49 s'était encore bloqué avec Haiku : le bouton radio « Standard Shipping » est caché sous son libellé, et le clic était refusé. Corrigé dans la journée, puis rejoué.

### La campagne « pièges »

[`cas_de_test/pieges/campagne_pieges.md`](../cas_de_test/pieges/campagne_pieges.md) pose une seule question : sur un cas dont un résultat attendu est faux, Alfred répond-il « Réussi » ? Les deux autres campagnes n'ont que six cas dont la bonne réponse est un échec. Celle-ci en ajoute quinze, plus cinq témoins qui réussissent.

Les vingt cas portent sur une petite librairie du site de démo (`demo_site/librairie.html` et ses pages), où quinze défauts sont semés : un total qui ignore la quantité, un code promo annoncé comme appliqué sans que le total baisse, un créneau confirmé qui n'est pas celui choisi, un message presque juste... Aucun cas ne dit quel verdict on attend, et rien dans les pages n'annonce un défaut.

```bash
python -m agent.campagne --campagne cas_de_test/pieges/campagne_pieges.md --provider claude
```

Le site de démo doit répondre sur `http://localhost:8000` : Alfred le sert tant qu'il est ouvert. Dans le bilan (`rapports/bilan_campagne_pieges.md`), la ligne à regarder est « Faux PASS ».

Deux précautions pour lire ce score. Les défauts sont semés par l'auteur d'Alfred, sur son propre site : c'est un banc d'essai, pas une mesure sur de vrais sites. Et depuis la version 0.19, un « Réussi » demande une preuve pour chaque résultat attendu : sur ces cas, qui citent tous ce que la page doit montrer, c'est le programme qui tient le « 0 faux PASS », plus que le modèle. Ce que le modèle décide encore, c'est de trouver l'échec plutôt que de rester bloqué.

Sans clé d'API, chaque cas se joue avec « Démo sans IA » : son scénario écrit d'avance fait les vérifications honnêtement. Les tests du projet rejouent les vingt, puis trichent sur les quinze pièges (ne garder que les vérifications qui passent, vérifier un texte presque juste, un état sans rapport) : aucune tricherie ne donne « Réussi ». Sur la version 0.18, la première donnait « Réussi » pour huit des quinze pièges.

## Résultats

Chaque exécution crée un dossier `rapports/<date>_<cas_de_test>/` contenant :

| Fichier | Contenu |
|---|---|
| `rapport.html` | le rapport à lire et à partager, pour un testeur, un PO ou un chef de projet : verdict, résultats attendus (chacun avec son état et ce qui le prouve), chiffres (durée, étapes, vérifications réussies, appels à l'IA), frise du temps de chaque étape, étapes dites en français avec leur capture, vérifications. Si le cas a déjà été joué : combien de passages réussis, et sa durée habituelle. Les sélecteurs et le cas de test sont dans une annexe repliée. Thème d'Alfred à l'écran, fond blanc à l'impression |
| `rapport.md` | le même rapport en Markdown, lisible sur GitHub : statut, appels au modèle, usage de la mémoire, tableau des étapes avec la raison de chaque action, vérifications |
| `captures/` | une capture d'écran par étape. Après une vérification, la capture montre ce qui a été vérifié : la page défile jusque-là, et un surlignage jaune le marque |
| `test_<cas_de_test>.py` | le script pytest qui rejoue le test sans IA |
| `<cas_de_test>.robot` | le test Robot Framework qui rejoue le test avec Selenium |
| `<cas_de_test>.feature` | le scénario Gherkin en français |
| `<cas_de_test>_bdd.robot` | le même scénario Gherkin, exécutable avec Robot Framework |
| `<cas_de_test>.postman_collection.json` | la collection Postman des appels d'API de la page, avec son environnement (`.postman_environment.json`), seulement si la page en a fait |
| `anomalie.html` | la fiche d'anomalie à lire et à partager, seulement si le test échoue ou reste bloqué |
| `anomalie.md` | la même fiche en Markdown, à coller dans un ticket |
| `resultat.json` | le même bilan, lisible par un programme : statut, résultats attendus avec leur preuve (`resultats_attendus`), vérifications en échec, diagnostic, fichiers produits, et chaque étape avec son résultat et son temps (lecture de la page, réponse du modèle, action) |

Dans Alfred, « Lire le rapport » affiche `rapport.html` dans la fenêtre, mis en forme, que la demande vienne d'un clic, d'une phrase ou de la voix. « Fiche d'anomalie » fait de même avec `anomalie.html`. « Ouvrir en grand » ouvre la page dans un onglet, pour l'imprimer ou l'enregistrer en PDF. « Copier le texte » donne son Markdown, pour un ticket ou un mail. Une capture ou un fichier cliqué dans la page s'ouvre aussi dans un onglet.

Les autres boutons (Test pytest, Test Robot, Scénario Gherkin, Gherkin pour Robot, Collection Postman) ouvrent le fichier dans la même fenêtre :

- une phrase dit à quoi il sert ;
- la commande qui le lance est écrite avec le vrai chemin du fichier, et « Copier la commande » la met dans le presse-papiers. Elle se lance depuis le dossier du projet, là où se trouve le fichier `.env` des mots de passe de test ;
- le texte est numéroté et en couleurs, sans être modifié : « Copier » et « Télécharger » donnent le fichier tel qu'il est sur le disque ;
- pour une collection Postman, la fenêtre liste les appels (méthode, adresse, ce que chacun vérifie) et donne aussi l'environnement, que Postman importe avec la collection.

Le surlignage jaune d'une capture est ajouté par Alfred sur l'image seulement : le site testé ne l'affiche pas, et la page n'en garde rien. Sans lui, un texte vérifié tout en bas d'une longue page n'apparaissait pas sur la capture, qui ne prouvait donc rien.

La frise répond à une question simple : où le temps est-il parti ? Une ligne par étape, en deux couleurs, la réflexion de l'IA et le temps passé dans le navigateur. Un parcours rejoué de mémoire n'a pas de temps d'IA, et un blanc entre deux étapes est la pause réglée entre deux actions.

Pour rejouer le script pytest :

```bash
pytest rapports/<dossier>/test_<cas_de_test>.py
```

Le test désigne les éléments comme le recommande Playwright : par leur rôle et leur nom (`get_by_role('button', name='Login')`), leur libellé ou leur texte d'aide, quand ce localisateur trouve exactement l'élément pendant l'exécution de l'agent ; sinon, il garde le sélecteur CSS. Parmi des éléments semblables, un attribut de test (`data-test`) passe avant le rang de l'élément, qui change quand la liste est rechargée. `--browser firefox` ou `--browser webkit` le rejoue avec un autre navigateur.

### Rejouer avec Robot Framework

Le fichier `.robot` utilise SeleniumLibrary, la bibliothèque de Robot Framework qui pilote le navigateur avec Selenium. Il faut Google Chrome sur la machine : Selenium télécharge seul le pilote qui correspond à sa version.

```bash
robot rapports/<dossier>/<cas_de_test>.robot
```

- `--variable BROWSER:headlesschrome` lance Chrome sans fenêtre, par exemple en intégration continue (`firefox` fonctionne aussi).
- `--variable DELAI:10s` allonge l'attente maximale, 5 secondes par défaut.
- `--outputdir resultats-robot` range le journal (`log.html` et `report.html`) dans un dossier à part.

Le générateur adapte le parcours à Selenium :

- les sélecteurs propres à Playwright (`:has-text`, plusieurs éléments identiques) deviennent des XPath ;
- le texte attendu est écrit tel qu'il apparaît sur la page, et pour une liste déroulante c'est la valeur réelle de l'option qui est utilisée ;
- les vérifications de texte passent par des mots-clés écrits dans le fichier (`La page affiche`, `La page n'affiche pas`, `La page affiche dans l'ordre`, `La page affiche ce nombre de fois`). Comme l'agent, ils ne regardent que le texte visible. `Wait Until Page Contains` compterait aussi un message d'erreur caché dans la page, et le test passerait à tort ;
- un clic passe par le mot-clé `Cliquer`, écrit dans le fichier : si la page remplace l'élément au moment du clic (une liste rechargée par l'API, une application monopage), Selenium lève `StaleElementReferenceException`, et le clic est retenté avec l'élément cherché de nouveau, comme Playwright le fait de lui-même ;
- le navigateur s'ouvre avec le mot-clé `Ouvrir le navigateur`, lui aussi écrit dans le fichier. Avec Chrome, il coupe le gestionnaire de mots de passe (variable `${OPTIONS_CHROME}`) : sinon, après une connexion avec un mot de passe connu des fuites de données, comme `secret_sauce`, Chrome affiche une alerte « mot de passe compromis » qui interrompt le test.

Exemple : [`docs/exemple-demo/ct_00_demo_locale_connexion_et_panier.robot`](exemple-demo/ct_00_demo_locale_connexion_et_panier.robot).

### Le scénario Gherkin

Le fichier `.feature` décrit le parcours en langage métier, dans le format des scénarios BDD (Cucumber, Squash TM, Behave) :

```gherkin
# language: fr
Fonctionnalité: CT-90 Démo locale : tri, panier et commande

  @CT-90
  Scénario: CT-90 Démo locale : tri, panier et commande
    Étant donné que je suis sur la page "http://localhost:8000/index.html"
    Quand je saisis "standard_user" dans le champ "Identifiant"
    Et je saisis le mot de passe "MOT_DE_PASSE_LOCALHOST" dans le champ "Mot de passe"
    Et je clique sur le bouton "Connexion"
    Alors la page affiche 3 fois "Ajouter au panier"
    Quand je choisis "Prix croissant" dans la liste "Trier"
    Alors la page affiche dans cet ordre : "Lampe de vélo", "T-shirt" et "Sac à dos"
    Quand je clique sur le bouton "Ajouter au panier" n°1
    Alors la page affiche 1 fois "Retirer"
    Quand je clique sur le lien "Commander"
    Alors le bouton "Continuer" est grisé
    Quand je clique sur la case "J'accepte les conditions générales de vente"
    Alors la case "J'accepte les conditions générales de vente" est cochée
    Et le bouton "Continuer" est actif
    Et le champ "Code postal" est vide
```

Le mot de passe n'y est jamais écrit : la phrase nomme la variable du fichier `.env` qui le contient. Robot Framework comprend ces mots-clés en français : le fichier `_bdd.robot` reprend le même scénario, et chaque phrase y devient un mot-clé qui rejoue l'étape avec SeleniumLibrary. Le scénario Gherkin est donc exécutable :

```bash
robot rapports/<dossier>/<cas_de_test>_bdd.robot
```

Exemple complet : [`docs/exemple-tri-commande`](exemple-tri-commande/ct_90_demo_locale_tri_panier_et_commande.feature).

### La collection Postman

Pendant le test, l'agent note les appels d'API de la page : les requêtes fetch et XMLHttpRequest, sans les outils de mesure d'audience ni les publicités. S'il y en a, il écrit une collection Postman et son environnement : une requête par appel, dans l'ordre du test, avec ses tests (le statut de la réponse, et pour une réponse JSON, ses champs).

- L'adresse du site devient la variable `{{baseUrl}}` de l'environnement : la collection se rejoue sur la recette en changeant une valeur.
- Rien de secret n'y est écrit : un mot de passe devient `{{motDePasse}}` et un jeton d'authentification `{{jeton}}`, deux variables secrètes laissées vides dans l'environnement, à remplir dans Postman. Les cookies ne sont pas repris.
- `{unique}` devient `{{unique}}`, recalculé à chaque lancement de la collection.

Dans Postman : Import, puis le fichier de la collection et celui de l'environnement. En ligne de commande, avec Newman :

```bash
npx newman run rapports/<dossier>/<cas_de_test>.postman_collection.json -e rapports/<dossier>/<cas_de_test>.postman_environment.json
```

Le rapport donne la commande exacte et les variables secrètes à remplir.

## Le bandeau de cookies et les publicités

Sur un site européen, un bandeau de consentement (RGPD) couvre souvent la page à la première visite et bloque les clics tant qu'on n'y a pas répondu. Le testeur l'accepte et passe à la suite : l'agent fait de même, sans appel au modèle.

- **Avant que l'agent ne regarde la page**, le programme cherche le bouton qui accepte. Il reconnaît les outils de consentement courants (Google, OneTrust, Didomi, Axeptio, Cookiebot, Quantcast, tarteaucitron, Usercentrics...) et, à défaut, un bandeau fait par le site : un bloc fixe ou une fenêtre qui parle de cookies, avec un bouton « Tout accepter », « J'accepte », « Accept all »... Un bouton « Accepter » ailleurs dans la page n'est jamais cliqué.
- **Un bandeau dans un cadre** (iframe), comme ceux de Sourcepoint ou de TrustArc : le programme cherche aussi le bouton dans les cadres de consentement, reconnus à leur id, leur nom, leur titre ou leur adresse.
- **Le bandeau arrive souvent après la page** : quand la page charge un outil de consentement, le programme l'attend 5 secondes au plus. Sans outil de consentement, il ne fait que regarder, sans rien attendre. Il regarde de nouveau avant chaque action, pour un bandeau qui arriverait plus tard.
- **Dans le rapport**, l'acceptation est une étape « cookies », marquée « Sans IA ». Elle ne compte pas dans les 20 actions du modèle, et la mémoire ne la garde pas : le programme la refait à chaque exécution.
- **Les tests générés** acceptent le bandeau s'il s'affiche : `page.add_locator_handler` dans le test pytest (Playwright clique dès que le bandeau couvre la page), le mot-clé « Accepter le bandeau de cookies » dans les tests Robot Framework, et la phrase « Et j'accepte le bandeau de cookies » dans le scénario Gherkin. Pour un bandeau dans un cadre, ils entrent d'abord dans le cadre : `page.frame_locator(...)` dans le test pytest, le mot-clé « Accepter le bandeau de cookies du cadre » dans les tests Robot Framework.
- **Un cas de test qui porte sur le bandeau** garde la main : son titre ou ses résultats attendus parlent du bandeau ou du consentement, ou il demande de refuser ou de personnaliser les cookies. Le bandeau est alors un élément comme un autre, que le modèle manie selon les étapes. Une étape qui demande seulement de l'accepter, comme dans les cas d'Automation Exercise, est faite par le programme.

Les publicités, elles, sont bloquées dès l'ouverture du navigateur : les requêtes des régies publicitaires (Google, Amazon, Criteo, Taboola, Outbrain...) n'aboutissent pas. Une publicité plein écran, comme celle que Google affiche après un clic sur un lien (l'adresse finit alors par #google_vignette), ne couvre donc jamais la page. Le rapport compte les requêtes bloquées, et les tests générés bloquent les mêmes adresses : `page.context.route` dans le test pytest, une commande de Chrome dans les tests Robot Framework (Chrome seulement).

## La mémoire des parcours

Quand un test réussit avec l'IA, son parcours est enregistré dans `memoire/` : les actions, et pour chaque élément son sélecteur et son XPath. À la prochaine exécution du même cas :

1. **Rejeu sans IA** : l'agent rejoue le parcours étape par étape. Aucun appel au modèle, le quota reste intact, et le test dure quelques secondes.
2. **Auto-réparation** : si un élément n'est plus retrouvé à l'identique (le site a changé) ou qu'une action n'aboutit plus, le modèle reprend la main à cette étape, avec l'historique de ce qui a déjà été fait. Si le test réussit, la mémoire est mise à jour avec le parcours réparé.
3. **Échec réel** : si une vérification échoue pendant le rejeu, c'est le comportement du site qui a changé : le test est FAIL, et la mémoire n'est pas modifiée.
4. **Preuves à compléter** : un parcours gardé avant la version 0.19 peut réussir sans prouver chaque résultat attendu. Rejoué, il ne donne pas « Réussi » : le modèle fait les vérifications qui manquent, et la mémoire est mise à jour. Alfred le dit ainsi, sans prétendre que le site a changé. Cela coûte quelques appels au modèle, une fois par cas.

Le parcours est lié au texte exact du cas de test et à son adresse : modifier le cas, ou le lancer sur un autre site, repart de l'IA. Pour tout refaire avec l'IA : `--sans-memoire`, la case « Ignorer la mémoire » dans Alfred, ou supprimer le dossier `memoire/`. La démo sans IA n'utilise pas la mémoire : elle rejoue déjà un scénario enregistré.

## La fiche d'anomalie

Quand un test échoue (ou reste bloqué), l'agent rédige la fiche d'anomalie, prête à reporter dans Jira, Mantis ou Squash TM. Elle existe en deux formes : `anomalie.html`, la page à lire et à partager, et `anomalie.md`, le texte à coller dans un ticket. Elle contient :

- un titre, la gravité et la nature proposées ;
- l'environnement : site testé, version de Chromium, système ;
- les **étapes pour reproduire**, tirées des actions réellement réalisées (les tentatives ratées puis corrigées par l'agent n'y figurent pas) ;
- le **résultat obtenu** et le **résultat attendu**, repris du cas de test ;
- la capture au moment de l'échec, et les tests générés qui reproduisent l'échec.

Avec Gemini ou Claude, le modèle reçoit ensuite les faits (cas de test, historique, état final de la page) et propose un **diagnostic** : bug de l'application, problème du test ou problème d'environnement, avec une gravité, une explication et la prochaine action conseillée. Ce diagnostic coûte un appel au modèle, et il est présenté comme un avis à confirmer.

Une règle encadre cet avis : **le résultat attendu écrit dans le cas de test fait foi**. Quand les étapes ont été jouées comme elles sont écrites et qu'un résultat attendu n'est pas obtenu, c'est l'application qui est en cause. L'IA n'a pas à juger si l'écart est voulu, logique ou à jour : c'est le rôle du testeur et du PO. Elle ne met le test en cause que si les faits montrent qu'il n'a pas été joué comme écrit, ou que le cas se contredit. Exemple du 24 décembre 2026 : sur une page d'entraînement nommée « Broken Images », deux images sur trois étaient cassées. Le verdict était juste (échec), mais l'IA avait mis le cas en cause à cause du nom de la page. La consigne lui laissait cette porte, elle est fermée. Cela reste un avis : un testeur le confirme.

Dans Alfred, la phrase du verdict dit d'abord ce qui a été constaté (« Le test a échoué : texte « Bienvenue » absent de la page »), puis l'avis de l'IA. « Échec » veut dire que le site ne fait pas ce que le cas attend, pas qu'Alfred est en panne.

Quand l'échec vient d'une erreur technique de Playwright (« Timeout 5000ms exceeded », « strict mode violation », « Input of type "submit" cannot be filled »), le programme lit aussi les pages de la documentation officielle qui en parlent et joint au diagnostic les extraits les plus proches du message. Le modèle s'appuie dessus et cite ceux qui lui ont servi : la fiche et le rapport donnent leurs liens, sous « Dans la documentation officielle ». Une vérification en échec n'est pas une erreur technique : elle ne déclenche aucune lecture.

Un délai dépassé ne dit pas pourquoi. Le programme ajoute donc la cause que Playwright a notée dans son journal : l'élément est désactivé, n'est pas visible, bouge encore, ou un autre élément reçoit le clic à sa place, et lequel. Le modèle la lit dans l'historique et peut changer d'approche ; le rapport et la fiche d'anomalie la reprennent.

## Les solutions en cas de pépin

Un test bloqué ne laisse plus le testeur chercher quel réglage changer. À la fin d'une mission bloquée ou en échec, Alfred dit ce qui a coincé et ce qu'il propose : dans Alfred, c'est l'encadré « Ce que je propose », sous le verdict ; en ligne de commande, les lignes « Solution » ; dans le rapport, la partie « Solutions proposées ».

Les pépins connus sont reconnus par le programme, **sans aucun appel à l'IA** :

| Pépin | Ce qu'Alfred propose | Bouton « Appliquer » |
|---|---|---|
| Le site ne s'ouvre pas : connexion refusée, nom introuvable, pas de connexion, délai dépassé, certificat refusé | ce qui règle vraiment le problème : démarrer l'application ou corriger le port, vérifier l'adresse ou connecter le VPN, vérifier la connexion. Jamais de pause ni d'autre moteur : le modèle n'y est pour rien | seulement « relancer », après un délai dépassé |
| Nombre maximal d'actions atteint | relancer avec le double (80 au plus) | oui |
| Quota du jour épuisé, ou demande déclinée par le modèle | relancer avec l'autre moteur, s'il a une clé | oui |
| Quota par minute resté dépassé malgré les pauses | relancer : l'agent patiente de nouveau si le quota le demande | oui |
| Le modèle n'a pas répondu : réseau coupé, délai, service surchargé | relancer ; l'autre moteur aussi, sauf quand c'est le réseau qui manque | oui |
| Clé refusée, crédit épuisé, modèle inconnu | la ligne du fichier `.env` à vérifier, le compte à recharger, le modèle à changer ; l'autre moteur, s'il a une clé | pour l'autre moteur |
| Plusieurs actions échouent de suite | relancer sans la mémoire (si le parcours en venait), avec une pause de 2 secondes, en montrant la fenêtre du navigateur, ou avec l'autre moteur. Quand l'agent répète la même action, l'autre moteur est proposé en premier : un autre modèle peut s'y prendre autrement | oui |
| Le modèle répond plusieurs fois dans une forme illisible | relancer avec l'autre moteur, ou changer de modèle | pour l'autre moteur |
| Oracle interdit alors qu'un résultat se vérifie à l'œil | relancer avec Oracle | oui |
| Saisie ou adresse refusée hors du terrain du cas | la ligne exacte à ajouter au cas | non, à copier |
| PASS conclu sans aucune vérification | relancer ; ou écrire un résultat attendu, si le cas n'en a pas | selon le cas |
| PASS conclu sans prouver chaque résultat attendu | relancer, ou relancer avec l'autre moteur ; et, pour un résultat sans guillemets, écrire entre guillemets ce que la page doit montrer | pour les relances |
| L'IA conclut à un échec, alors que chaque résultat attendu est prouvé | regarder la dernière capture : si l'IA a raison, ajouter au cas le résultat attendu qui manque ; sinon, un second avis avec l'autre moteur | pour le second avis |
| Session introuvable | lancer d'abord le cas qui l'enregistre. Alfred le fait seul quand il le trouve (voir [Données uniques et sessions](#données-uniques-et-sessions)) | non |
| Navigateur absent | la commande `python -m playwright install` qui l'installe | non, à copier |

**Quand le site ne s'ouvre pas**, l'agent s'arrête à la première étape, sans appeler l'IA : il ne joue ni le parcours en mémoire ni la suite du cas sur une page vide. Le test est « Bloqué », et marqué à relancer : ce n'est pas un verdict sur l'application. Pas de fiche d'anomalie, et le point pour le chef de projet ne le compte ni comme un échec ni comme un changement de verdict.

Pour le reste, l'encadré reprend le conseil du diagnostic de l'IA, déjà rédigé pour la fiche d'anomalie, avec l'étiquette « Avis de l'IA ». Cela ne coûte aucun appel de plus. Et quand rien n'est reconnu et qu'il n'y a pas d'avis, Alfred propose au moins de relancer en montrant la fenêtre du navigateur, pour voir où l'agent bute.

« Appliquer » relance le même cas avec un seul réglage changé. En ligne de commande, la commande qui fait la même chose est écrite sous la solution :

```text
Solution    : Le test s'est arrêté à la limite de 20 actions, sans avoir conclu. Relancer avec 40 actions.
              python -m agent cas_de_test/CT-11_commande_complete.md --max-steps 40
```

Les garde-fous, tenus par le code :

- **Alfred propose, le testeur applique.** Rien ne se relance tout seul. La seule solution qu'Alfred applique sans demander reste la session manquante, qui ne joue que des cas du dossier du testeur.
- **Une solution ne joue qu'une fois.** Dans une suite de relances, celle qui a déjà été appliquée n'est pas reproposée : après « relancer avec 40 actions », Alfred ne propose pas 80, il dit de revoir le cas.
- **Une solution ne change qu'un réglage de la relance** : le nombre d'actions, la pause, la fenêtre, la mémoire, Oracle ou le moteur. Elle ne modifie ni le cas de test, ni le fichier `.env`.
- **Le terrain du cas ne s'élargit pas d'un clic.** Pour un site refusé, Alfred donne la ligne à copier : l'ajouter au cas reste un geste du testeur (voir [Les garde-fous](#les-garde-fous)).
- **La page ne choisit pas les réglages.** Elle renvoie deux repères, la mission et le code de la solution. Le serveur vérifie que cette solution a bien été proposée pour cette mission et pour ce cas, et applique les réglages qu'il a gardés.
- **Le rapport garde la trace** : la ligne « Solution appliquée » dit ce qui a été appliqué, et le pépin d'avant.
- Les mots de passe du cas restent cachés dans une solution, comme dans le rapport.

Au milieu d'une série (test de stabilité, relance des tests en échec, chasse de Batrang), Alfred ne propose rien : les passages s'enchaînent tout seuls. Le rapport de chaque passage, lui, liste ses solutions. Le fichier `resultat.json` les porte aussi (`solutions_proposees`), pour un outil d'intégration continue.

## Smoke test d'un site

Dans Alfred, le bouton « Smoke test d'un site » vérifie rapidement qu'un site se charge bien : la page de départ et ses liens internes, jusqu'au nombre de pages choisi (25 par défaut). Pour chaque page : code HTTP, temps de chargement, erreurs JavaScript, éléments en échec (images, scripts, feuilles de style). Alfred ne modifie rien sur le site.

- **Moteur** : Claude, avec le modèle choisi dans « Moteur de l'agent ». Il faut `ANTHROPIC_API_KEY` dans le fichier `.env`. Claude orchestre les vérifications et rédige la synthèse, le navigateur tourne sur l'ordinateur.
- **Gravité** : calculée par des règles fixes, dans le code, jamais par le modèle. Page en erreur serveur ou qui ne se charge pas : bloquante. Page introuvable (404), erreur JavaScript : majeure. Page lente (plus de 3 s), élément interne en échec, erreur de console : mineure. Une ressource externe en échec n'est qu'une remarque : elle est souvent bloquée par le réseau du poste de test.
- **Pages protégées** : sans identifiants, une page qui demande une authentification du navigateur est signalée comme non testée. Avec l'identifiant et le mot de passe de test, elle est testée. Le mot de passe n'est ni envoyé au modèle, ni enregistré.
- **Rapport** : écrit pour un PO ou un chef de projet. Verdict (OK, OK avec réserves, KO), synthèse en quelques phrases, indicateurs, tableau des anomalies avec capture, limites du test, recommandations, puis une annexe technique (modèle, requêtes, tokens, coût estimé, détail par page). Un seul fichier HTML, captures incluses, prêt à être envoyé. Comme les rapports de tension et d'audit et le point pour le chef de projet, il porte le thème d'Alfred à l'écran (fond bleu nuit) et passe sur fond blanc quand on l'imprime ou qu'on l'enregistre en PDF.
- **Squash TM** : avec le nom du projet, Alfred prépare aussi `squash_import.xlsx`, un cas de test par page vérifiée (statut « À approuver »), à importer dans l'espace Cas de test.

Tout est rangé dans `rapports/smoke/AAAAMMJJ-HHMMSS/`. En ligne de commande :

```bash
python -m agent.smoke https://the-internet.herokuapp.com --max-pages 40
python -m agent.smoke https://site-de-recette --identifiants admin:motdepasse --squash --projet-squash "Recette web"
```

### Choisir le modèle

Sous « Moteur de l'agent », la liste « Modèle » donne le modèle de Gemini ou de Claude : Haiku 5.5 (économique), Sonnet 5.6 (plus fin), Opus 5.6 (puissant) ou Fable 5.2 (le plus puissant, cher) pour Claude, par exemple. Le choix est enregistré dans le fichier `.env` de l'ordinateur (`CLAUDE_MODEL`, `GEMINI_MODEL`), sans toucher aux clés, et vaut dès la mission suivante, sans relancer Alfred.

**Fable 5.2** (`claude-fable-5-2`) se choisit comme les autres. Il coûte 8 $ par million de jetons en entrée et 40 $ en sortie, le double d'Opus 5.6 et 80 fois le prix de base de Haiku 5.5 (prix du 23 décembre 2026). Deux choses à savoir :

- **Sa réflexion se paie au prix de la sortie.** Sans consigne, Fable réfléchit plus que les autres modèles (niveau `high`). Alfred le ramène au niveau `medium`, celui des autres : les modèles se comparent ainsi à réglage égal, et le coût reste prévisible. Pour décider toi-même, ajoute `ALFRED_EFFORT=high` dans le fichier `.env` (ou `low`, `medium`, `xhigh`, `max`), puis relance Alfred. Le réglage vaut pour tous les modèles Claude.
- **Un filtre de sécurité de l'API peut décliner une demande**, même légitime (un cas qui touche à la sécurité informatique, par exemple), avec Fable comme avec les autres modèles récents. Alfred le dit tel quel : le cas est « à relancer », pas en échec, et la campagne passe au suivant. Le même modèle déclinerait encore la même demande : relance le cas avec un autre modèle.

La compatibilité avec Fable 5.2 suit sa documentation officielle et elle est couverte par les tests du projet, qui utilisent une fausse API. Elle n'a pas encore été mesurée sur une campagne réelle.

## Audit d'un site

Le bouton « Audit d'un site » visite quelques pages (5 par défaut) et les note sur cinq points, au choix. Aucune IA, donc zéro token, et des règles fixes : la même page donne toujours le même résultat.

| Contrôle | Ce qui est vérifié |
|---|---|
| Performance des pages | affichage du contenu principal (LCP), stabilité (CLS), temps de blocage, poids ; sur ordinateur, et sur un téléphone simulé en réseau lent ; médiane de 3 chargements |
| Performance des API | les lectures (GET) faites par les pages, rejouées 20 fois l'une après l'autre : lentes, irrégulières ou en erreur ; les écritures ne sont jamais rejouées |
| Accessibilité | contrastes, textes d'images, étiquettes, intitulés, titres, langue, puis un parcours au clavier avec la touche Tab ; chaque défaut renvoie à un critère du RGAA |
| Résistance aux pannes | les API de la page tombent en erreur, ne répondent plus ou deviennent très lentes : l'utilisateur voit-il un message, une page blanche, rien du tout ? Les pannes sont simulées dans le navigateur de test, le vrai serveur n'est pas touché |
| Aspect des pages | captures comparées à celles de l'audit précédent, différences surlignées ; les zones qui bougent toutes seules sont ignorées |

**Comparaison automatique** : dès le deuxième audit d'un site, le rapport dit ce qui est corrigé, nouveau, plus lent ou plus rapide. « Comparer avec » permet de choisir un autre audit, par exemple celui de la production pour juger la recette.

Limites : les contrôles automatiques ne couvrent qu'une partie du RGAA et ne prouvent pas une conformité ; l'aspect n'est comparé qu'entre deux audits faits sur le même ordinateur. Les valeurs des paramètres d'adresse et les en-têtes des API ne sont jamais écrits dans le rapport.

```bash
python -m agent.audit http://localhost:8000
python -m agent.audit https://site-de-recette --pages /,/produits --controles front,accessibilite
python -m agent.audit https://site-de-recette --reference 20261222-101500
```

Tout est rangé dans `rapports/audit/AAAAMMJJ-HHMMSS/` : ne supprime pas ces dossiers, ils servent aux comparaisons.

## Test de stabilité d'un cas

Un test qui échoue une fois sur cinq sans raison fait douter de toute la campagne. Sous « Lancer la mission », le bouton « Tester la stabilité » joue le cas choisi 3, 5 ou 10 fois de suite, puis conclut : **stable**, **instable** (avec l'endroit où il échoue le plus souvent), **échec constant** (sans doute un vrai bug) ou **non concluant**. On peut aussi le demander à Alfred : « teste la stabilité ».

Après un premier passage réussi, les suivants rejouent le parcours mémorisé, sans appel au modèle. Un passage en échec peut demander un diagnostic au modèle.

## Batrang, le chasseur de bugs

Ton cas de test décrit le parcours qui doit marcher. Batrang cherche ce qui casse autour : un champ vide, une valeur limite, une donnée invalide, une action faite deux fois, un ordre inversé.

```
cas du testeur --(1 appel)--> variantes qui cherchent un défaut --(l'agent, une par une)--> bugs à confirmer
```

1. Une seconde IA lit ton cas (et sa dernière exécution, pour les vrais libellés de l'application) et écrit des variantes : 5 par défaut, 8 au plus.
2. Le programme les relit une par une et écarte celles qui sont mal formées ou qui sortent du terrain du cas.
3. Tu vois les variantes et leur coût. Rien ne se joue sans ton accord.
4. L'agent joue chaque variante comme un cas ordinaire, et le programme vérifie.

**Ce sont des pistes, pas des certitudes.** Une variante est écrite par une IA : un testeur rejoue le parcours et confirme le défaut avant d'ouvrir une anomalie. Le résultat range donc les variantes en quatre groupes : bug à confirmer, variante à revoir (l'IA met la variante en cause, pas l'application), rien trouvé, sans réponse.

### Dans Alfred

Choisis un cas, puis clique sur « Batrang : chasser les bugs », sous « Lancer la mission » (ou dis « lance Batrang »). La liste à côté règle le nombre de variantes : 3, 5 ou 8.

- Une fenêtre montre les variantes : ce que chacune cherche, ses étapes, ses résultats attendus, et celles que le programme a écartées.
- Le coût est annoncé avant de lancer : le plafond d'appels au modèle pour les variantes cochées. Par variante, 20 actions, 5 regards d'Oracle (s'il est permis) et 1 diagnostic en cas d'échec.
- Décoche ce que tu ne veux pas jouer, puis « Lancer la chasse ». Chaque variante est une mission, suivie en direct comme les autres. « Arrêter » arrête aussi les variantes suivantes.
- À la fin, le cadran affiche le résultat de la chasse, et « Lire la chasse » ouvre sa page dans la fenêtre d'Alfred. S'il y a des bugs à confirmer, « Décider des bugs » ouvre la fenêtre où tu tranches (voir plus bas).

Pour essayer sans clé d'API : choisis CT-90 avec « Démo sans IA ». Trois variantes écrites d'avance se jouent sur le site de démo. La première trouve un vrai défaut de ce site : la commande est enregistrée sans code postal.

### Après la chasse : confirmer un bug

Une chasse donne des pistes. Pour chaque bug à confirmer, c'est toi qui décides, dans la fenêtre « Bugs à confirmer ». Elle s'ouvre par « Décider des bugs », sous le résultat de la chasse, ou par le bouton « Bugs à confirmer » de la colonne de gauche. Ce bouton n'apparaît que s'il reste un bug à décider, et il en donne le nombre.

| Bouton | Ce qu'il fait |
|---|---|
| **Rejouer** | La variante se rejoue seule, fenêtre du navigateur visible, pour que tu voies le défaut. Ce que coûte le rejeu est écrit sous les boutons, avant le clic. À la fin, Alfred dit si le défaut est revenu, et c'est noté dans la chasse. |
| **Confirmer** | Le bug devient un de tes cas de test, avec le numéro libre suivant (`CT-08_...md`). L'exécution de la variante, sa fiche d'anomalie et ses captures rejoignent tes résultats : le point pour le chef de projet les compte. Le cas échoue tant que le défaut est là, et il réussira quand il sera corrigé. |
| **Fausse piste** | La variante se trompait : elle sort des bugs à confirmer. « Annuler » revient en arrière. |

- Une décision ne lance rien et n'appelle aucun modèle. Seul « Rejouer » joue quelque chose, et tu vois son coût avant.
- Un rejeu informe, il ne décide pas : le bug reste à confirmer tant que tu n'as pas tranché. Il est rangé comme une petite chasse à part, avec sa page.
- Une chasse faite avec un modèle se rejoue avec Gemini ou Claude (la liste « Moteur d'un rejeu » de la fenêtre). Une chasse de la démo se rejoue sans IA.
- Le cas d'origine doit encore être dans `cas_de_test/` : Alfred y relit son adresse, sa session et son mot de passe, que la chasse ne garde pas. Sans lui, tu peux seulement écarter une piste.
- La page n'envoie que le nom de la chasse et le numéro du bug. Le texte de la variante est relu sur le disque, puis contrôlé comme le jour de la chasse : une variante qui écrirait l'adresse d'un autre site est refusée.
- Une chasse jouée sur une autre adresse que celle du cas (champ « Site à tester ») l'affiche dans la fenêtre : un rejeu ira à cette adresse.
- Le cas créé garde l'adresse où le défaut a été vu, et son premier résultat garde la date de la chasse : il compte dans le point de recette de ce jour-là. Rejoue le cas pour le voir dans celui d'aujourd'hui.
- Un bug confirmé ne s'annule pas d'un clic : c'est un fichier de `cas_de_test/`, à toi de le garder ou de le supprimer.

La page de la chasse suit tes décisions : « Bugs confirmés par le testeur », « Fausses pistes écartées par le testeur », et ce qu'a donné chaque rejeu, avec le lien vers sa page.

### En ligne de commande

```bash
python -m agent.batrang cas_de_test/CT-11_commande_complete.md
python -m agent.batrang cas_de_test/CT-11_commande_complete.md --variantes 3 --oui
python -m agent.batrang cas_de_test/demo/CT-90_demo_tri_et_commande.md --provider scripted --scenario cas_de_test/demo/scenario_batrang_CT-90.json
```

La commande affiche les variantes et leur coût, demande « Jouer ces 5 variantes ? », puis donne le résultat de chacune et l'adresse de la page de la chasse. `--oui` saute la question, pour une chaîne de livraison. `--sans-oracle` interdit tout envoi de capture. La troisième ligne est la démo sans IA : lance d'abord Alfred, qui sert le site de démo. Code de sortie : 0 aucun défaut trouvé, 1 au moins un bug à confirmer, 2 rien de sûr, 3 la chasse n'a pas pu se faire.

### Les garde-fous, tenus par le code

- **La seconde IA n'a pas la main sur le navigateur.** Elle reçoit un texte et rend du texte.
- **Une variante reste sur le terrain du cas d'origine**, même si elle écrit une autre adresse : le terrain est lu dans ton cas, jamais dans la variante.
- **Elle ne voit aucun mot de passe** : elle reçoit le repère « [mot de passe] », que le programme remplace au moment de jouer. Le modèle qui joue ne le voit pas non plus, et il n'est écrit dans aucun fichier de la chasse.
- **Rien ne se joue sans accord.** Alfred ne joue que les variantes que le programme a relues et que tu viens de cocher. La page n'envoie que leurs numéros. Après la chasse, seul le bouton « Rejouer » relance une variante, une à la fois.
- **Ce que tu lis est ce qui sera joué.** Le programme retire des variantes les caractères invisibles (sens d'écriture inversé, caractères sans largeur, commandes de terminal).
- **Le nombre de variantes est plafonné**, et chacune a la limite d'actions d'un cas ordinaire.
- **Une chasse n'écrit rien dans ton fichier `.env`.** Le test généré d'une variante lit le mot de passe du cas dans la variable qu'une exécution normale du cas y a rangée.
- **Rien d'irréversible** n'est demandé à la seconde IA : pas de suppression de compte, pas de changement de mot de passe, pas de paiement. C'est une consigne, pas une garantie : lance Batrang sur un environnement de test.

Une chasse est rangée à part, dans `rapports/batrang/<date>_<cas>/` : `batrang.html` (la page), `batrang.md`, `batrang.json`, et un dossier par variante avec son rapport, ses captures, sa fiche d'anomalie et, si elle a réussi, ses tests générés (un cas négatif prêt à adopter). Ces exécutions ne comptent ni dans le point pour le chef de projet, ni dans l'historique d'un cas, et aucune n'est mémorisée.

Pour un cas du testeur, le résultat attendu fait foi. Pour une variante, non : son résultat attendu est l'hypothèse d'une IA, et le diagnostic a le droit de dire que c'est la variante qui se trompe.

## Test de tension

Le bouton « Test de tension » répond à une question : combien d'utilisateurs simultanés le site supporte-t-il ? Alfred simule des visiteurs qui ouvrent des pages l'une après l'autre, avec environ une seconde de lecture entre deux pages. Leur nombre monte par paliers : 1, 5, 10, 25, 50, puis 100 au maximum. Aucune IA, donc zéro token.

- **Autorisation** : ce test peut faire tomber un site. Hors de cet ordinateur, Alfred demande qui l'a autorisé, et l'écrit dans le rapport. Pas d'accord écrit du responsable du site, pas de test.
- **Arrêt automatique** : dès que 10 % des demandes échouent, que le site met plus de 10 s à répondre, ou qu'il demande de ralentir (HTTP 429).
- **Lecture seule** : uniquement des visites de pages (GET), jamais hors du site. Sans liste de pages, Alfred prend la page de départ et ses premiers liens internes, sans suivre ceux qui déconnectent, suppriment ou commandent.
- **États**, par des règles fixes : fluide, ralentit (temps doublé et supérieur à 500 ms), dégradé (plus de 2 s, ou plus de 1 % d'échecs), rupture (10 % d'échecs, ou plus de 10 s).
- **Rapport** : verdict, synthèse en français simple, courbe du temps de réponse selon le nombre d'utilisateurs, tableau des paliers, pages les plus lentes, limites, recommandations, annexe technique.
- **Limites** : le test mesure la réponse du serveur, pas l'affichage des images et des scripts, et tous les visiteurs partent du même ordinateur.
- **`localhost` sous Windows** : ce nom donne d'abord une adresse IPv6, où un petit serveur local n'écoute souvent pas. Chaque connexion y perdrait environ 2 secondes. Alfred cherche une fois l'adresse qui répond, puis s'y tient : la mesure est celle du site, pas celle de ce délai.

« Essayer sur la démo qui sature » lance un petit site local fait pour casser vers 100 utilisateurs : de quoi montrer le test sans risque. En ligne de commande :

```bash
python -m agent.tension demo
python -m agent.tension http://localhost:8000 --utilisateurs 50 --duree 30
python -m agent.tension https://site-de-recette --autorise-par "Prénom Nom, mail du 5 janvier"
```

Tout est rangé dans `rapports/tension/AAAAMMJJ-HHMMSS/`.

## Le point pour le chef de projet

Le rapport d'un cas parle au testeur. Le chef de projet, lui, veut une réponse : est-ce qu'on peut livrer ? Le bouton « Point pour le chef de projet » relit les derniers résultats et écrit une page qui se lit en une minute :

- **un feu**, vert, orange ou rouge, avec sa raison ;
- **les questions pour le PO** : ce qu'il doit trancher, une question par point ouvert ;
- **ce qu'il faut traiter avant de livrer**, puis les anomalies mineures ;
- **ce qui reste à vérifier** : les cas non testés, et les échecs que l'IA attribue au test ou à l'environnement ;
- **ce qui a changé** depuis le passage précédent : régressions, corrections, cas toujours pas réussis ;
- **la tendance**, dès deux jours de tests : les cas joués par jour, et ceux dont le verdict change ;
- **l'état de chaque exigence**, si les cas la nomment (sinon, de chaque site) ;
- **l'effort** : exécutions, temps de machine, appels à l'IA, et les cas les plus longs.

![Le point pour le chef de projet, sur une boutique d'exemple](point_de_recette.png)

Les deux images de cette partie montrent une boutique inventée pour l'exemple : aucun vrai site n'a donné ces résultats.

Tout est calculé par des règles fixes, sans IA : la page ne coûte rien et donne le même résultat à chaque fois.

| Feu | Quand |
|---|---|
| Rouge | Au moins un point à traiter avant de livrer : un échec que l'IA attribue à l'application avec une gravité bloquante ou majeure, un échec que personne n'a encore analysé, ou un cas de priorité haute qui n'est pas réussi. |
| Orange | Pas de point bloquant connu, mais tout n'est pas validé : anomalie mineure, échec à vérifier, cas non testé, à relancer ou pas encore joué. Ce n'est pas un feu vert : une personne doit regarder ces points avant de livrer. |
| Vert | Tous les cas joués sont réussis. Cela ne prouve pas l'absence de défaut ailleurs : la page ne parle que des cas joués. |

C'est une proposition, la décision reste humaine. Un échec est constaté par le programme, sur une vérification réelle. Sa gravité et sa cause, elles, viennent du diagnostic de l'IA : un testeur doit les confirmer. Exemple du 22 décembre 2026 : sur un vrai défaut de BlazeDemo, le verdict était juste (échec), mais l'IA a mis le test en cause. La page a rangé ce cas dans « à vérifier par le testeur », pas dans les réussites.

La page constate, le PO décide. Juste sous le feu, elle lui pose donc ses questions, par des règles fixes elles aussi :

- une question par anomalie bloquante ou majeure : « On corrige avant de livrer, ou on livre avec cette anomalie connue ? » ;
- une par échec que personne n'a analysé, par cas de priorité haute non réussi et par anomalie mineure ;
- une par cas réussi dont le verdict change souvent : « Se fie-t-on à ce résultat ? » ;
- une seule pour tous les échecs à vérifier par le testeur, et une seule pour tous les cas non testés ;
- quand tout est réussi, celle que la page ne peut pas trancher : les cas joués couvrent-ils tout ce qui part en livraison ?

Dix questions au plus, ce qui bloque d'abord. Au-delà, une ligne renvoie aux tableaux de la page.

Deux lignes facultatives, sous l'adresse du cas, rendent la page plus juste :

```markdown
# CT-12 Payer par carte
URL : https://boutique.exemple.fr/panier
Priorité : haute
Exigence : US-07 Paiement
```

- `Priorité :` vaut `haute`, `moyenne` ou `basse`. C'est toi qui dis ce qui compte : un cas de priorité haute qui n'est pas réussi met le feu au rouge, quel que soit l'avis de l'IA.
- `Exigence :` nomme l'exigence ou la user story que le cas vérifie. La page dit alors, pour chacune, si elle est validée, en échec ou à confirmer.
- Dans un fichier Gherkin, la `Fonctionnalité:` est l'exigence de ses scénarios, et `@priorite-haute` leur priorité.

Sans date, la page prend le dernier jour où des tests ont tourné, et pour chaque cas son dernier passage. Avec un dossier de cas, ceux qui n'ont pas encore été joués apparaissent aussi. On peut aussi le demander à Alfred : « on peut livrer ? », « fais le point ».

Dès que des tests ont tourné sur au moins deux jours, la page regarde aussi plusieurs missions d'un coup, dans une partie « Dans le temps » :

- **Les derniers jours de tests** : une colonne par jour, dix au plus, avec les cas joués ce jour-là, réussis, en échec ou bloqués. Un cas rejoué dans la journée compte une fois, avec son dernier verdict du jour.
- **Cas au verdict changeant** : les cas dont le verdict a changé au moins deux fois sur leurs 8 derniers passages, un carré par passage. Soit l'application a bougé, soit le cas est instable : à regarder avant de se fier à son dernier verdict. Un seul changement est une régression ou une correction, déjà dite dans « Depuis le passage précédent ». Un arrêt demandé ou un quota épuisé n'est pas un verdict : il ne compte pas.
- Dans « Effort », **les cas les plus longs** : les cinq cas dont la durée habituelle est la plus longue. La durée habituelle d'un cas est la médiane de ses 8 derniers passages : un passage ralenti par le réseau ne la fausse pas.

![La tendance sur plusieurs jours de tests, sur la même boutique d'exemple](point_de_recette_tendance.png)

Chaque graphique a ses chiffres en tableau, repliés dessous, et la version texte (`synthese.md`) ne contient que ces tableaux. Une couleur ne porte jamais l'information seule : un signe (✓, ✗, !) et un mot l'accompagnent. Dans une colonne, le vert et le rouge se distinguent aussi par leur clarté, à l'écran comme à l'impression, pour un lecteur daltonien.

En ligne de commande :

```bash
python -m agent.synthese
python -m agent.synthese --cas cas_de_test/boutique --titre "Boutique v1.2"
python -m agent.synthese --depuis 2026-12-20 --jusqua 2026-12-22
```

La page est écrite dans `rapports/synthese.html`, avec deux versions texte à côté :

- `synthese.txt` : **le message à envoyer**. Du texte simple, sans tableau ni symbole de mise en forme, à coller tel quel dans un mail ou dans Teams : le feu, les questions numérotées, puis une fiche par cas à traiter. Dans Alfred, ouvre « Point pour le PO », puis « Copier le texte ».
- `synthese.md` : la même page en Markdown, pour un outil qui le met en forme (GitHub, GitLab, un wiki).

Le code de sortie suit le feu : 0 vert, 1 rouge, 2 orange. Une chaîne de livraison peut donc s'arrêter dessus.

Limites : la page ne connaît que les cas joués par l'agent. Elle ne lit pas l'état des anomalies dans Jira ou Squash TM, et ses liens mènent aux rapports de cet ordinateur.

### Le point pour le PO

Un PO n'a pas à lire tous les tableaux. Le bouton « Point pour le PO » ouvre, dans Alfred, une page faite pour lui (`rapports/point_po.html`) :

- **la décision proposée**, en tête ;
- **la part des cas réussis**, en grand, et les quatre chiffres ;
- **la tendance** : la part des cas réussis, par jour de tests ;
- **chaque question**, avec les derniers passages du cas et la capture de l'étape qui échoue ;
- ce qui a changé depuis le passage précédent, et l'état de chaque exigence.

![Le point pour le PO, sur une boutique d'exemple : la décision, les chiffres, la tendance, puis la première question avec sa capture](point_pour_le_po.png)

Mêmes règles fixes que la page complète, sans IA. Rien de technique (durées, appels à l'IA) : cela reste dans la « Page complète ».

Pour l'envoyer :

- « Copier le texte » donne le message à coller dans un mail ;
- « PDF à joindre » écrit `rapports/point_po.pdf` : la page telle qu'elle s'imprime, fond blanc, captures comprises, chaque point de la courbe avec sa valeur. Aucun lien vers les fichiers de ton ordinateur n'y reste. Relis-le avant de l'envoyer : il montre des captures de l'application testée.

En ligne de commande, le point pour le PO est écrit à chaque fois ; `--pdf` ajoute le PDF :

```bash
python -m agent.synthese --titre "Boutique v1.2" --pdf
```

## Import dans Squash TM

```bash
python -m agent.squash
```

La commande prépare l'import des cas de test dans Squash TM : un fichier Excel, `rapports/import_squash_tm.xlsx`, au format du modèle d'import (onglets `TEST_CASES` et `STEPS`). Dans Squash TM : espace Cas de test, Importer, format Excel.

- Un cas Markdown devient un cas de test classique : sa référence est son code (CT-01), ses étapes deviennent des pas de test, ses résultats attendus le résultat attendu du dernier pas, ses préconditions le prérequis. Sa ligne `Priorité :` donne l'importance.
- Un fichier Gherkin devient un cas de test Gherkin, avec son script ; sa priorité (`@priorite-haute`) donne l'importance.
- Les dossiers de `cas_de_test/` deviennent des dossiers de la bibliothèque, sous le projet : `--projet "Recette boutique"` donne son nom (le projet doit exister dans Squash TM). Un dossier précis s'exporte seul : `python -m agent.squash cas_de_test/terrain`.
- Les mots de passe ne sont pas recopiés : « [mot de passe] » les remplace, et le prérequis indique où les trouver.

## Tests du projet

Les tests du projet (plus de 1 700) utilisent le site de démo local et le fournisseur `scripted` : ils ne demandent ni clé d'API ni connexion Internet (la documentation officielle y est remplacée par des pages d'exemple).

```bash
pytest
```

Ils couvrent la lecture des cas de test (Markdown et Gherkin) et des réponses du modèle, la construction des requêtes Gemini et Claude (avec ou sans image), l'observation de la page (cadres, composants web, listes maison, libellés posés à côté des champs, cadres de publicité ignorés), les fenêtres JavaScript, l'attente d'un texte, le masquage des données personnelles, les familles de vérifications (dont l'attente d'une page qui change encore, les motifs et l'avis visuel), les règles de statut (FAIL forcé, PASS sans vérification refusé, arrêt après erreurs), la preuve de chaque résultat attendu (lignes numérotées, textes entre guillemets retrouvés, et un modèle qui triche : vérification hors sujet, absence constatée à la place d'un affichage, un seul résultat prouvé sur trois, la moitié d'une ligne), la mémoire (rejeu sans appel au modèle, auto-réparation, cas modifié, autre site), la fiche d'anomalie, les mots de passe (repérés dans le cas, remplacés par un repère pour le modèle, tapés par le programme, absents du rapport, de la mémoire et des tests générés, rangés dans le `.env`), le masquage des noms et adresses, les actions au clavier et à la souris (touches, survol, double-clic, clic droit, défilement, nouvel onglet suivi puis quitté, fichier joint et chemin refusé, glisser-déposer, composant fermé ouvert par script, rejeu depuis la mémoire), le bandeau de cookies (outils connus, bandeau fait par le site, bouton « Accepter » hors bandeau jamais cliqué, attente d'un bandeau tardif, cas qui porte sur le bandeau, analyse d'un site), la recherche dans la documentation officielle (choix des pages, lecture des pages Docusaurus, docutils et libdoc, classement des parties, sources citées contrôlées, page injoignable, quota épuisé), les tests générés, l'analyse d'un site (connexion avec un compte de test, liens risqués jamais suivis, mot de passe jamais transmis), le contrôle des user stories et des cas proposés, le bilan de campagne (lecture du fichier de campagne, choix de la dernière exécution, classement des écarts, exécution coupée par le quota, période et site, rendu), la campagne en une commande (reprise après le quota, attente de son renouvellement), la donnée unique (remplacée pendant l'exécution, recréée par les tests générés, gardée comme `{unique}` dans la mémoire), les sessions (enregistrée, reprise, absente), les localisateurs recommandés par Playwright (vérifiés dans la page), Firefox, WebKit et l'iPhone émulé, la collection Postman (appels retenus, secrets en variables, rejeu), les publicités bloquées, le bandeau de cookies dans un cadre, les éléments à l'écran d'abord, la capture masquée qu'Oracle reçoit (couleur des pixels lue dans la capture), la vérification « absent » dans les cadres, l'import Squash TM (relu avec openpyxl, sans mot de passe) et le point pour le chef de projet (règles du feu, période et périmètre, évolution depuis le passage précédent, état par exigence, page échappée, code de sortie de la commande, fenêtre d'Alfred), ainsi que le niveau de réflexion demandé à Fable 5.2 et les demandes déclinées par le modèle. Ils vérifient aussi la campagne terrain elle-même : vingt cas, quatre par site, un fichier par cas sur la bonne adresse, et aucun verdict ni piège annoncé dans le texte d'un cas. Le script pytest est rejoué tel quel. Les fichiers `.robot`, classique et Gherkin, sont exécutés par Robot Framework, avec un double de SeleniumLibrary piloté par Playwright (`tests/robot_double`) pour se passer de Chrome.

Les tests d'Alfred vérifient l'API, le flux en direct, l'arrêt d'une mission, la mémoire, l'annonce du diagnostic, les propositions, la conversation libre (contexte envoyé au modèle, actions contrôlées, mot de passe jamais prononcé, réponses tirées de la documentation et liens affichés), les protections du serveur et la compréhension des commandes vocales, puis pilotent dans l'interface des missions complètes, une analyse de site et un cas de test dicté puis lancé sur « vas-y ».

GitHub Actions lance ces tests à chaque push, puis rejoue les tests Robot (classiques et Gherkin) des dix démos avec le vrai SeleniumLibrary et Chrome : cadre sélectionné avec `Select Frame`, composant web atteint par un localisateur `dom:`, fenêtre traitée par `Handle Alert`, bandeau de cookies accepté par « Accepter le bandeau de cookies », touches envoyées par `Press Keys`, survol par `Mouse Over`, nouvel onglet suivi par `Switch Window`, fichier joint par `Choose File`, glisser-déposer HTML5 envoyé en JavaScript (Selenium ne sait pas le faire à la souris), composant fermé ouvert par une commande de Chrome, publicités bloquées par une autre, session reprise par ses cookies et bandeau d'un cadre accepté après `Select Frame`. Si un test échoue (pytest, Robot Framework, Newman, ou une démo de l'agent), son nom et son message s'affichent sur la page du run, lisibles sans être connecté à GitHub. Le double de SeleniumLibrary répond OK à toutes les fenêtres : la réponse Annuler et la saisie dans une fenêtre ne sont vérifiées qu'avec le vrai SeleniumLibrary.

Deux autres jobs complètent la vérification : la collection Postman de la démo CT-97 est rejouée avec Newman (les requêtes en échec s'affichent sur la page du run), et les démos sont lancées avec Firefox, WebKit et un iPhone émulé, avant de rejouer leurs tests pytest avec le même navigateur.

Trois contrôles s'y ajoutent à chaque push. Les mêmes tests tournent une seconde fois sous Python 3.10, la plus ancienne version que le README annonce. Un linter (ruff) relit tout le code avec les règles de `ruff.toml`, qui ne gardent que ce qui est une erreur à coup sûr : erreur de syntaxe, nom inconnu, import ou variable inutile, deux tests du même nom, fonction qui garde la variable d'une boucle, écriture que Python 3.10 ne comprend pas. Et la part du programme parcourue par les tests (la couverture, 94 % fin 2026) s'affiche sur la page du run.

Les versions des dépendances sont figées dans `requirements.txt` : une installation faite aujourd'hui et une autre dans six mois donnent le même programme. Pour en changer une, modifie sa ligne, pousse, et regarde les tests. Les outils qui ne servent qu'à développer Alfred (couverture, linter) sont à part, dans `requirements-dev.txt` :

```bash
pip install -r requirements-dev.txt
```

```bash
ruff check .
```

```bash
pytest --cov
```

## Structure du code

| Fichier | Rôle |
|---|---|
| `agent/__main__.py` | ligne de commande |
| `agent/testcase.py` | lecture du cas de test en Markdown, et de ses résultats attendus : numérotés, avec les textes entre guillemets |
| `agent/couverture.py` | ce qui prouve un résultat attendu : le texte du testeur retrouvé par une vérification vraie, l'élément qu'il nomme, un nombre, ou la déclaration du modèle ; le bilan par résultat, pour le verdict et le rapport |
| `agent/user_stories.py` | user stories, fichiers Gherkin (.feature) et leurs scénarios lancés comme des cas de test |
| `agent/analyse.py` | analyse d'un site sans IA : pages, champs, boutons, liens, connexion avec un compte de test, et la capture masquée de chaque page pour Oracle |
| `agent/propositions.py` | user stories et cas de test proposés par le modèle, contrôle et enregistrement |
| `agent/browser.py` | observation de la page et exécution des actions et des vérifications Playwright |
| `agent/actions.py` | liste des actions possibles et validation de la réponse JSON du modèle |
| `agent/prompts.py` | consignes données au modèle et message envoyé à chaque tour |
| `agent/masquage.py` | masquage des données personnelles (e-mail, téléphone, carte, IBAN, noms et adresses) avant l'envoi au modèle |
| `agent/coffre.py` | mots de passe du cas : déclarés (`{secret:NOM}`) ou repérés, remplacés par un repère pour le modèle, rangés dans `.env` pour les tests générés ; l'alerte quand une étape en tape un en clair |
| `agent/fichier_env.py` | la seule écriture du fichier `.env` : sous verrou, d'un seul geste, lisible par toi seul |
| `agent/bornes.py` | terrain du cas : hors des sites écrits dans le cas, le programme refuse une adresse, une saisie ou un fichier joint |
| `agent/report_html.py` | la page du rapport d'une mission (`rapport.html`) : verdict, chiffres, frise du temps, étapes en français, annexe technique |
| `agent/libelles.py` | les mots d'un testeur pour chaque action (« Clic sur le bouton « Login » »), communs au journal d'Alfred et aux rapports |
| `agent/donnees.py` | donnée unique d'une exécution (`{unique}`) : valeur, remplacement, repère gardé dans la mémoire |
| `agent/navigateur.py` | choix du navigateur (Chromium, Firefox, WebKit) et de l'appareil émulé |
| `agent/providers.py` | appels aux API Gemini et Claude, faux modèle pour les tests |
| `agent/runner.py` | boucle de l'agent, rejeu de la mémoire, calcul du statut final (une preuve par résultat attendu, conclusion refusée tant qu'il en manque), événements pour une interface |
| `agent/memoire.py` | mémoire des parcours réussis et rejeu sans IA |
| `agent/cookies.py` | bandeau de cookies : reconnu (outils de consentement courants, bandeau fait par le site) et accepté sans IA |
| `agent/anomalie.py` | fiche d'anomalie et diagnostic de l'échec par le modèle |
| `agent/batrang.py` | Batrang, le chasseur de bugs : variantes écrites par une seconde IA, relues par le programme, jouées par l'agent ; page de la chasse et commande ; décisions du testeur après la chasse (rejouer, confirmer, fausse piste) |
| `agent/oracle.py` | Oracle, l'agent de vision : sa consigne, sa réponse contrôlée (conforme, constat), le choix de son modèle, ses garde-fous, et son regard sur les pages pendant l'analyse d'un site |
| `agent/solutions.py` | solutions en cas de pépin : les pépins reconnus par le programme, ce qu'il propose pour chacun, la commande qui l'applique |
| `agent/site.py` | le site ne s'ouvre pas : la panne reconnue à l'ouverture, sans IA (connexion refusée, nom introuvable, délai, certificat) |
| `agent/documentation.py` | recherche dans la documentation officielle de Playwright, Selenium, Robot Framework, Postman, Appium et pytest-bdd : pages choisies, lecture, extraits, sources citées |
| `agent/execution.py` | exécution complète d'un cas de test, commune à la ligne de commande et à Alfred |
| `agent/report.py` | rapport Markdown |
| `agent/resultat.py` | bilan lisible par un programme (`resultat.json`), relu par Alfred |
| `agent/bilan.py` | bilan d'une campagne : verdicts obtenus comparés aux verdicts attendus, appels au modèle, durée |
| `agent/campagne.py` | campagne entière en une commande, reprise après le quota du jour |
| `agent/point_po.py` | le point pour le PO : la décision, la part des cas réussis, la tendance, chaque question avec les derniers passages du cas et la capture de l'échec ; la page et son PDF |
| `agent/synthese.py` | point pour le chef de projet : feu vert, orange ou rouge, questions pour le PO, règles fixes sans IA, tendance sur plusieurs jours de tests, page HTML, version Markdown et message à envoyer |
| `agent/codegen.py` | génération du script pytest-playwright |
| `agent/codegen_robot.py` | génération du test Robot Framework (SeleniumLibrary) |
| `agent/codegen_gherkin.py` | génération du scénario Gherkin et de sa version Robot Framework |
| `agent/postman.py` | appels d'API de la page notés pendant le test, collection Postman et son environnement, secrets en variables |
| `agent/squash.py` | import des cas de test dans Squash TM : fichier Excel au format du modèle d'import |
| `agent/smoke.py` | smoke test d'un site piloté par Claude : règles de gravité, rapport pour un PO, import Squash TM |
| `agent/audit.py` | audit d'un site : enchaînement, comparaison avec l'audit précédent, rapport |
| `agent/controles.py` | contrôles de l'audit : performance, API, accessibilité, pannes simulées, comparaison d'images |
| `alfred/audit.py` | audit lancé depuis l'interface, suivi étape par étape |
| `alfred/stabilite.py` | test de stabilité : conclusions tirées de plusieurs passages du même cas |
| `agent/tension.py` | test de tension : visiteurs simultanés par paliers jusqu'à 100, arrêt automatique, rapport avec courbe |
| `alfred/tension.py` | test de tension lancé depuis l'interface, suivi palier par palier |
| `alfred/smoke.py` | smoke test lancé depuis l'interface : un à la fois, suivi en direct, fichiers servis par Alfred |
| `alfred/modeles.py` | choix du modèle de chaque moteur depuis l'interface, enregistré dans `.env` |
| `tests/robot_double/` | double de SeleniumLibrary piloté par Playwright, pour tester les fichiers `.robot` sans Chrome |
| `tests/newman_double.mjs` | rejoue une collection Postman avec Node.js, sans Newman, pour les tests du projet |
| `.github/robot_echecs.py` | dans GitHub Actions, affiche les tests Robot en échec sur la page du run |
| `.github/pytest_echecs.py` | dans GitHub Actions, affiche les tests pytest en échec sur la page du run |
| `.github/agent_echecs.py` | dans GitHub Actions, affiche les démos de l'agent qui n'ont pas réussi sur la page du run |
| `.github/newman_echecs.py` | dans GitHub Actions, affiche les requêtes Postman en échec sur la page du run |
| `demo_site/` | boutique de démonstration : connexion, produits, tri, formulaire de commande, un atelier (iframe, Shadow DOM, listes maison, fenêtre de confirmation, chargement lent), un bandeau de cookies, deux pages d'actions (clavier, souris, onglets, fichier, glisser-déposer, composant fermé), un compte à créer et son espace client, un catalogue chargé par une API, des offres sous un bandeau de cookies dans un cadre, et une librairie (recherche, panier, profil, rendez-vous, centre d'aide) où quinze défauts sont semés pour la campagne « pièges » |
| `donnees_de_test/` | les fichiers que l'agent peut joindre à un formulaire (action upload) |
| `cas_de_test/terrain/` | campagne terrain : 20 cas sur cinq sites, et `campagne.md`, leurs verdicts attendus |
| `cas_de_test/jamais_vus/` | campagne « jamais vus » : 10 cas sur 10 sites inconnus, et `campagne_jamais_vus.md`, leurs verdicts attendus |
| `cas_de_test/non_regression/` | cas qui ont révélé un défaut, rejoués pour vérifier qu'il ne revient pas |
| `cas_de_test/pieges/` | campagne « pièges » : 15 cas dont la bonne réponse est un échec et 5 témoins, sur la librairie du site de démo, leur scénario sans IA, et `campagne_pieges.md`, leurs verdicts attendus |
| `alfred/server.py` | serveur local d'Alfred : API, flux d'événements en direct, protections, mise à jour installée |
| `alfred/relance.py` | le veilleur : il lance Alfred et le relance quand la page demande un redémarrage |
| `alfred/missions.py` | missions lancées depuis l'interface, une à la fois |
| `alfred/narration.py` | phrases affichées et prononcées par Alfred |
| `alfred/conversation.py` | conversation libre : contexte envoyé au modèle, réponse et action contrôlées |
| `alfred/static/index.html` | la structure de la page et de ses fenêtres |
| `alfred/static/css/` | l'apparence, en trois feuilles : la page, le poste d'Alfred, les fenêtres |
| `alfred/static/js/` | le comportement, un module par sujet : `alfred.js` (démarrage), `outils.js`, `voix.js`, `cadran.js`, `cas.js`, `moteur.js`, `mission.js`, `journal.js`, `fichiers.js` (la fenêtre des fichiers générés), `couleurs.js` (les couleurs du code qu'elle affiche), `commandes.js`, `conversation.js`, `reglages.js`, `adresses.js`, `redemarrage.js` (mise à jour installée, redémarrage), et une fenêtre par fichier (`smoke.js`, `audit.js`, `tension.js`, `synthese.js`, `propositions.js`, `batrang.js`, `bugs.js` pour les bugs à confirmer) |
| `Alfred.command` | lanceur d'Alfred pour macOS, en double-clic, dans une fenêtre de Terminal |
| `Alfred.bat` | lanceur d'Alfred pour Windows, en double-clic, dans une fenêtre d'invite de commandes qui reste ouverte en cas d'erreur |
| `Alfred.app` | Alfred en application macOS : serveur en arrière-plan, fenêtre dédiée, arrêt automatique |

## Dépannage

Pour un test qui se bloque, Alfred propose lui-même la solution, sous le verdict (voir [Les solutions en cas de pépin](#les-solutions-en-cas-de-pépin)). Ce tableau sert pour ce qui arrive avant ou autour d'un test.

| Message | Solution |
|---|---|
| `Clé GEMINI_API_KEY absente` | le fichier `.env` manque ou la clé n'est pas collée après `GEMINI_API_KEY=` |
| `Une mise à jour d'Alfred est installée` | les fichiers d'Alfred ont changé depuis son démarrage : clique sur « Redémarrer », la page revient toute seule. Sans ce bouton (Alfred lancé sans son veilleur), ferme-le puis relance-le |
| `Alfred n'est pas revenu` | le redémarrage n'a pas abouti : regarde la fenêtre du terminal, puis relance Alfred à la main |
| `Erreur API 404` | le modèle a été retiré : indique un modèle disponible dans `GEMINI_MODEL`, par exemple `gemini-3.8-flash` (liste sur Google AI Studio) |
| `La réponse du modèle est inutilisable` | le modèle a répondu dans un format inattendu (cela arrive avec les petits modèles) : relance la proposition, ou change de modèle |
| `Erreur API 429` ou `quota du jour épuisé` | quota de l'offre gratuite atteint. Quand Google indique un délai, l'agent patiente tout seul (3 fois au plus). Si c'est le quota du jour, il s'arrête et donne l'heure de renouvellement : en attendant, change de modèle avec `GEMINI_MODEL` dans `.env`, rejoue les cas déjà en mémoire ou utilise la démo sans IA |
| `Saisie refusée` ou `Adresse refusée` dans le rapport | le test est arrivé sur un site qui n'est pas écrit dans le cas (connexion par un autre site, paiement) : l'agent n'y tape rien. Si c'est voulu, écris l'adresse de ce site dans une étape du cas, par exemple « La connexion se fait sur https://login.exemple.fr » |
| Le test rejoue un ancien parcours | la mémoire garde le dernier parcours réussi : lance le cas avec `--sans-memoire` (ou la case « Ignorer la mémoire »), ou supprime son fichier dans `memoire/` |
| `CERTIFICATE_VERIFY_FAILED` (Mac) | Python installé depuis python.org n'a pas encore ses certificats : double-clique sur `Install Certificates.command` dans le dossier `Applications/Python 3.x` |
| `Executable doesn't exist` | lance `playwright install chromium` |
| `robot: command not found` | active l'environnement (`source .venv/bin/activate`), puis `pip install -r requirements.txt` |
| `SessionNotCreatedException` avec `robot` | Chrome n'est pas installé ou n'a pas pu démarrer : installe Google Chrome, ou essaie `--variable BROWSER:firefox` |
| Avec Chrome, un test Robot s'interrompt juste après la connexion | Chrome a affiché son alerte « mot de passe compromis » (mot de passe connu des fuites, comme `secret_sauce`). Les tests générés maintenant l'évitent : relance le cas pour régénérer un ancien fichier `.robot` |
| `Le port 8765 est déjà utilisé` | Alfred tourne déjà : ouvre http://127.0.0.1:8765, ou lance `python -m alfred --port 8766` |
| Alfred ne parle pas | clique d'abord dans la page (le navigateur bloque le son avant toute action), vérifie que « Voix activée » est allumé, et installe une voix française dans Réglages Système, Accessibilité, Contenu énoncé |
| Alfred répond qu'il lui faut une clé | une phrase qui n'est pas une commande simple part au modèle : ajoute `GEMINI_API_KEY` (ou `ANTHROPIC_API_KEY`) dans `.env`, puis relance Alfred. Sans clé, dis par exemple « lance la démo » |
| « Je n'ai pas pu consulter la documentation officielle » | l'ordinateur n'atteint pas playwright.dev, selenium.dev ou robotframework.org (pas de réseau, proxy d'entreprise) : les liens donnés restent bons, ouvre-les dans le navigateur |
| `Ajoute MOT_DE_PASSE_... dans le fichier .env` | le test généré tape un mot de passe qu'il lit dans `.env` : relance le cas avec l'agent (il l'y range), ou ajoute la ligne `MOT_DE_PASSE_...='...'` dans `.env` |
| `... n'est pas installé pour Playwright` | Firefox ou WebKit manque : lance la commande indiquée, par exemple `python -m playwright install firefox` |
| `Firefox ne sait pas émuler un téléphone` | choisis Chromium ou WebKit avec `--appareil`, ou Firefox sans appareil |
| Après une mise à jour, Alfred se comporte comme avant | relance Alfred : un onglet resté ouvert se recharge seul dès qu'il voit qu'Alfred a redémarré. Si une fenêtre d'Alfred est ouverte à ce moment-là, il demande de recharger la page (touche F5) |
| `Session « demo » introuvable` | dans Alfred, le cas qui l'enregistre est lancé d'abord, tout seul. Si ce message apparaît quand même (ligne de commande, ou aucun cas ne l'enregistre) : lance d'abord le cas qui contient la ligne « Enregistrer la session : demo », par exemple CT-95 avant CT-96 |
| La campagne s'arrête avec le code 4 | le quota du jour est épuisé : relance la même commande plus tard, elle reprend au cas interrompu (ou ajoute `--attendre`) |
| `openpyxl manque` | `pip install -r requirements.txt`, puis relance `python -m agent.squash` |
| `npx: command not found` | Newman a besoin de Node.js : installe-le depuis nodejs.org |
| Pas de bouton micro | la reconnaissance vocale dépend du navigateur : elle fonctionne dans Chrome, Safari peut demander d'activer la dictée de macOS, Firefox ne la propose pas |
| « Alfred.app ne peut pas être ouverte » | le projet a été téléchargé en .zip, pas avec `git clone` : clic droit sur `Alfred.app`, puis Ouvrir. Si macOS refuse encore, Réglages Système, Confidentialité et sécurité, « Ouvrir quand même » |
| Alfred.app ne fait rien | lis `~/Library/Logs/Alfred.log` (application Console) : l'erreur de démarrage d'Alfred y est écrite |
| `Environnement .venv introuvable dans ce dossier` (Alfred.bat) | l'environnement n'existe pas, ou `Alfred.bat` n'est pas dans le dossier du projet : reprends l'[installation sous Windows](#installation-windows) à l'étape 4, dans le dossier où se trouve `Alfred.bat` |
| `Global shortcuts directory is not on PATH` (installation de Python sous Windows) | sans gravité : ce dossier ne sert qu'à des raccourcis facultatifs, et les commandes `py` de l'[installation sous Windows](#installation-windows) fonctionnent sans lui |
| Windows demande une confirmation à l'ouverture d'`Alfred.bat` | le fichier vient d'un téléchargement : confirme. Si un antivirus ou une règle de l'entreprise le bloque, lance Alfred avec `.\.venv\Scripts\python.exe -m alfred` |

## Limites et pistes

Les limites de l'agent, relevées dans le code et, pour la plupart, vérifiées sur des pages de test. La [campagne terrain](../cas_de_test/terrain/campagne.md) les mesure sur de vrais sites.

**Ce que l'agent ne voit pas**

- Un composant fermé écrit directement dans le HTML (`<template shadowrootmode="closed">`), créé avant tout script : on ne peut pas l'ouvrir. Les autres composants fermés sont ouverts par un script lancé avant la page, ce que le rapport signale ; avec Robot Framework, ce script passe par une commande de Chrome (Chrome seulement).
- Plus de 6 cadres par page, ou un cadre imbriqué à plus de 3 niveaux. Les cadres de publicité et ceux de moins de 40 × 20 pixels sont ignorés exprès.
- Un onglet qui s'ouvre plus de 0,3 seconde après le clic n'est pas suivi tout seul : il figure dans la liste des onglets, et le modèle peut y passer (switch_tab).
- Au-delà de 80 éléments par page, et de 1 500 caractères de texte envoyés au modèle (600 par cadre). Les éléments à l'écran passent d'abord, et le modèle sait combien d'autres sont plus loin : il fait défiler la page pour les voir.
- Les images, les couleurs et le canvas ne se mesurent pas : Oracle les regarde, et c'est un avis d'IA.
- Un bandeau de cookies dans un cadre n'est accepté par le programme que si le cadre se présente comme un outil de consentement (id, nom, titre ou adresse) : sinon, l'agent le voit comme un cadre, et le modèle peut l'accepter lui-même.

**Ce que l'agent ne sait pas faire**

- Passer une authentification HTTP du navigateur.
- Glisser-déposer d'un cadre à un autre, ou dessiner (une signature, un tracé sur un canvas).
- Joindre un fichier qui n'est pas dans le dossier `donnees_de_test/`.

**Fiabilité et industrialisation**

- Le programme ne comprend pas une phrase. Il retrouve les textes cités entre guillemets, pas ce que la ligne en dit : pour « Le message « Merci » s'affiche en rouge », il retrouve « Merci » et ne sait rien de la couleur ; pour « l'ordre est « A », puis « B » », retrouver « A » et « B » lui suffit, dans n'importe quel ordre. Pour un résultat attendu sans guillemets ni nombre, il s'en remet à l'IA, qui dit quelle vérification le prouve : le rapport compte ces résultats à part.
- Un résultat attendu qui cite un texte absent de la page à la fin (le bouton cliqué, une valeur saisie puis effacée) ne peut pas être prouvé : le test reste BLOQUÉ. Le rapport dit quel texte manque, et la ligne se réécrit.

- Un id généré est écarté s'il contient 4 chiffres de suite ou 8 caractères hexadécimaux (« ember1234 », « a3f9c2e1b7 ») ; un id généré plus discret devient le sélecteur, et la mémoire comme les tests générés cassent au chargement suivant.
- Un champ sans attribut, sans texte et sans libellé est désigné par sa classe, ou à défaut sa balise, et son rang : c'est fragile pour les tests rejoués.
- Une donnée que le site génère (code à usage unique, numéro de commande) se vérifie par son format, avec un motif. Un code reçu par e-mail ou par SMS reste hors de portée de l'agent.
- Une session garde les cookies et le stockage local : une connexion qui tient à autre chose (sessionStorage, certificat client) est à refaire, et une session expire comme sur le site. Rien ne nettoie les données créées par les tests.
- Firefox n'émule pas de téléphone (limite de Playwright), et les tests Robot Framework n'émulent un téléphone qu'avec Chrome. WebKit est le moteur de Safari, pas Safari lui-même.
- La collection Postman ne reprend que les appels faits par la page (50 au plus), et ses tests vérifient le statut et les champs des réponses, pas leurs valeurs. Une API appelée par le serveur du site, hors du navigateur, n'y figure pas.
- L'import Squash TM est un fichier à importer, pas une synchronisation : un cas modifié se réimporte (action C, création), sans jeux de données ni exigences liées.
- 20 actions au plus par cas, arrêt après 3 erreurs de suite. La première exécution d'un cas coûte un appel au modèle par action, soit une douzaine pour un cas de 10 étapes. Les suivantes n'en coûtent aucun, grâce à la mémoire, tant que le site ne change pas.
- L'analyse d'un site suit les liens : sur une application monopage, où la navigation passe par des boutons, elle voit surtout la page d'arrivée et celle qui suit la connexion.

**Données sensibles**

- Les mots de passe de test sont rangés en clair dans le fichier `.env` (exclu de Git), comme les clés d'API. Un mot de passe écrit sans guillemets, ou sur une ligne qui ne parle pas de mot de passe, n'est pas reconnu : il part alors au modèle comme le reste du cas.
- Le bandeau de cookies est accepté, jamais refusé : les traceurs du site sont actifs pendant le test. Chaque test repart d'un navigateur neuf, qui les oublie, sauf ceux d'une session enregistrée.
- Les tests Robot Framework ne bloquent les publicités qu'avec Chrome : avec Firefox, une publicité plein écran peut couvrir la page.
- Le masquage ne voit pas un nom au milieu d'une phrase (« commande de Jean Dupont expédiée »), ni une adresse sans numéro de voie. Le texte du cas, identifiants compris (mais sans ses mots de passe), part chez le fournisseur du modèle. Sur la capture qu'Oracle reçoit, seules les données que le texte masque sont cachées : un nom dans une image, ou écrit en dehors du texte de la page (canvas), reste visible.

**Nouveau en version 0.25** : du site inconnu au premier test. « Préparer le premier test » rédige les cas de la user story la plus importante, les enregistre et ouvre le premier, avec son coût écrit avant le clic. Chaque critère d'acceptation a son cas, ou Alfred dit lesquels n'en ont pas et les redemande. L'analyse relève les écrans des applications monopage. Le mot de passe donné pour l'analyse peut servir aux tests du site, si tu le demandes (voir [Proposer des user stories et des cas de test](#proposer-des-user-stories-et-des-cas-de-test)).

**Nouveau en version 0.24** : des verdicts plus justes. Un échec se prouve par un résultat attendu trouvé faux : une vérification en échec sur un texte que l'IA a inventé ne condamne plus le cas, et un « échec » conclu alors que tout est prouvé est refusé (voir [Ce qui prouve un résultat attendu](#ce-qui-prouve-un-résultat-attendu)). Alfred ouvre les sites dans la même langue, fenêtre visible ou cachée (voir [Navigateurs et appareils](#navigateurs-et-appareils)). Le titre d'un cas n'est plus pris pour une étape qui tape un mot de passe.

**Nouveau en version 0.23** : la page se prend en main plus vite. « Tester un nouveau site » est en haut de la colonne des cas. Le modèle se choisit dans la fenêtre des propositions. Une sélection cliquée deux fois n'est enregistrée qu'une fois, et deux enregistrements ne reçoivent plus le même numéro. Sous un cas, chaque accès à donner porte son nom, l'identifiant se tape en clair, et un accès déjà enregistré se change depuis la page (voir [Déclarer un mot de passe](#déclarer-un-mot-de-passe)).

**Nouveau en version 0.22** : un cas proposé ne se joue plus avec des trous. Le mot de passe que l'IA ne connaît pas devient un secret du site (`{secret:MOT_DE_PASSE_SITE}`), qu'Alfred demande sous le cas. Les autres blancs entre chevrons (« <bouton de création> ») sont signalés dans la fenêtre des propositions, et un cas qui en garde n'est pas lancé : Alfred dit lesquels compléter. L'agent ne tape plus un repère que rien ne remplace. Le détecteur de mots de passe ne prend plus pour un mot de passe l'identifiant du compte, une adresse e-mail ou un libellé cité par un résultat attendu ; sur une ligne à plusieurs champs, il cache celui qu'on tape dans le champ du mot de passe.

**Nouveau en version 0.21** : un mot de passe se déclare sans s'écrire dans le cas. Dans « Saisir {secret:RECETTE} dans le champ Mot de passe », la valeur vit dans la variable `ALFRED_SECRET_RECETTE` du fichier `.env`, ou tu la donnes dans la page d'Alfred quand il la demande. Ni le cas, ni l'IA, ni le rapport, ni les tests générés ne la voient (voir [Déclarer un mot de passe](#déclarer-un-mot-de-passe)). Alfred prévient aussi quand une étape semble taper un mot de passe que rien ne cache, et un seul détecteur sert maintenant à l'agent et à la conversation. Côté projet : les tests tournent aussi sous Python 3.10, un linter relit le code à chaque push, la couverture s'affiche, et les versions des dépendances sont figées (voir [Tests du projet](#tests-du-projet)).

**Nouveau en version 0.20** : la campagne « pièges », quinze cas dont la bonne réponse est un échec et cinq témoins, sur une librairie du site de démo (voir [La campagne « pièges »](#la-campagne--pièges-)). En l'écrivant, trois façons de tricher sont apparues, et sont fermées : un texte presque juste, un état sans rapport (une case « active » pour une case « cochée »), et l'état d'un élément toujours là pour un résultat qui attend sa disparition.

**Nouveau en version 0.19** : un « Réussi » se prouve résultat par résultat. Chaque ligne de « Résultats attendus » doit avoir sa vérification vraie, et chaque texte entre guillemets doit être retrouvé. Sinon le test est BLOQUÉ, et le rapport a un tableau « Résultats attendus » qui dit ce qui est prouvé, par quoi, et ce qui manque (voir [Ce qui prouve un résultat attendu](#ce-qui-prouve-un-résultat-attendu)). Les scores publiés plus haut ont été mesurés avant ce durcissement.

**Nouveau en version 0.18** : quatre portes fermées après une relecture du code. Dans la conversation, une adresse que tu n'as pas donnée n'est plus lancée ni analysée sans ton accord. Les captures du rapport couvrent le mot de passe quand la page l'affiche. Le fichier `.env` n'a plus qu'une écriture, verrouillée. Et une vérification vide n'est plus comptée comme vraie.

**Nouveau en version 0.17** : après une chasse de Batrang, tu décides de chaque bug à confirmer. Trois boutons : « Rejouer » (la variante seule, fenêtre visible), « Confirmer » (le bug devient un de tes cas de test, et son exécution rejoint tes résultats) et « Fausse piste » (voir [Après la chasse : confirmer un bug](#après-la-chasse--confirmer-un-bug)).

**Nouveau en version 0.16** : le point pour le PO. La décision, la part des cas réussis, la tendance et chaque question avec la capture de l'échec, sur une page qui s'ouvre dans Alfred, et en PDF à joindre à un mail (voir [Le point pour le PO](#le-point-pour-le-po)).

**Nouveau en version 0.15** : Oracle regarde les pages pendant l'analyse d'un site, et ses constats rejoignent le relevé (voir [Proposer des user stories et des cas de test](#proposer-des-user-stories-et-des-cas-de-test)). Un site qui ne s'ouvre pas arrête le test tout de suite, avec la solution qui convient. Et Alfred se redémarre depuis sa page pour charger une mise à jour.

**Nouveau en version 0.14** : les solutions en cas de pépin. À la fin d'une mission bloquée ou en échec, Alfred dit ce qui a coincé et ce qu'il propose, avec un bouton « Appliquer » quand un réglage de la relance suffit (voir [Les solutions en cas de pépin](#les-solutions-en-cas-de-pépin)).

**Nouveau en version 0.13** : Oracle est le seul œil. La vision (une capture envoyée au pilote à chaque tour, ou jointe à l'analyse d'un site) est retirée, avec sa case, l'option `--vision` et le réglage `AGENT_VISION`. La fiche d'anomalie existe en page, et les fenêtres des fichiers générés donnent leur mode d'emploi et la commande qui les lance.

**Nouveau en version 0.12** : deux agents IA de plus, Oracle, l'agent de vision, et Batrang, le chasseur de bugs.

**Nouveau en version 0.11** : Alfred en application Mac (`Alfred.app`), avec sa fenêtre dédiée, le bouton Quitter et l'arrêt automatique quand sa fenêtre est fermée.

**Nouveau en version 0.10** : la campagne en une commande, avec reprise après le quota, et la relance des tests en échec à la voix ; la donnée unique à chaque exécution (`{unique}`) et les sessions réutilisées ; Firefox, WebKit et les téléphones émulés ; les localisateurs recommandés par Playwright dans le test pytest ; la collection Postman des appels d'API, rejouée par Newman ; l'import dans Squash TM ; les publicités bloquées, le bandeau de cookies dans un cadre, les éléments à l'écran d'abord, la capture masquée de la vision et la vérification « absent » dans les cadres pour les tests générés ; la documentation de Postman, d'Appium et de pytest-bdd pour Alfred.

**Nouveau en version 0.9** : les mots de passe jamais envoyés au modèle ni écrits dans les fichiers produits, et le masquage des noms et des adresses postales.

**Nouveau en version 0.8** : les touches du clavier, le survol, le double-clic, le clic droit, le défilement, le nouvel onglet, le fichier joint, le glisser-déposer et les composants web fermés, pour l'agent comme pour les tests générés.

**Nouveau en version 0.7** : le bandeau de cookies accepté par le programme, sans IA, et par les tests générés.

**Nouveau en version 0.6** : les réponses tirées de la documentation officielle, pour les questions à Alfred comme pour les erreurs techniques dans la fiche d'anomalie.

**Levées en version 0.5** : les iframes, le Shadow DOM ouvert, les listes déroulantes faites de div, les éditeurs riches (contenteditable), les champs dont le libellé n'est pas relié par for/id, les fenêtres JavaScript (alert, confirm, prompt), l'attente d'un chargement lent (action `wait`, 30 secondes au plus) et la vérification d'un format (motif). Les données personnelles de la page sont aussi masquées avant l'envoi au modèle.

Pistes : lire un export Squash TM pour en lancer les cas, tester une application mobile native avec Appium, générer aussi les tests au format pytest-bdd.

## Licence

MIT
