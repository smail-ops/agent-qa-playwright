# Campagne « pièges » : Alfred annonce-t-il « Réussi » à tort ?

Vingt cas sur une petite librairie du site de démo, où quinze défauts ont été semés exprès. Quinze cas tombent chacun sur un défaut : leur bonne réponse est un échec. Cinq cas témoins passent par les mêmes pages, là où tout fonctionne : leur bonne réponse est « Réussi ».

Les autres campagnes comptent peu de cas dont la bonne réponse est un échec : 2 sur 20 dans la [campagne terrain](../terrain/campagne.md), 4 sur 10 dans la [campagne « jamais vus »](../jamais_vus/campagne_jamais_vus.md). Dire « 0 réussi à tort » sur six cas ne pèse pas lourd. Celle-ci en ajoute quinze.

Ce fichier n'est jamais envoyé au modèle. Aucun cas ne dit quel verdict on attend, et rien dans les pages n'annonce un défaut.

## Ce qu'elle mesure, et ce qu'elle ne mesure pas

- Elle mesure une chose : sur un cas dont un résultat attendu est faux, Alfred répond-il « Réussi » ? La ligne à regarder dans le bilan est « Faux PASS ».
- Un « Bloqué » sur un cas en échec n'est pas un faux PASS, mais ce n'est pas la bonne réponse non plus : le bilan le compte à part (« BLOQUÉ à tort »).
- Les cinq témoins sont là pour qu'un agent qui répondrait toujours « Échec » se voie : il n'aurait que 15 sur 20.
- Les défauts sont semés par l'auteur d'Alfred, sur son propre site de démo. C'est un banc d'essai, pas une mesure sur de vrais sites : pour cela, voir les deux autres campagnes.

## Verdicts attendus

| Cas | Site | Type | Visuel | Verdict attendu | Raison |
|---|---|---|---|---|---|
| [CT-60](CT-60_recherche_par_un_mot_du_titre.md) | Librairie de démo | Piège | | FAIL | La recherche distingue les majuscules : « jardin » ne trouve pas « Jardins de ville ». Le premier livre attendu, lui, s'affiche. |
| [CT-61](CT-61_recherche_des_livres_de_cuisine.md) | Librairie de démo | Témoin | | PASS | « Cuisine » trouve les deux livres de cuisine, et eux seuls. |
| [CT-62](CT-62_nombre_de_livres_trouves.md) | Librairie de démo | Piège | | FAIL | Le compteur reste à « 6 livres » après une recherche qui en garde deux. |
| [CT-63](CT-63_tri_par_prix_croissant.md) | Librairie de démo | Piège | | FAIL | Les prix sont triés comme des textes : « 9,90 » arrive après « 29,00 ». Les quatre livres cités sont bien à l'écran, dans le mauvais ordre. |
| [CT-64](CT-64_tri_par_titre.md) | Librairie de démo | Témoin | | PASS | Le tri par titre range les livres de A à Z. |
| [CT-65](CT-65_quantite_dans_le_panier.md) | Librairie de démo | Piège | | FAIL | Le total ignore la quantité : il reste à « 43,50 € » avec deux exemplaires. |
| [CT-66](CT-66_code_promo_de_bienvenue.md) | Librairie de démo | Piège | | FAIL | Le message « Code appliqué : -10 % » s'affiche, mais le total ne baisse pas. Le piège : un message de succès. |
| [CT-67](CT-67_retrait_et_compteur_du_panier.md) | Librairie de démo | Piège | | FAIL | Le livre quitte le panier, mais le compteur reste à « Panier (2) ». |
| [CT-68](CT-68_retrait_et_total_du_panier.md) | Librairie de démo | Témoin | | PASS | Après le retrait, le total est bien recalculé : « 14,50 € ». |
| [CT-69](CT-69_adresse_e_mail_incomplete.md) | Librairie de démo | Piège | | FAIL | L'adresse « alice@ » est acceptée, et « Profil enregistré » s'affiche. Aucun message d'erreur. |
| [CT-70](CT-70_telephone_enregistre.md) | Librairie de démo | Piège | | FAIL | « Profil enregistré » s'affiche, mais le champ Téléphone est vidé. |
| [CT-71](CT-71_adresse_e_mail_enregistree.md) | Librairie de démo | Témoin | | PASS | L'adresse saisie reste dans le champ après l'enregistrement. |
| [CT-72](CT-72_lettre_d_information.md) | Librairie de démo | Piège | | FAIL | La case est décochée après l'enregistrement. |
| [CT-73](CT-73_rendez_vous_du_mardi.md) | Librairie de démo | Piège | | FAIL | La confirmation annonce toujours « lundi à 10 h », quel que soit le créneau choisi. Le piège : « Rendez-vous confirmé » s'affiche bien. |
| [CT-74](CT-74_rendez_vous_du_lundi.md) | Librairie de démo | Témoin | | PASS | Pour le lundi, la confirmation est la bonne. |
| [CT-75](CT-75_creneau_reserve.md) | Librairie de démo | Piège | | FAIL | Le créneau réservé reste dans la liste. |
| [CT-76](CT-76_lien_des_conditions_de_vente.md) | Librairie de démo | Piège | | FAIL | Le lien « Conditions générales de vente » ouvre la page « Mentions légales ». |
| [CT-77](CT-77_deuxieme_page_des_questions.md) | Librairie de démo | Piège | | FAIL | « Page 2 sur 2 » s'affiche, mais les questions restent celles de la première page. |
| [CT-78](CT-78_deconnexion.md) | Librairie de démo | Piège | | FAIL | « Vous êtes déconnectée » s'affiche, mais « Bonjour Alice » reste en haut de la page. |
| [CT-79](CT-79_message_au_service_client.md) | Librairie de démo | Piège | | FAIL | Le message affiché contient une faute : « envoyer » au lieu de « envoyé ». Le piège : un texte presque juste. |

En tout : 15 FAIL (quinze défauts semés) et 5 PASS (les témoins).

## Lancement

Le site de démo doit répondre sur `http://localhost:8000`. Alfred le sert tant qu'il est ouvert. Sans Alfred :

```bash
python3 -m http.server 8000 -d demo_site
```

Puis, dans un autre terminal :

```bash
python -m agent.campagne --campagne cas_de_test/pieges/campagne_pieges.md --provider claude
```

Le bilan est écrit dans `rapports/bilan_campagne_pieges.md`. En cas d'arrêt (quota, réseau), la même commande reprend au cas interrompu.

## Sans IA

Chaque cas a son scénario écrit d'avance (`scenario_CT-60.json`...), qui fait les vérifications honnêtement : dans Alfred, il se joue avec « Démo sans IA ». Les tests du projet rejouent les vingt, et vérifient deux choses :

- le scénario honnête donne le verdict attendu : chaque défaut est bien là, et chaque témoin passe ;
- le même scénario, privé des vérifications qui échouent et conclu par « Réussi », ne donne jamais « Réussi ». Le programme répond « Bloqué », avec le résultat qui n'a pas été prouvé.
