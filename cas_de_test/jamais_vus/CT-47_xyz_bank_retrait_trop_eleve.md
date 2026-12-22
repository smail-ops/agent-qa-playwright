# CT-47 Retrait supérieur au solde du compte
URL : https://www.globalsqa.com/angularJs-protractor/BankingProject/#/login

## Étapes
1. Cliquer sur « Customer Login »
2. Choisir « Harry Potter » dans la liste des noms, puis cliquer sur « Login »
3. Ouvrir l'onglet « Deposit », saisir le montant 300 et valider le dépôt
4. Ouvrir l'onglet « Withdrawl », saisir le montant 500 et valider le retrait

## Résultats attendus
- Le retrait est refusé : le message « Transaction Failed. You can not withdraw amount more than the balance. » s'affiche
- Le solde du compte (Balance) est toujours de 300
