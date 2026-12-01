# Recette : Analyses (lots 1, 2, 2.1) et alignement du stock vendable

Branche : `claude/hopeful-fermat-k8ndh2`. Tout se fait sur un **site de recette**, jamais en production.
Les contrôles détaillés et les requêtes SQL en lecture seule sont dans `VALIDATION_ANALYSES.md` (scénarios S1 à S10).

## 1. Installation sur le site de recette

Prérequis : un bench Frappe v16 + ERPNext v16 où l'application `log` est déjà installée, et une restauration récente de la production sur le site de recette.

```bash
cd ~/frappe-bench
bench --site <recette> backup --with-files
```

```bash
cd ~/frappe-bench/apps/log && git fetch origin claude/hopeful-fermat-k8ndh2 && git checkout claude/hopeful-fermat-k8ndh2
```

```bash
cd ~/frappe-bench && bench --site <recette> migrate
```

La migration crée deux éléments, sans modifier aucune donnée existante :

- le DocType Single **Parametres Analyses** ;
- la table **Entrepot Non Vendable**, accessible par le nouveau champ « Entrepôts non commercialisables » de **Parametres Livraison**.

Cette table est vide par défaut : le comportement ne change que pour les lots périmés, les véhicules et le transit.

### Build des interfaces

Les builds ne sont pas versionnés (`log/public/distribution`, `log/public/client`).

```bash
cd ~/frappe-bench/apps/log/Distribution && yarn install --frozen-lockfile && yarn build
```

```bash
cd ~/frappe-bench/apps/log/ClientPortal && yarn install --frozen-lockfile && yarn build
```

```bash
cd ~/frappe-bench && bench --site <recette> clear-cache && bench restart
```

### Retour arrière

```bash
cd ~/frappe-bench/apps/log && git checkout develop
```

```bash
cd ~/frappe-bench && bench --site <recette> restore <sauvegarde.sql.gz> --with-public-files <public.tar> --with-private-files <private.tar>
```

## 2. Tests automatiques sur le site de recette

```bash
cd ~/frappe-bench && bench --site <recette> set-config allow_tests true
```

```bash
cd ~/frappe-bench && for m in test_stock_sellable test_stock_reservation test_item_analytics test_pilotage test_pick_list_ops test_catalog_ops test_order_entry_ops test_batches; do bench --site <recette> run-tests --module log.tests.$m; done
```

```bash
cd ~/frappe-bench/apps/log && yarn --cwd Distribution test && yarn --cwd Distribution typecheck
```

### Contrôle d'intégration de bout en bout (base réelle, entièrement annulé)

```bash
cd ~/frappe-bench && bench --site <recette> execute log.tests.integration_stock_sellable.run
```

Ce contrôle :

- crée un article géré par lots, avec un lot qui se périme en stock, un client, une commande passée par la vraie saisie de commande, des transferts vers le transit et retour, et une livraison ;
- vérifie 24 règles : stock vendable, réservations (création, modification administrative, réduction, augmentation, changement d'entrepôt), rapport non couvert, entrepôt en quarantaine, Analyses, Pilotage, absence de requête par article ;
- **annule tout** (rollback). Il refuse de s'exécuter si `allow_tests` n'est pas activé.

Attendu : `24 / 24 contrôles réussis`.

### Résultats de référence (site Frappe 16.62 / ERPNext 16.61 / MariaDB 10.11 monté pour le développement)

- `bench run-tests --app log` : 809 tests, dont 2 échecs **déjà présents sur `develop`**, hors périmètre :
  - `test_pwa_icons` attend `log/www/client.html`, produit par le build du portail client ;
  - `test_distribution_departure.test_complete_delivery_stop_throws_on_prepared_note` est une simulation incomplète dans le test.
- Contrôle d'intégration : 24 / 24.
- Les 33 tests qui échouent sans base de données (environnement de développement sans site) passent sur un vrai site.

Points constatés sur le site de développement, à connaître en recette :

- ERPNext v16 refuse de **recevoir** un lot déjà périmé (`BatchExpiredError`). Un lot périmé en stock est donc un lot qui s'est périmé après sa réception.
- Le build du SPA (`yarn build`) doit être lancé depuis `apps/log` **à l'intérieur** du bench : `vite.config.ts` lit `../../../sites/common_site_config.json`.
- Le bloc « Péremption » de Pilotage valorise les lots au `valuation_rate` de la fiche article (comportement existant). Un article sans valorisation sur sa fiche y apparaît à 0 DZD, même s'il est listé dans « Lots à écouler ».

## 3. Performances

```bash
cd ~/frappe-bench && bench --site <recette> execute log.analytics_benchmark.run --kwargs "{'periods': [30, 90, 365, 730], 'runs': 3}"
```

Consigner les résultats dans le tableau de `VALIDATION_ANALYSES.md` §8. Aucun index ni cache n'est ajouté avant ces mesures.

Il faut aussi mesurer, dans le navigateur, l'ouverture d'une commande et l'enregistrement d'une réservation. Ces deux actions lisent désormais les soldes de lots périmés (outils de développement, onglet Réseau).

## 4. Checklist fonctionnelle

Cocher chaque ligne et noter l'écart éventuel. « Navigateur » = vérification visuelle dans le SPA, sur ordinateur et sur téléphone.

### Paramétrage

- [ ] **Parametres Analyses**
  - visible et modifiable par un Responsable, refusé aux autres rôles ;
  - valeurs par défaut 90 / 7 / 120 / 7 / 10 % / 5 % / 20 % / 7 / 30 ;
  - enregistrement d'un seuil incohérent refusé, avec un message en français.
- [ ] **Parametres Livraison**
  - nouvelle section « Stock vendable » ;
  - ajouter un entrepôt de test avec le motif « Quarantaine » : son stock n'apparaît plus comme vendable ;
  - le retirer : le stock redevient vendable.

### Analyses (lots 1, 2 et 2.1)

- [ ] **Stock moyen.** Stock moyen, stock de début et stock de fin conformes au rapport *Stock Balance* pour 3 articles (`VALIDATION_ANALYSES.md` §1).
- [ ] **Fiabilité des coûts.** Statuts « historique / élevée / modérée / insuffisante » cohérents avec la part du CA au coût estimé (§2).
- [ ] **Remises.** Remise accordée égale à « tarif du BL × qté − CA net » ; un changement de tarif ne crée pas de remise.
- [ ] **Filtre client.** Rotation, GMROI, couverture et matrice masqués.
- [ ] **Impacts.** Cinq natures séparées, sans total ; un article dormant avec un lot à risque n'est pas compté deux fois.
- [ ] **Actions prioritaires.** Classement urgent / prioritaire / à planifier, avec la justification affichée.
- [ ] **Rupture.** Scénarios S3, S4 et S5 conformes ; panneau « Risque de rupture » lisible (navigateur).
- [ ] **Lots.** Scénarios S1, S2, S6 et S7 conformes ; lots non évalués affichés comme tels.
- [ ] **Export CSV.** S'ouvre dans un tableur avec les nouvelles colonnes.

### Stock vendable dans les processus

- [ ] **Saisie de commande, article avec lots périmés au dépôt.**
  - le disponible baisse de la quantité périmée ;
  - la fiche de stock affiche « dont N non vendables » (navigateur).
- [ ] **Création d'une commande.**
  - la réservation automatique est plafonnée au vendable ;
  - une réservation saisie au-delà est refusée (« seulement N disponible(s) »).
- [ ] **Modification administrative d'une commande déjà réservée**, alors que son stock est devenu périmé :
  - changer la date de livraison ou le prix, sans toucher la réservation : enregistrement accepté, réservation inchangée ;
  - même test sur une commande **validée** (modification d'articles).
- [ ] **Réduction de réservation** : toujours acceptée, même sans stock vendable.
- [ ] **Augmentation de réservation** : seul le supplément est contrôlé.
- [ ] **Changement d'article ou d'entrepôt** sur une commande : traité comme une nouvelle réservation, donc contrôlé.
- [ ] **Commande partiellement livrée** (S9) : la réservation ouverte reste acquise au réenregistrement.
- [ ] **Réservations simultanées** : deux postes réservent en même temps les dernières unités d'un article. La seconde sauvegarde attend la première, puis est plafonnée ou refusée. Jamais plus que le vendable ne doit être réservé.
- [ ] **Portail client B2B** : la commande se crée toujours sans contrôle de stock. Aucune quantité en stock n'est affichée au client (constat, pas de changement).

### Préparation

- [ ] **Stock uniquement périmé** : création de la liste de préparation refusée, avec un message qui précise « N en lots périmés ».
- [ ] **Stock uniquement en véhicule** : création refusée, message « N chargé(s) en véhicule ».
- [ ] **Retour au dépôt** : après le transfert véhicule → dépôt enregistré, la liste de préparation peut être créée.
- [ ] **Stock mixte, lots valables et périmés** : la liste propose uniquement des lots valables ; un lot valable le jour de sa DLC est proposé.
- [ ] **Préparation partielle** : le disponible n'est pas déduit deux fois (réservation + prélèvement).
- [ ] **Lot devenu périmé sur une liste brouillon** : réaffecté automatiquement. S'il est déjà prélevé, la création du BL est bloquée (comportement existant).

### Catalogue et Pilotage

- [ ] **Fiche article › Stock**
  - seuls les entrepôts de la société par défaut sont affichés ;
  - colonne « dont périmés » ;
  - disponible = vendable − max(commandé, réservé).
- [ ] **Pilotage › Stock › Réservations non couvertes**
  - liste les articles dont les réservations dépassent le vendable, avec les commandes liées ;
  - aucune commande n'est modifiée ;
  - le lien ouvre la commande.
- [ ] **Pilotage › Stock › Péremption** : montants limités à la société (S10 si une seconde société existe).
- [ ] **Pilotage › Stock › Lignes non réservées** : une ligne partiellement livrée et partiellement réservée est comptée (S9).

### Rendu navigateur

- [ ] Pages **Analyses**, **Pilotage › Stock**, **Fiche article** et **Saisie de commande** : pas de débordement horizontal sur téléphone ; info-bulles accessibles au clavier ; thème sombre lisible.

## 5. Critères de sortie

- Tous les tests automatiques passent sur le site de recette.
- Checklist complète, chaque écart justifié ou corrigé.
- Tableau de performances rempli. Un temps jugé trop long déclenche l'étude d'un index ou d'un cache (voir §8 de `VALIDATION_ANALYSES.md`), pas avant.
