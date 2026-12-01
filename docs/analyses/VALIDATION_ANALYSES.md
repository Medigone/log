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

## 4. Disponibilité réelle (lot 2)

Définitions, communes à `log/services/stock_position.py` et à la saisie de commande (`log/stock_reservation.py`) :

| Quantité | Définition |
|---|---|
| Stock physique | Bin de tous les entrepôts de la société, véhicules compris |
| Chargé en véhicules | Bin des entrepôts véhicules et de transit (marchandise engagée en livraison) |
| Lots périmés au dépôt | Lots des dépôts dont la DLC est dépassée (le lot reste valable le jour de sa DLC) |
| Réservé | Réservations ouvertes (`custom_qte_reservee`), diminuées de ce qui a quitté le dépôt |
| Commandes en attente | Quantités commandées non sorties du dépôt (brouillons et validées, hors commandes clôturées) |
| Disponible à la vente | Dépôts − lots périmés − réservations |
| Disponible net | Dépôts − lots périmés − max(commandes en attente, réservations) |

Pour un article témoin, comparer **Disponible à la vente** avec la quantité proposée à la réservation dans l'écran de saisie de commande, en additionnant tous les dépôts.

- Sans lot périmé au dépôt, les deux valeurs doivent concorder.
- Avec des lots périmés, Analyses affiche moins. La saisie de commande ne retire pas les lots périmés du disponible ; la préparation, elle, réaffecte les lots périmés. Cet écart est volontaire et documenté. L'aligner relèverait d'une décision métier sur la saisie de commande, hors du périmètre des Analyses.

## 5. Lots et péremption FEFO (lot 2)

1. Pour l'article à DLC proche, comparer les lots de la fiche avec le rapport **Batch-Wise Balance History** (société, par entrepôt). Les quantités doivent correspondre entrepôt par entrepôt. `Batch.batch_qty`, qui est global toutes sociétés, n'est plus utilisé.
2. Recalculer le risque à la main : ventes nettes de la période / jours = rythme quotidien.
   - Les réservations sortent en premier, sur les lots aux DLC les plus courtes.
   - Chaque lot est vendable jusqu'à sa DLC ; ce qui reste à cette date est « à risque ».
   - Les lots au-delà de 180 jours sont « non évalués ».
3. Les lots déjà périmés apparaissent dans l'alerte **Lots périmés** (palier Urgent), jamais dans le risque futur.
4. Pilotage › Stock (bloc péremption) : les montants doivent désormais exclure les lots des autres sociétés.

## 6. Rupture (lot 2)

Pour un best-seller, avec D = rythme quotidien et L = délai de réapprovisionnement :

- couverture disponible = disponible net / D ;
- couverture projetée = (disponible net + commandes fournisseurs attendues sous L jours) / D.

L est le délai de l'article (*Lead Time in days*), ou le délai par défaut des paramètres. L'alerte « Risque de rupture » apparaît si la couverture disponible est sous le seuil de couverture faible, ou si la couverture projetée est inférieure à L.

Montant affiché = jours de rupture probables × marge journalière moyenne. Il est toujours précédé de « ≈ » et rangé dans « Marge future menacée ».

Créer une commande fournisseur couvrant le délai : l'alerte doit disparaître ou son montant tomber à 0.

## 7. Impacts et priorités (lot 2)

| Contrôle | Attendu |
|---|---|
| Cinq natures séparées | Pertes réalisées, Écarts commerciaux, Capital immobilisé, Capital menacé, Marge future menacée ; aucun total général affiché |
| Pas de double comptage | Article dormant avec un lot à risque : capital immobilisé + capital menacé = valeur du stock (pas plus) |
| Ordre des actions | Urgent → Prioritaire → À planifier ; dans un palier, données fiables avant peu fiables, puis montant décroissant |
| Justification | Chaque action affiche « Pourquoi : … » (palier, motif, délai, fiabilité) |
| Export | Une colonne par nature d'impact, plus la priorité et sa justification |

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
