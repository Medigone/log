# Analyses : procédure de validation en recette et benchmark

Ce document couvre les lots 1 et 2 du module **Analyses** (`/distribution#/analyses`).
Toutes les étapes se font sur un **site de recette**, jamais en production.
Le module ne fait que lire les données, à une exception près : l'enregistrement des paramètres (`Parametres Analyses`).

## 0. Préparation

1. Restaurer une sauvegarde récente de production sur le site de recette.
2. Déployer la branche `claude/hopeful-fermat-k8ndh2`, puis lancer `bench --site <recette> migrate`. La migration crée le DocType Single `Parametres Analyses` ; aucun autre schéma n'est modifié.
3. Lancer les tests :
   ```bash
   bench --site <recette> run-tests --module log.tests.test_item_analytics
   cd Distribution && yarn test src/features/analytics
   ```
4. Choisir **6 articles témoins** :
   - un best-seller ;
   - un article sans aucune vente sur la période ;
   - un article réapprovisionné pendant la période ;
   - un article ayant des retours clients ;
   - un article géré par lots avec une DLC à moins de 60 jours ;
   - un article présent dans un véhicule.

## 1. Stock moyen, rotation et GMROI (lot 1)

### 1.1 Valeurs d'ouverture et de fin de période

L'export CSV de la vue Articles contient les colonnes **Stock début période**, **Stock fin période** et **Stock moyen période**.
Pour chaque article témoin, sur la période 01/07 → 30/09 par exemple :

| Contrôle | Référence ERPNext | Écart toléré |
|---|---|---|
| Stock début période | Rapport **Stock Balance**, colonne *Opening Value* (période 01/07 → 30/09, société, sans filtre d'entrepôt) | 1 DA + 0,1 % |
| Stock fin période | Même rapport, colonne *Balance Value* | 1 DA + 0,1 % |

### 1.2 Stock moyen pondéré par le temps

Moyenne des valeurs de fin de journée, recalculée directement depuis le Stock Ledger :

```sql
-- Valeur fin de journée de l'article, tous entrepôts de la société, pour chaque jour de la période.
with recursive days as (
  select date('2026-07-01') as d
  union all select d + interval 1 day from days where d < '2026-09-30'
)
select avg(v.value) as stock_moyen
from (
  select days.d,
    (select coalesce(sum(sle.stock_value_difference), 0)
     from `tabStock Ledger Entry` sle
     join `tabWarehouse` w on w.name = sle.warehouse
     where sle.is_cancelled = 0 and w.company = '<Société>' and sle.item_code = '<Article>'
       and sle.posting_date <= days.d) as value
  from days
) v;
```

Le résultat doit égaler la colonne **Stock moyen période** (même tolérance). Cette requête est lente : elle sert à valider quelques articles, pas à les calculer tous.

### 1.3 GMROI et rotation

- GMROI = marge de la période × 365 / jours / stock moyen. Recalculer à la main pour 2 articles.
- GMROI global (KPI) = Σ marges / Σ stocks moyens des articles dont l'historique est exploitable. Ce n'est **pas** la moyenne des GMROI.
- Un article sans historique cohérent affiche « n.d. » et il est compté dans le bandeau de fiabilité.

### 1.4 Cas particuliers à rejouer en recette

| Cas | Manipulation | Attendu |
|---|---|---|
| Mouvement antidaté | Réception datée d'il y a 20 jours (période 30 j) | Stock moyen augmenté de valeur × 20/30 environ |
| Revalorisation | Réconciliation de stock (valeur seule) ou frais d'approche | Pris en compte à leur date ; bandeau « revalorisation en attente » tant que le repost n'est pas terminé |
| Transfert interne | Transfert dépôt → véhicule | Stock moyen inchangé (mouvement net nul dans la société) |
| Aucun mouvement | Article sans mouvement depuis 6 mois | Stock moyen = stock actuel |
| Période passée | Période 01/01 → 31/03 | Les mouvements postérieurs au 31/03 sont exclus (contrôle 1.1) |
| Écart Bin / Stock Ledger | Requête 1.5 ci-dessous | Articles signalés « n.d. » si le stock reconstitué devient négatif |
| Stock moyen nul | Article jamais stocké mais vendu (non stocké) | GMROI et rotation « n.d. » |

### 1.5 Cohérence Bin / Stock Ledger (contrôle global)

```sql
select b.item_code, sum(b.stock_value) as bin_value, sle.value as ledger_value
from `tabBin` b
join `tabWarehouse` w on w.name = b.warehouse and w.company = '<Société>'
join (
  select s.item_code, sum(s.stock_value_difference) as value
  from `tabStock Ledger Entry` s
  join `tabWarehouse` w2 on w2.name = s.warehouse and w2.company = '<Société>'
  where s.is_cancelled = 0
  group by s.item_code
) sle on sle.item_code = b.item_code
group by b.item_code, sle.value
having abs(sum(b.stock_value) - sle.value) > 1;
```

Toute ligne remontée indique un écart. La reconstitution du stock moyen part du Bin, donc elle hérite de cet écart. Cause habituelle : un repost en attente (vérifier *Repost Item Valuation*).

## 2. Coûts, remises et filtre client (lot 1)

| Contrôle | Méthode | Attendu |
|---|---|---|
| Lignes au coût estimé | `select count(*) from tabDelivery Note Item dni join tabDelivery Note dn on dn.name = dni.parent where dn.docstatus = 1 and dn.company = '<Société>' and dn.posting_date between … and dni.incoming_rate = 0 and dni.allow_zero_valuation_rate = 0` | Égal à « lignes au coût estimé » (bandeau et fiche article) |
| Statuts de fiabilité | Part du CA au coût estimé : 0 % / < 5 % / 5–20 % / ≥ 20 % | Historique / Élevée / Modérée / Insuffisante. *Insuffisante* aussi si l'article n'a aucun coût de substitution. *Modérée* au mieux si seul le tarif d'achat est connu |
| Pas de perte certaine sur coûts estimés | Article en statut Modéré avec marge négative | Montant précédé de « ≈ », libellé « perte estimée » |
| Aucune alerte de perte en statut Insuffisant | Article en statut Insuffisant | Seule l'alerte « Coût estimé » apparaît |
| Remise accordée | Σ (`base_price_list_rate` × `qty`) − Σ `base_net_amount` des lignes du BL ayant un tarif | Égal à « Remise accordée » de la fiche |
| Promotions | Lignes gratuites ou avec `pricing_rules` | Comptées dans « dont promotions », hors alerte « Remises élevées » |
| Changement de tarif | Modifier le tarif actuel d'un article | « Écart au tarif actuel » change ; « Remise accordée » ne change pas |
| Filtre client | Choisir un client | Rotation, GMROI, couverture et matrice masqués ; stock affiché comme « Stock global (indicatif) » |

## 3. Paramètres (lot 2)

1. Ouvrir **Analyses → Paramètres** avec un responsable. Avec un autre rôle, la page n'est pas accessible ; l'API renvoie *Vous n'avez pas accès à cette opération*.
2. Vérifier les valeurs par défaut :
   - dormant 90 j, couverture faible 7 j, surstock 120 j ;
   - délai de réapprovisionnement 7 j ;
   - remise commerciale 10 % ;
   - fiabilité 5 % / 20 % ;
   - horizons de priorité 7 j / 30 j.
3. Passer *Fiabilité insuffisante à partir de* à 25 %, enregistrer, actualiser : les statuts changent en conséquence.
4. Saisir *Fiabilité élevée* ≥ *Fiabilité insuffisante* : l'enregistrement doit être refusé avec un message en français.
5. Le seuil de péremption proche s'affiche en lecture seule. Il se modifie uniquement dans **Parametres Livraison** (source unique).

## 4. Disponibilité réelle (lots 2 et 2.1)

Définitions de `log/services/stock_position.py`. Les engagements viennent de `stock_reservation.open_commitment_lines`, une fonction en lecture seule : le périmètre est la société et ses dépôts, ligne par ligne.

| Quantité | Définition |
|---|---|
| Stock physique | Bin de tous les entrepôts de la société, véhicules compris |
| Chargé en véhicules | Bin des entrepôts véhicules et de transit (marchandise engagée en livraison) |
| Lots périmés au dépôt | Lots des dépôts dont la DLC est dépassée (le lot reste valable le jour de sa DLC) |
| Stock vendable | Physique − véhicules − lots périmés au dépôt |
| Réservé | Σ par ligne de (réservation stockée − quantité sortie du dépôt), jamais négatif |
| Commandes en attente | Σ par ligne de (quantité commandée − quantité sortie du dépôt) ; commandes brouillons et validées, hors statuts clôturés |
| Engagement d'une ligne | max(reste à sortir, réservation ouverte) |
| Disponible à la vente | Vendable − réservé |
| Disponible net | Vendable − Σ engagements par ligne |

- La quantité sortie du dépôt reprend la définition des réservations : BL validés, plus BL brouillons déjà chargés en véhicule.
- Une ligne compte uniquement si son entrepôt (ligne, sinon commande) est un dépôt de la société, ou si elle n'a pas d'entrepôt et appartient à la société.

Pour un article témoin, comparer **Disponible à la vente** avec la quantité proposée à la réservation dans l'écran de saisie de commande, en additionnant tous les dépôts.

- Sans lot périmé au dépôt, les deux valeurs doivent concorder.
- Avec des lots périmés, Analyses affiche moins, car la saisie de commande ne retire pas les lots périmés. Cet écart est volontaire. Le plan d'alignement est dans `docs/analyses/PLAN_STOCK_VENDABLE.md`.

## 5. Lots et péremption FEFO (lots 2 et 2.1)

1. **Soldes de lots.** Pour chaque lot, la fiche doit afficher, entrepôt par entrepôt, la même quantité que le rapport **Batch-Wise Balance History** (société, par entrepôt).
   - Les mouvements signés des deux sources sont additionnés avant de garder les soldes positifs : bundles de lots (`Serial and Batch Entry`) et ancien champ `batch_no`.
   - Les lots désactivés encore en stock sont comptés.
   - `Batch.batch_qty` n'est plus utilisé, même pour la présélection des articles.
2. **Simulation jour par jour.** Le jour 1 est demain.
   - La demande cumulée au jour t vaut max(engagements dus jusqu'à t, rythme historique × t). Une commande n'est ajoutée à la prévision que pour la part qui la dépasse.
   - Un engagement sort à sa date de livraison. S'il n'a pas de date ou si elle est passée, il sort dès demain.
   - Si une liste de préparation non annulée a affecté un lot à la ligne, c'est ce lot qui sort, s'il est encore valable à la date de livraison.
   - Le reste de la demande écoule les lots valables par DLC croissante.
3. Chaque lot est classé dans une seule catégorie : périmé, probablement écoulé, à risque (reste à sa DLC), ou non évalué (DLC au-delà de 180 jours, ni écoulable ni à risque).
4. Les lots déjà périmés apparaissent dans l'alerte **Lots périmés** (palier Urgent), jamais dans le risque futur.
5. Pilotage › Stock (bloc péremption) : les montants excluent les lots des autres sociétés.

## 6. Rupture (lot 2.1 : simulation chronologique)

**Paramètres.**
- Horizon H = max(délai de réapprovisionnement, seuil de couverture faible).
- Le délai est celui de l'article (*Lead Time in days*), sinon le délai par défaut des paramètres.
- Stock initial = stock vendable.
- Demande = même chronologie que pour la péremption (engagements à leur date, sans double comptage avec la prévision).

**Commandes fournisseurs.** Le reste à recevoir est en unité de stock. Chaque réception est classée ainsi :

| Catégorie | Règle | Scénario prudent | Scénario optimiste |
|---|---|---|---|
| Datée | Date attendue (livraison prévue, sinon date requise) entre aujourd'hui et J+H | Comptée à sa date | Comptée |
| En retard | Date attendue dépassée | Non comptée | Supposée arriver aujourd'hui |
| Sans date | Aucune date | Non comptée | Supposée arriver aujourd'hui |
| Hors horizon | Après J+H | Non comptée | Non comptée |
| Entrepôt hors vente | Entrepôt cible qui n'est pas un dépôt | Non comptée | Non comptée |

**Conventions de la simulation.**
- Une réception du jour d sert la demande à partir du jour d + 1.
- La demande non servie est reportée et servie en priorité à l'arrivage suivant. Elle n'est **pas** comptée d'office comme une vente perdue.
- Marge menacée = quantité non servie à sa date × marge unitaire moyenne de la période. Elle peut être retardée ou perdue.

**Résultats par scénario.** Date d'épuisement, date de la première rupture, nombre de jours de rupture, quantité non servie à sa date, date de retour à la disponibilité, marge menacée. S'y ajoutent les hypothèses retenues et le détail des approvisionnements.

L'alerte « Risque de rupture » suit le **scénario prudent**. Sa fiabilité est « Estimation » si :
- le délai utilisé est le délai par défaut ;
- ou des réceptions en retard ou sans date existent ;
- ou la marge n'est que d'une fiabilité modérée.

## 7. Impacts et priorités (lot 2)

| Contrôle | Attendu |
|---|---|
| Cinq natures séparées | Pertes réalisées, Écarts commerciaux, Capital immobilisé, Capital menacé, Marge future menacée ; aucun total général affiché |
| Pas de double comptage | Article dormant avec un lot à risque : capital immobilisé + capital menacé = valeur du stock (pas plus) |
| Ordre des actions | Urgent → Prioritaire → À planifier ; dans un palier, données fiables avant peu fiables, puis montant décroissant |
| Justification | Chaque action affiche « Pourquoi : … » (palier, motif, délai, fiabilité) |
| Export | Une colonne par nature d'impact, plus la priorité et sa justification |

## 7 bis. Scénarios de contrôle du lot 2.1

Toutes les requêtes ci-dessous sont en **lecture seule**. Remplacer `<Société>`, `<Article>`, `<Lot>` et les dates.

### S1. Article avec historique de lots migrés

- **Données** : article dont les entrées anciennes portent `Stock Ledger Entry.batch_no` sans bundle, et les sorties récentes un *Serial and Batch Bundle*.
- **Attendu** : solde du lot = entrées anciennes + sorties récentes (signées), égal au rapport *Batch-Wise Balance History*. Un lot entièrement sorti n'apparaît pas.
- **Contrôle** :
  ```sql
  select src, warehouse, sum(qty) from (
    select 'bundle' src, sbe.warehouse, sbe.qty
    from `tabStock Ledger Entry` sle join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
    where sle.is_cancelled = 0 and sle.company = '<Société>' and sbe.batch_no = '<Lot>'
    union all
    select 'ancien', sle.warehouse, sle.actual_qty
    from `tabStock Ledger Entry` sle
    where sle.is_cancelled = 0 and sle.company = '<Société>' and sle.batch_no = '<Lot>'
      and coalesce(sle.serial_and_batch_bundle, '') = ''
  ) t group by src, warehouse with rollup;
  ```
- **Point d'attention** : si une écriture porte **à la fois** `batch_no` et un bundle, Analyses ne la compte qu'une fois (via le bundle). Le signaler si le rapport natif diffère.

### S2. Article avec plusieurs lots de péremptions différentes

- **Données** : 3 lots de DLC J+10, J+40 et J+400 ; ventes régulières.
- **Attendu** :
  - le lot à J+10 s'écoule en premier ;
  - le reste d'un lot à sa DLC est « à risque » ;
  - le lot à J+400 est « non évalué ».
- **Contrôle** : recalcul manuel avec le rythme quotidien = ventes nettes de la période / jours (colonne *Qté vendue* de l'export / durée).

### S3. Article avec rupture avant réception fournisseur

- **Données** : stock vendable 100, environ 50 ventes par jour, commande fournisseur de 500 attendue à J+7, délai 7 jours.
- **Attendu** :
  - stock épuisé à J+2 ;
  - rupture du J+3 au J+7, soit 5 jours ;
  - 250 unités non servies à leur date ;
  - retour à la disponibilité à J+8 ;
  - marge menacée ≈ 250 × marge unitaire.
- **Contrôle** : panneau « Risque de rupture » de la fiche et colonnes de l'export (*Première rupture prévue*, *Quantité non servie à date*).

### S4. Commande fournisseur en retard

- **Données** : commande fournisseur validée dont la date de livraison prévue est dépassée et qui n'est pas entièrement reçue.
- **Attendu** :
  - quantité classée « En retard (incertaines) » ;
  - absente du scénario prudent, présente dans le scénario optimiste ;
  - fiabilité de l'alerte : « Estimation ».
- **Contrôle** :
  ```sql
  select po.name, poi.item_code, poi.expected_delivery_date, poi.schedule_date,
    (poi.qty - poi.received_qty) * poi.conversion_factor as reste_stock
  from `tabPurchase Order Item` poi join `tabPurchase Order` po on po.name = poi.parent
  where po.docstatus = 1 and po.company = '<Société>' and po.status not in ('Closed','Completed','On Hold','Delivered')
    and poi.item_code = '<Article>' and poi.qty > poi.received_qty;
  ```

### S5. Commande fournisseur sans date

- **Données** : ligne de commande fournisseur sans date de livraison prévue ni date requise. Cette dernière est en principe obligatoire ; à vérifier sur des données importées.
- **Attendu** : quantité classée « Sans date (incertaines) » ; même traitement que S4.

### S6. Article périmé encore présent physiquement

- **Données** : lot de DLC passée, encore en stock au dépôt, éventuellement désactivé.
- **Attendu** :
  - alerte « Lots périmés » (Urgent) ;
  - stock vendable = physique − véhicules − quantité de ce lot ;
  - la valeur du lot n'est pas comptée dans le capital immobilisé ;
  - la saisie de commande affiche encore cette quantité comme disponible (écart documenté).
- **Contrôle** : requête de S1 avec le lot périmé ; rapport *Stock Balance* pour le physique.

### S7. Commande réservée livrée après la péremption d'un lot

- **Données** : lot de 100 expirant à J+5 ; commande réservée de 100, date de livraison J+15 ; pas de liste de préparation.
- **Attendu** : le lot reste « à risque » pour 100. La réservation ne le protège pas, car elle sort à J+15 sur un lot encore valable.
- **Variante** : une liste de préparation affecte un autre lot à la ligne. C'est ce lot-là qui sort à la date de livraison.
- **Contrôle** :
  ```sql
  select soi.name, soi.item_code, soi.stock_qty, soi.custom_qte_reservee,
    coalesce(soi.delivery_date, so.delivery_date) as livraison, pli.batch_no, pli.picked_qty, pl.docstatus
  from `tabSales Order Item` soi join `tabSales Order` so on so.name = soi.parent
  left join `tabPick List Item` pli on pli.sales_order_item = soi.name
  left join `tabPick List` pl on pl.name = pli.parent
  where so.company = '<Société>' and soi.item_code = '<Article>' and so.docstatus < 2;
  ```

### S8. Article présent dans plusieurs entrepôts

- **Données** : stock au dépôt principal, dans un second dépôt et dans un véhicule.
- **Attendu** :
  - physique = somme des trois ;
  - « dont chargé en véhicules » = quantité du véhicule ;
  - les lots affichent leur entrepôt, avec la mention « en véhicule » ;
  - seuls les lots des dépôts entrent dans le calcul FEFO.
- **Contrôle** : *Stock Balance* par entrepôt, et la requête :
  ```sql
  select b.warehouse, w.warehouse_type, b.actual_qty
  from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
  where b.item_code = '<Article>' and w.company = '<Société>';
  ```

### S9. Commande partiellement livrée

- **Données** : ligne de 10 unités, BL validé de 4, réservation stockée 8.
- **Attendu** :
  - Analyses : reste à sortir 6, réservé 4, engagement 6 ;
  - Pilotage › Stock : 2 unités non réservées comptées dans « Lignes non réservées ».
- **Contrôle** :
  ```sql
  select soi.name, soi.stock_qty, soi.custom_qte_reservee,
    (select sum(dni.stock_qty) from `tabDelivery Note Item` dni join `tabDelivery Note` dn on dn.name = dni.parent
     where dni.so_detail = soi.name and dn.is_return = 0
       and (dn.docstatus = 1 or (dn.docstatus = 0 and dn.custom_stock_transferred = 1))) as sorti
  from `tabSales Order Item` soi where soi.name = '<Ligne>';
  ```

### S10. Contrôle multi-société (si une seconde société de test existe)

- **Données** : même article commandé et réservé dans deux sociétés.
- **Attendu** : les engagements, lots et commandes fournisseurs d'une société n'apparaissent pas dans l'analyse de l'autre.

## 8. Benchmark

À lancer sur la recette restaurée depuis la production, hors heures d'activité, après un `migrate` :

```bash
bench --site <recette> execute log.analytics_benchmark.run
bench --site <recette> execute log.analytics_benchmark.run --kwargs "{'periods': [30, 90, 365, 730], 'runs': 3}"
```

Pour chaque période (30, 90, 365 et 730 jours se terminant aujourd'hui) et chaque vue (Articles, Clients), le script affiche et renvoie :

- le temps total : meilleur et pire sur `runs` exécutions ;
- le temps SQL (somme des requêtes) et le temps Python (total − SQL) ;
- le nombre de requêtes, et les 5 plus lentes avec leur durée ;
- la taille de la réponse JSON (Ko et octets) et le nombre de lignes.

Il ne fait aucune écriture : il se termine par un `rollback`.

Mesurer en complément le temps de réponse global vu du navigateur : outils de développement, onglet Réseau, requête `get_item_analytics`, colonnes *Waiting* et *Content Download*.

Plans d'exécution des requêtes les plus lourdes (remplacer les dates) :

```sql
explain select sle.item_code, sum(sle.stock_value_difference)
from `tabStock Ledger Entry` sle join `tabWarehouse` w on w.name = sle.warehouse
where sle.is_cancelled = 0 and w.company = '<Société>' and sle.posting_date >= '2025-12-01'
group by sle.item_code;

explain select dni.item_code, dn.customer, sum(dni.base_net_amount)
from `tabDelivery Note Item` dni join `tabDelivery Note` dn on dn.name = dni.parent
where dn.docstatus = 1 and dn.company = '<Société>' and dn.posting_date between '2025-12-01' and '2026-11-30'
group by dni.item_code, dn.customer;
```

Points d'attention connus :

- ERPNext v16 n'indexe pas `Stock Ledger Entry.posting_date` seul, et l'index `(item_code, warehouse, posting_datetime, creation)` ne sert pas à un filtre par date sur tous les articles. La requête du stock moyen parcourt donc le Stock Ledger de la société.
- Les soldes de lots ne sont lus que pour les articles ayant un lot à moins de 180 jours de sa DLC. Pour ces articles, ils passent par l'index qui commence par `item_code`.
- **Aucun index ni cache ne doit être ajouté avant ces mesures.** Si le total à 730 jours dépasse l'objectif fixé (proposition : 5 s), les options à étudier dans l'ordre sont :
  1. un index sur `Stock Ledger Entry (posting_date)` ;
  2. un cache par société, période et paramètres, invalidé à chaque Stock Ledger Entry ou BL validé ;
  3. des instantanés journaliers.

Consigner les résultats dans le tableau suivant :

| Période | Vue | Total (s) | SQL (s) | Python (s) | Requêtes | JSON (Ko) | Lignes | Temps navigateur (s) |
|---|---|---|---|---|---|---|---|---|
| 30 j | Articles | | | | | | | |
| 30 j | Clients | | | | | | | |
| 90 j | Articles | | | | | | | |
| 90 j | Clients | | | | | | | |
| 365 j | Articles | | | | | | | |
| 365 j | Clients | | | | | | | |
| 730 j | Articles | | | | | | | |
| 730 j | Clients | | | | | | | |
