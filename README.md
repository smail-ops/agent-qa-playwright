# Alfred, l'agent IA qui teste des sites web

![Tests](https://github.com/smail-ops/agent-qa-playwright/actions/workflows/tests.yml/badge.svg)

Tu écris un cas de test en français. Alfred ouvre un vrai navigateur, clique, vérifie, prend des captures et te rend un rapport.

Il te donne aussi des tests automatisés, que tu rejoues ensuite **sans IA** : gratuits, rapides, toujours pareils.

![Alfred à la fin d'un test réussi](docs/alfred.png)

## Ce qu'il fait

| Ton besoin | Avec Alfred | IA |
|---|---|---|
| Exécuter un cas de test | **Lancer la mission** : il suit les étapes et vérifie chaque résultat attendu | oui |
| Savoir si un site tient debout | **Smoke test** : les pages répondent ? des erreurs ? | oui |
| Savoir ce qui a changé depuis hier | **Audit** : vitesse, API, accessibilité, pannes, aspect des pages | non |
| Savoir combien d'utilisateurs il supporte | **Test de tension** : de 1 à 100 utilisateurs en même temps | non |
| Savoir si un test est fiable | **Test de stabilité** : le même test, 3 à 10 fois de suite | presque pas |
| Chercher les bugs autour d'un cas | **Batrang** : une seconde IA écrit des variantes (champ vide, valeur limite...), l'agent les joue. Tu décides de chaque bug : le rejouer, le confirmer (il devient un cas de test) ou l'écarter | oui |
| Savoir si on peut livrer | **Point pour le chef de projet** : un feu vert, orange ou rouge, les questions pour le PO et ce qu'il reste à traiter. Pour le PO : une page avec chiffres, tendance et captures, et son PDF | non |
| Partir d'une page blanche | **Proposer** : il lit le site, Oracle regarde ses pages, et il écrit les user stories et les cas de test | oui |

Quand un test échoue, il rédige la fiche d'anomalie. Et tu peux lui parler : « pourquoi le dernier test a échoué ? »

Il règle ses problèmes lui-même. Un résultat qui ne se vérifie qu'à l'œil (une image cassée, une couleur) ? Il le fait regarder par **Oracle**, son second agent IA, au lieu de s'arrêter sur « je ne vois pas l'écran ». Un cas qui reprend une session pas encore enregistrée ? Il lance d'abord le cas qui l'enregistre.

Et quand un test se bloque (trop d'actions, quota épuisé, réseau coupé, clic qui échoue), il dit ce qui a coincé et **propose une solution**. Tu cliques sur « Appliquer », il relance avec le bon réglage. Si le site ne s'ouvre pas, il s'arrête tout de suite, sans appeler l'IA, et te dit quoi vérifier.

Une mise à jour installée ? Alfred l'annonce, et le bouton « Redémarrer » la charge sans passer par le terminal.

## Essaie-le en 5 minutes, sans clé d'API

Il te faut Python 3.10 ou plus.

**Mac ou Linux**

```bash
git clone https://github.com/smail-ops/agent-qa-playwright.git
cd agent-qa-playwright
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m alfred
```

**Windows** (PowerShell, dans le dossier du projet)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\Alfred.bat
```

Alfred s'ouvre dans ton navigateur. Choisis **CT-00**, puis **Démo sans IA**, et lance la mission.

Envie de le voir trouver un bug ? Choisis **CT-90**, garde **Démo sans IA**, et clique sur **Batrang : chasser les bugs**. Trois variantes se jouent sur le site de démo, et la première trouve un vrai défaut : la commande passe sans code postal. Clique ensuite sur **Décider des bugs** : tu peux rejouer la variante, la confirmer ou l'écarter.

Pour tester un vrai site avec l'IA, copie `.env.example` en `.env` et colle ta clé Gemini (gratuite) ou Claude (payante). Bloqué ? Le [pas à pas est dans le guide](docs/GUIDE.md#installation-windows).

## Un cas de test, ça ressemble à ça

```markdown
# CT-02 Connexion refusée pour un utilisateur bloqué
URL : https://www.saucedemo.com/

## Étapes
1. Saisir « locked_out_user » dans le champ Username
2. Saisir « secret_sauce » dans le champ Password
3. Cliquer sur Login

## Résultats attendus
- Le message « Sorry, this user has been locked out. » s'affiche
- L'URL ne contient pas « inventory »
```

C'est tout. Pas de code.

## Ce que tu récupères

- un rapport à lire comme une page : verdict, chiffres, temps de chaque étape, une capture par étape
- un test **pytest** et un test **Robot Framework** prêts à rejouer
- un scénario **Gherkin**
- une collection **Postman**, si la page appelle une API
- un fichier d'import **Squash TM**

L'audit te rend une note par sujet, et te dit ce qui a changé depuis la dernière fois :

![Le résultat d'un audit](docs/audit.png)

Et pour celui qui décide, une page suffit. Le point pour le chef de projet relit les résultats et propose un feu, sans IA. Il liste les questions à poser au PO :

![Le point pour le chef de projet, sur une boutique d'exemple](docs/point_de_recette.png)

Sur plusieurs jours, la même page montre la tendance, les cas dont le verdict change et les cas les plus longs. Les deux images viennent d'une boutique inventée pour l'exemple :

![La tendance sur plusieurs jours de tests](docs/point_de_recette_tendance.png)

Le PO a sa page à lui, sans la partie technique : la décision, la part des cas réussis, la tendance, et chaque question avec la capture de l'échec. Elle se lit dans Alfred, ou se joint à un mail en PDF ([le point pour le PO](docs/GUIDE.md#le-point-pour-le-po)).

## Pourquoi lui faire confiance

**L'IA propose, le code vérifie.** Une IA se trompe, alors elle ne décide jamais du verdict.

- Une vérification échoue ? Le test est en échec, même si l'IA dit le contraire.
- Un résultat attendu sans vérification qui le prouve ? Pas de « réussi ». Le test est bloqué, et le rapport dit ce qui manque.
- Chaque texte que tu écris entre guillemets dans un résultat attendu doit être retrouvé dans la page par une vérification du programme. L'IA ne peut pas dire à sa place qu'il y est.
- L'IA ne voit pas les mots de passe de tes cas de test. Écris `{secret:NOM}` dans le cas : la valeur reste dans ton fichier `.env`, hors du cas et hors du rapport. Les e-mails, téléphones et cartes affichés sur la page sont masqués.
- L'IA ne sort pas de son terrain. Hors des sites écrits dans le cas de test, elle n'ouvre aucune adresse et ne tape rien : c'est le code qui refuse, pas une consigne.
- Dans la conversation, une adresse que tu n'as pas donnée n'est ni lancée ni analysée : Alfred te la montre et attend ton accord.
- Oracle, l'agent qui regarde l'écran, n'a pas de mains : il ne clique pas et ne saisit rien. Il ne reçoit que la capture, données personnelles cachées, et la phrase à vérifier. Une case l'interdit pour une application confidentielle. Tu peux revoir chaque capture qu'il a reçue.
- Plus de 1 700 tests automatiques vérifient Alfred lui-même.

## Son score

20 cas sur 5 sites d'entraînement, avec la bonne réponse écrite à l'avance. Lancés le 22 décembre 2026 avec Claude Haiku 5.5 :

| | |
|---|---|
| Verdicts justes | **17 sur 20** |
| « Réussi » annoncé à tort | **0** |
| Appels à l'IA | 149, soit 7 ou 8 par cas |
| Durée | 7 minutes |

Les 3 écarts viennent du même site, ParaBank, qui affichait sa propre erreur interne ce jour-là. Sur les 4 autres, c'est 16 sur 16.

Ces 20 cas ont aussi servi à améliorer Alfred. J'ai donc fait une [deuxième mesure](cas_de_test/jamais_vus/campagne_jamais_vus.md) le même jour, sur 10 sites qu'il n'avait jamais vus, au premier passage :

| | Claude Haiku 5.5 | Claude Opus 5.6 |
|---|---|---|
| Verdicts justes | **7 sur 10** | **8 sur 10** |
| « Réussi » annoncé à tort | **0** | **0** |
| Appels à l'IA | 104 | 93 |
| Durée | 4 min 31 s | 4 min 09 s |

Les cas ratés venaient d'Alfred : des boutons qu'il ne voyait pas, une longue page qu'il ne lisait pas en entier, un bouton radio caché sous son libellé. C'est corrigé. Nouvelle mesure le 23 décembre, avec Claude Haiku 5.5 :

| | |
|---|---|
| Trois sites neufs, au premier passage | **3 sur 3** |
| Les trois cas corrigés, rejoués | **3 sur 3** |
| Les sept autres cas, rejoués | **7 sur 7** |
| « Réussi » annoncé à tort | **0** |

[Le détail, cas par cas](docs/GUIDE.md#la-campagne--jamais-vus-).

Ces mesures datent d'avant la version 0.19, qui exige une preuve pour chaque résultat attendu. Elles sont à refaire avec cette règle.

« 0 réussi à tort » ne repose ici que sur six cas dont la bonne réponse est un échec : c'est peu. Une troisième campagne, [« pièges »](cas_de_test/pieges/campagne_pieges.md), en ajoute quinze, sur un site de démo où les défauts sont semés exprès. Elle n'a pas encore été mesurée avec un modèle.

## Ses limites

- Il ne remplace pas un testeur. Il enlève le répétitif.
- L'audit repère une partie des défauts d'accessibilité. Il ne prouve pas que le site est conforme au RGAA.
- Le test de tension peut faire tomber un site. **Ne le lance jamais sans l'accord écrit de son responsable.**
- Pas d'applications mobiles natives pour l'instant.

La liste complète est [dans le guide](docs/GUIDE.md#limites-et-pistes).

## Pour aller plus loin

- [Comment ça marche](docs/GUIDE.md#comment-ça-marche)
- [Écrire un cas de test](docs/GUIDE.md#écrire-un-cas-de-test)
- [Les garde-fous](docs/GUIDE.md#les-garde-fous)
- [La campagne de 20 cas sur 5 sites](docs/GUIDE.md#la-campagne-terrain)
- [Le point pour le chef de projet](docs/GUIDE.md#le-point-pour-le-chef-de-projet)
- [Le code, fichier par fichier](docs/GUIDE.md#structure-du-code)
- [Un exemple de rapport](docs/exemple-demo/rapport.md)

Fait avec Python, Playwright, Gemini et Claude. Licence MIT.
