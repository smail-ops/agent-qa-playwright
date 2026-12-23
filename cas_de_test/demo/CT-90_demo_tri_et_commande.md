# CT-90 Démo locale : tri, panier et commande
URL : http://localhost:8000/index.html

## Étapes
1. Saisir « standard_user » dans le champ Identifiant, puis « secret_sauce » dans le champ Mot de passe
2. Cliquer sur Connexion
3. Trier les produits par « Prix croissant »
4. Ajouter le premier produit au panier
5. Cliquer sur « Commander »
6. Cocher la case « J'accepte les conditions générales de vente »
7. Choisir l'option « Emballage cadeau (+2 €) »

## Résultats attendus
- Trois boutons « Ajouter au panier » s'affichent
- Après le tri, l'ordre est : « Lampe de vélo », « T-shirt », puis « Sac à dos »
- Un seul bouton « Retirer » s'affiche après l'ajout
- Le bouton « Continuer » est grisé tant que les conditions ne sont pas acceptées, puis il devient actif
- Le champ Code postal est vide
- L'option « Emballage cadeau (+2 €) » est cochée, et le message « Emballage cadeau : 2 € de plus » s'affiche
