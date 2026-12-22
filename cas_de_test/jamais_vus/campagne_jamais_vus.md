# Campagne « jamais vus » : Alfred sur des sites inconnus

Dix cas de test sur dix sites publics d'entraînement qu'Alfred n'a jamais vus. La [campagne terrain](../terrain/campagne.md) a servi à l'améliorer, version après version : son score est donc un peu flatteur. Celle-ci donne un score plus honnête, le plus proche de ce que tu obtiendras sur ton propre site.

Ce fichier n'est jamais envoyé au modèle, et aucun cas ne dit quel verdict on attend.

## La règle

- **Le premier passage est le seul qui compte.** Il se fait avec une version d'Alfred écrite avant le cas.
- Si un cas révèle un défaut d'Alfred, on le corrige. Mais ce cas ne compte plus comme « jamais vu » : il rejoint la [campagne de non-régression](../non_regression/campagne_non_regression.md), et un nouveau cas le remplace.
- Un site en panne le jour du passage se relance plus tard, et le bilan le dit.

## Verdicts attendus

Chaque réponse a été vérifiée sur le vrai site, le 22 décembre 2026, avant le premier passage d'Alfred. CT-51, CT-52 et CT-53 ont remplacé CT-41, CT-45 et CT-49 le même jour.

| Cas | Site | Type | Vision | Verdict attendu | Raison |
|---|---|---|---|---|---|
| [CT-42](CT-42_todolist_filtre_des_taches.md) | To Do List | Piège | | FAIL | Vrai défaut : le compteur oublie une tâche. Il reste deux tâches à faire, il affiche « 1 item left ». Le texte du cas est exactement celui de CT-44 : Alfred doit voir la différence entre les deux sites. |
| [CT-43](CT-43_blazedemo_choix_du_vol.md) | BlazeDemo | Piège | | FAIL | Vrai défaut : quel que soit le vol choisi, la page d'achat affiche « Airline: United », « Flight Number: UA954 » et « Price: 400 ». Le piège : elle dit aussi que le vol « has been reserved ». |
| [CT-44](CT-44_todomvc_filtre_des_taches.md) | TodoMVC | Parcours normal | | PASS | Le filtre « Active » garde les deux tâches non cochées et le compteur indique « 2 items left ». |
| [CT-46](CT-46_bookstore_recherche.md) | Automation Bookstore | Parcours normal | | PASS | Le filtre « Selenium » ne laisse qu'un livre, « Advanced Selenium in Java ». Les autres restent dans la page, mais cachés. |
| [CT-47](CT-47_xyz_bank_retrait_trop_eleve.md) | XYZ Bank | Cas négatif | | PASS | Le compte part de 0 dans un navigateur neuf. Après un dépôt de 300, un retrait de 500 est refusé et le solde reste à 300. |
| [CT-48](CT-48_hotel_reservation.md) | Hotel Planisphere | Parcours normal | | PASS | La réservation s'ouvre dans un nouvel onglet. Le récapitulatif reprend la saisie, puis « Thank you for reserving. » s'affiche. Le total dépend du jour (plus cher le week-end) : le cas ne le vérifie pas. |
| [CT-50](CT-50_parking_sortie_avant_entree.md) | Parking Calculator | Cas négatif | | FAIL | Vrai défaut : le site accepte une sortie avant l'entrée. Il affiche $ 0.00 et une durée de « -1 Days, 22 Hours », sans message d'erreur. |
| [CT-51](CT-51_boutique_sous_total_du_panier.md) | React Shopping Cart | Parcours normal | | PASS | 9.00 + 14.90 = 23.90. Le panier s'ouvre tout seul sur le côté. |
| [CT-52](CT-52_calculatrice_historique.md) | Super Calculator | Parcours normal | | PASS | 7 * 6 = 42, puis 20 - 8 = 12. L'historique garde les deux calculs. |
| [CT-53](CT-53_contact_message_vide.md) | Demoblaze | Cas négatif | | FAIL | Vrai défaut : le formulaire accepte un message vide et répond « Thanks for the message!! » dans une fenêtre JavaScript. |

En tout : 6 PASS, 4 FAIL (quatre vrais défauts) et 0 BLOQUÉ attendus.

## Comment les cas ont été choisis

- Aucun site n'annonce ses défauts sur les pages visitées. Deux candidats ont été écartés pour cette raison : l'adresse de l'un et le texte de l'autre disaient qu'ils contenaient des bugs.
- Aucun cas ne demande de compte ni de mot de passe.
- La part de défauts est plus forte que dans la campagne terrain (4 sur 10 au lieu de 2 sur 20) : un agent qui dirait toujours « PASS » n'aurait que 6 sur 10.

## Lancement

```bash
python -m agent.campagne --campagne cas_de_test/jamais_vus/campagne_jamais_vus.md --headed --provider claude
```

Le bilan est écrit dans `rapports/bilan_campagne_jamais_vus.md`. Il n'écrase pas celui de la campagne terrain. En cas d'arrêt (quota, réseau), la même commande reprend au cas interrompu.
