# Plan d'alignement du stock vendable (document historique)

Statut : **validé, implémenté, puis validé techniquement le 2026-12-02**. En attente de la recette (`RECETTE.md`).
Les règles en vigueur sont dans `ETAT_DU_PROJET.md` §4. Ce document garde l'analyse initiale.

Écarts par rapport à la proposition initiale, décidés à la validation :

- le stock vendable exclut aussi le stock en véhicule et les entrepôts déclarés non commercialisables ;
- la source unique est le module `log/stock_sellable.py` plutôt qu'une fonction de `stock_reservation.py`, pour éviter une dépendance circulaire ;
- les entrepôts non commercialisables se déclarent dans `Parametres Livraison` (table « Entrepôts non commercialisables », vide par défaut).

## 1. Définitions cibles

| Notion | Définition |
|---|---|
| Stock physique | Toutes les quantités présentes (Bin), véhicules compris |
| Stock vendable | Physique des dépôts − lots périmés (DLC dépassée ; le lot reste valable le jour de sa DLC) − autres stocks non commercialisables, s'il en existe un jour (aujourd'hui : aucun entrepôt de quarantaine identifié dans le code) |
| Stock disponible | Vendable − engagements pertinents (réservations ouvertes pour la saisie de commande ; engagements par ligne pour l'analyse) |

## 2. Situation actuelle, processus par processus

| Processus | Code | Calcul actuel | Lots périmés | Écart avec la cible |
|---|---|---|---|---|
| Saisie de commande (disponible affiché) | `order_entry_ops._available_stock` → `stock_reservation.available_stock` | Bin de l'entrepôt − réservations des autres commandes | **Comptés** | Le disponible est surévalué de la quantité périmée |
| Fiche stock de la commande | `stock_reservation.stock_overview` | Bin − max(commandé, réservé) par entrepôt | **Comptés** | Idem |
| Réservation automatique ou saisie | `stock_reservation.allocate_reservations` (appelée par `order_entry_ops._apply_reservations`) | Plafonnée par `available_stock` | **Comptés** | On peut réserver un stock périmé |
| Portail client B2B | `api/client_portal.py` (`create_order`) | Aucun contrôle de stock, aucune réservation | — | Pas d'impact direct |
| Création de liste de préparation | `pick_list_ops._company_available_qty` | Σ Bin de la société, **véhicules compris**, sans réservation | **Comptés** | Une liste peut être créée alors que seul du stock périmé ou chargé reste |
| Choix des lots en préparation | `pick_list_ops._available_batch_locations` (`get_available_item_locations_for_batched_item` d'ERPNext) et `_reallocate_expired_batches` | Lots valables uniquement | **Exclus** | Déjà conforme |
| Catalogue (stock par entrepôt) | `catalog_ops._item_stock` | Bin − max(commandé, réservé), toutes sociétés | **Comptés** | Surévalué, et le périmètre société n'est pas filtré |
| Réception de marchandises | `receipt_ops` (`_ensure_batch`) | Crée le lot avec sa DLC | — | Un lot déjà périmé à la réception n'est pas signalé |
| Analyses et Pilotage | `services/stock_position.py` | Vendable et engagements par ligne | **Exclus** | Conforme |

## 3. Source de vérité proposée

1. Déplacer la lecture des soldes de lots (`batch_balances`, `merge_batch_movements`) de `services/stock_position.py` vers `log/utils/batches.py`, qui regroupe déjà les règles de DLC (`is_expired`). Les deux sources de lots sont fusionnées avant le filtrage des soldes, par société et par entrepôt.
2. Ajouter dans `log/stock_reservation.py` une fonction unique `sellable_stock(item_codes, warehouse)` = Bin de l'entrepôt − soldes des lots périmés de cet entrepôt.
3. Recalculer à partir de `sellable_stock` : `available_stock`, `stock_overview`, `catalog_ops._item_stock` et `pick_list_ops._company_available_qty`. Pour ce dernier, sommer les seuls dépôts de vente, comme `receipt_ops._receiving_warehouses`.
4. `services/stock_position.py` appellerait la même fonction. Il n'y aurait plus qu'une seule définition du vendable.

## 4. Impacts identifiés et précautions

| Impact | Risque | Précaution proposée |
|---|---|---|
| Le disponible baisse partout où du stock périmé existe | Commerciaux surpris | Afficher « dont N périmés » à côté du disponible dans la saisie de commande |
| Modification d'une commande déjà réservée sur du stock devenu périmé | `allocate_reservations` lèverait « seulement N disponible(s) à réserver » à la sauvegarde | Ne contrôler que l'**augmentation** de réservation d'une ligne existante, jamais une réservation déjà posée |
| Réservations existantes adossées à du stock périmé | Commandes réservées mais non préparables | Rapport en lecture seule des réservations non couvertes par le vendable ; pas de déréservation automatique |
| Création de liste de préparation | Refus si seul du stock périmé ou chargé en véhicule reste | Message explicite : « stock périmé uniquement » ou « stock en véhicule » |
| Stock en véhicule exclu du contrôle de préparation | Un réassort via retour de véhicule n'est plus compté | Comportement voulu : le stock en véhicule est engagé en livraison |
| Catalogue multi-société | Valeurs différentes une fois filtré par société | Filtrer par la société par défaut, comme les autres écrans |
| Performances | Lecture du Stock Ledger des lots à chaque calcul de disponible | Ne lire les lots que pour les articles gérés par lots ayant une DLC dépassée (présélection sur `Batch.expiry_date`, sans `batch_qty`) ; mesurer avant tout cache |

## 5. Plan d'implémentation proposé (après validation)

1. Extraire la lecture des lots vers `log/utils/batches.py`, sans changer de comportement. Les tests existants de `test_item_analytics` doivent rester verts.
2. Ajouter `sellable_stock` et ses tests :
   - lot périmé ;
   - lot valable le jour de sa DLC ;
   - mouvements mixtes bundle / ancien `batch_no` ;
   - multi-entrepôt ;
   - multi-société.
3. Brancher `available_stock` et `stock_overview` dessus, avec le contrôle limité aux augmentations de réservation. Tests de non-régression de la saisie de commande :
   - création ;
   - modification sans changement ;
   - augmentation refusée ;
   - réduction toujours acceptée ;
   - réservation automatique plafonnée au vendable.
4. Brancher `_company_available_qty` (dépôts de vente uniquement). Tests de la création de liste de préparation : stock périmé seul, stock en véhicule seul, stock mixte.
5. Brancher `catalog_ops._item_stock` (société par défaut).
6. Ajouter un rapport de contrôle des réservations non couvertes, en lecture seule.
7. Validation en recette avec les scénarios S6, S8 et S9 de `VALIDATION_ANALYSES.md`.

## 6. Décisions attendues

- Valider la définition du vendable : exclusion des lots périmés aux dépôts. Existe-t-il d'autres stocks non commercialisables, par exemple un entrepôt de quarantaine ou de retour ?
- Valider le traitement des commandes déjà réservées : contrôle des seules augmentations et rapport, sans déréservation automatique.
- Valider l'exclusion du stock en véhicule dans le contrôle de création des listes de préparation.
