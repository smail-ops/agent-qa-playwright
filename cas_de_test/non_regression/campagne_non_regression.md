# Campagne de non-régression : les défauts corrigés le restent

Ces cas ont été écrits pour la [campagne « jamais vus »](../jamais_vus/campagne_jamais_vus.md) et ont révélé un défaut d'Alfred. Le défaut est corrigé : on les rejoue pour vérifier qu'il ne revient pas.

Ce fichier n'est jamais envoyé au modèle.

## Verdicts attendus

| Cas | Site | Type | Visuel | Verdict attendu | Raison |
|---|---|---|---|---|---|
| [CT-41](CT-41_toolshop_tri_par_prix.md) | Toolshop | Parcours normal | | PASS | Le tri par prix croissant commence à $3.55 et monte. La page suit la langue du navigateur : la liste dit « Prix (Bas - Élevé) » ou « Price (Low - High) ». |
| [CT-45](CT-45_coffee_cart_commande.md) | Coffee Cart | Piège | | PASS | 10 + 19 + 7 = 36. Au troisième café, une offre pour un Mocha à $4 s'affiche : il faut la refuser. Les tasses sont des dessins faits de div, pas des boutons. |
| [CT-49](CT-49_sweetshop_total_avec_livraison.md) | Sweet Shop | Parcours normal | | FAIL | Vrai défaut : 1.00 + 1.00 + 1.50 + 1.99 = 5.49, mais le total devient « £NaN » dès qu'on choisit la livraison payante. |

En tout : 2 PASS, 1 FAIL.

## Ce qui a été corrigé

| Cas | Ce qui bloquait | Correctif |
|---|---|---|
| CT-41 | L'IA ne recevait que le début de la page : de longs filtres cachaient les prix, même après défilement. | Sur une longue page, elle reçoit aussi le texte affiché à l'écran et juste en dessous. |
| CT-45 | Les tasses réagissent au clic sans que rien dans la page ne l'indique. | Alfred repère les éléments qui écoutent le clic. |
| CT-49 | Les boutons « Add to Basket » sont des liens sans adresse, et les seize se ressemblent. | Alfred voit ces liens et précise à quel article chacun appartient. |
| CT-49 | Le bouton radio « Standard Shipping » est invisible, caché sous son libellé : le clic était refusé, et un petit modèle se bloquait après trois essais. | Alfred clique sur le libellé, comme un utilisateur. Une erreur de clic dit maintenant ce qui gêne. |

## Lancement

```bash
python -m agent.campagne --campagne cas_de_test/non_regression/campagne_non_regression.md --headed --provider claude
```
