# Rapport : CT-00 Démo locale : connexion et panier

| | |
|---|---|
| Statut | **✅ PASS** |
| Modèle | scripted (scénario simulé) |
| Appels au modèle | aucun (démo sans IA) |
| Oracle | n'a pas regardé l'écran : aucune capture n'est partie à l'IA |
| Navigateur | Chromium 158.0.8127.107 |
| Date | 22/12/2026 16:32 |
| Durée | 1 s |
| Actions | 8 |

**Conclusion :** Connexion réussie et produit ajouté au panier

## Résultats attendus

| N° | Résultat attendu | État | Preuve |
|---|---|---|---|
| 1 | L'URL contient « inventory » | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 5) |
| 2 | La page « Produits » s'affiche | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 6) |
| 3 | Le panier indique « Panier (1) » | ✅ Prouvé | Texte du cas retrouvé par le programme (étape 8) |

## Étapes

| N° | Action | Cible | Résultat | Raison donnée par l'agent | Capture |
|---|---|---|---|---|---|
| 1 | goto | « http://localhost:8000/index.html » | OK | Ouverture de l'URL indiquée dans le cas de test | [voir](captures/etape-01.png) |
| 2 | fill | `#user-name` ← « standard_user » | OK | Étape 1 : saisie de l'identifiant | [voir](captures/etape-02.png) |
| 3 | fill | `#password` ← « [mot de passe] » | OK | Étape 2 : saisie du mot de passe | [voir](captures/etape-03.png) |
| 4 | click | `[data-test="login-button"]` | OK | Étape 3 : clic sur Connexion | [voir](captures/etape-04.png) |
| 5 | check_url | « inventory » | ✅ vérifié | Résultat attendu : page des produits | [voir](captures/etape-05.png) |
| 6 | check_text | « Produits » (titre) | ✅ vérifié | Résultat attendu : titre Produits visible | [voir](captures/etape-06.png) |
| 7 | click | `button:has-text("Ajouter au panier")` (n°1) | OK | Étape 4 : ajout du premier produit | [voir](captures/etape-07.png) |
| 8 | check_text | « Panier (1) » | ✅ vérifié | Résultat attendu : compteur du panier à 1 | [voir](captures/etape-08.png) |

## Vérifications

- ✅ L'URL contient « inventory »
- ✅ Titre « Produits » présent
- ✅ Texte « Panier (1) » présent

## Tests générés

Ils rejouent les actions réussies de l'agent, sans IA :

- [`test_ct_00_demo_locale_connexion_et_panier.py`](test_ct_00_demo_locale_connexion_et_panier.py) : pytest et Playwright
- [`ct_00_demo_locale_connexion_et_panier.robot`](ct_00_demo_locale_connexion_et_panier.robot) : Robot Framework et Selenium
- [`ct_00_demo_locale_connexion_et_panier.feature`](ct_00_demo_locale_connexion_et_panier.feature) : scénario Gherkin en français (BDD), à lire ou à reprendre dans Squash TM ou Cucumber
- [`ct_00_demo_locale_connexion_et_panier_bdd.robot`](ct_00_demo_locale_connexion_et_panier_bdd.robot) : le scénario Gherkin, exécutable avec Robot Framework

```
pytest test_ct_00_demo_locale_connexion_et_panier.py
robot ct_00_demo_locale_connexion_et_panier.robot
robot ct_00_demo_locale_connexion_et_panier_bdd.robot
```

## Cas de test exécuté

```markdown
# CT-00 Démo locale : connexion et panier
URL : http://localhost:8000/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant
2. Saisir « [mot de passe] » dans le champ Mot de passe
3. Cliquer sur Connexion
4. Ajouter le premier produit au panier

## Résultats attendus
- L'URL contient « inventory »
- La page « Produits » s'affiche
- Le panier indique « Panier (1) »
```
