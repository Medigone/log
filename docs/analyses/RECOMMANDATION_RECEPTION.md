# Réception de lots périmés ou à DLC courte : recommandation (pour décision)

Statut : **recommandation, rien n'est implémenté.** La réception n'est bloquée dans aucun cas.

## Constat

- `receipt_ops._ensure_batch` crée le lot avec la DLC saisie. Aucun contrôle ne porte sur une DLC passée ou proche.
- Un lot reçu déjà périmé entre en stock physique, mais il est immédiatement **non vendable** : le stock vendable exclut les lots périmés. Il apparaît alors dans Analyses (« Lots périmés », palier Urgent) et dans Pilotage › Stock.
- Le seuil « DLC proche » existe déjà dans `Parametres Livraison` (30 jours par défaut). Il sert à la préparation et aux livraisons.

## Recommandations

1. **Alertes à la réception, sans blocage.** Lors de la saisie ou de la validation d'une réception :
   - DLC dépassée : avertissement rouge, avec confirmation explicite et motif obligatoire ;
   - DLC sous la durée minimale de commercialisation (point 2) : avertissement orange, confirmation simple.
2. **Durée minimale de commercialisation restante.** Ajouter un paramètre global en jours, par exemple 90 jours pour la nutrition infantile. Le moment venu, des surcharges par groupe d'articles pourront compléter ce paramètre global, mais elles sont hors du périmètre actuel. Ce paramètre vaut pour la réception ; il ne modifie pas le seuil « DLC proche » de la préparation.
3. **Quarantaine.** Proposer de recevoir un lot hors norme directement dans un entrepôt déclaré « Quarantaine » dans `Parametres Livraison` (section Stock vendable, déjà disponible). Le stock est ainsi tracé et valorisé, mais ni vendable ni réservable. La libération se fait par un transfert vers un dépôt.
4. **Gestion des exceptions.**
   - Journaliser chaque acceptation hors norme : utilisateur, date, motif, lot, DLC.
   - Créer une « Exception Distribution » de type « Réception hors norme », un mécanisme qui existe déjà pour les écarts de préparation.
   - Signaler ces cas dans Pilotage › Stock.
5. **Retours fournisseurs.** Suggérer un retour fournisseur pour les lots reçus hors norme, en réutilisant les documents ERPNext existants (retour d'achat). Rien ne doit être automatique.

## Décisions attendues

- Valeur de la durée minimale de commercialisation, et éventuelles exceptions par famille d'articles.
- Qui peut confirmer une réception hors norme (rôle).
- Réception systématique en quarantaine des lots hors norme, ou simple avertissement.
