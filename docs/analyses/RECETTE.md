# Procédure de recette : Analyses, stock vendable et réservations

Procédure unique de recette avant intégration dans `develop`.

- Branche : `claude/hopeful-fermat-k8ndh2`.
- Périmètre : Analyses (lots 1, 2 et 2.1), alignement du stock vendable, protection des réservations concurrentes, valorisation des lots dans Pilotage.
- Hors périmètre : Customer Intelligence (lot 3), le portail B2B et les règles commerciales de réception.

Documents annexes :

- `CHECKLIST_DEMARRAGE_RECETTE.md` : prérequis à cocher avant d'ouvrir la recette ;
- `ETAT_DU_PROJET.md` : décisions validées, définitions des indicateurs, garanties et limites, roadmap ;
- `VALIDATION_ANALYSES.md` : requêtes SQL de contrôle en lecture seule et scénarios S1 à S10 ;
- `PLAN_STOCK_VENDABLE.md` : définition du stock vendable ;
- `RECOMMANDATION_RECEPTION.md` : constat sur la réception des lots périmés.

---

## 1. Prérequis

### 1.1 Un bench dédié à la recette, jamais le bench de production

Sur un bench Frappe, **le code des applications est partagé par tous les sites** du bench :

- `git checkout` dans `apps/log` change le code de **tous** les sites dès le prochain redémarrage, production comprise ;
- les builds (`log/public/distribution`, `log/public/client`) sont des fichiers de l'application : un `yarn build` modifie les interfaces de tous les sites ;
- `bench restart` redémarre les workers de tous les sites ;
- seule la migration est propre à un site (`bench --site <site> migrate`).

**Règle :** la recette se fait sur un bench séparé (autre répertoire `frappe-bench`, autre conteneur ou autre serveur). Ce bench a sa propre base de données ou son propre utilisateur MariaDB.

Si la production partage son bench avec d'autres sites, aucune commande de cette procédure ne doit y être lancée. En particulier :

- jamais de `git checkout` de la branche dans `apps/log` du bench de production ;
- jamais de `bench migrate` sans `--site` ;
- jamais de `bench update`, `bench build` ou `yarn build` sur ce bench.

### 1.2 Versions identiques à la production

Sur le bench de production, en lecture seule :

```bash
cd ~/frappe-bench && bench version
```

```bash
cd ~/frappe-bench && bench --site <production> list-apps
```

Le bench de recette doit avoir :

- les mêmes versions de Frappe et d'ERPNext ;
- les mêmes applications installées sur le site.

Référence de développement : Frappe 16.62, ERPNext 16.61, MariaDB 10.11.

### 1.3 Outils

- Node 18 ou plus récent et Yarn 1, pour les builds et les tests front.
- Un navigateur sur ordinateur et un téléphone (ou l'émulation mobile du navigateur).

---

## 2. Sauvegarde de la production (lecture seule)

Sur le bench de production :

```bash
cd ~/frappe-bench && bench --site <production> backup --with-files
```

La commande affiche les chemins de trois fichiers : `…-database.sql.gz`, `…-files.tar` et `…-private-files.tar`. Copiez-les sur le serveur de recette.

Aucune autre commande n'est lancée sur la production.

---

## 3. Installation du bench et du site de recette

Toutes les commandes suivantes se lancent sur le **bench de recette**.

```bash
bench init --frappe-branch version-16 ~/recette-bench
```

```bash
cd ~/recette-bench && bench get-app erpnext --branch version-16
```

```bash
cd ~/recette-bench && bench get-app log <url-du-dépôt-log> --branch claude/hopeful-fermat-k8ndh2
```

Installez aussi les autres applications listées au §1.2. Alignez chaque application sur la version de production avec `git checkout <tag ou commit>` dans `apps/<app>`.

```bash
cd ~/recette-bench && bench new-site recette.local --admin-password <mot-de-passe>
```

```bash
cd ~/recette-bench && bench --site recette.local restore <…-database.sql.gz> --with-public-files <…-files.tar> --with-private-files <…-private-files.tar>
```

### 3.1 Neutraliser les effets externes, avant toute autre action

La copie de production contient de vrais clients, de vrais e-mails et de vrais abonnements aux notifications.

```bash
cd ~/recette-bench && bench --site recette.local scheduler disable
```

```bash
cd ~/recette-bench && bench --site recette.local set-config mute_emails 1
```

```bash
cd ~/recette-bench && bench --site recette.local set-config allow_tests true
```

`allow_tests` est écrit dans `sites/recette.local/site_config.json` : il ne concerne que ce site.

Vérifiez aussi les intégrations sortantes configurées dans le Desk : notifications push du portail, webhooks, géocodage. Désactivez-les ou pointez-les vers un environnement de test.

### 3.2 Migration

```bash
cd ~/recette-bench && bench --site recette.local migrate
```

Effets attendus, sans modification des données existantes :

- création du DocType Single **Parametres Analyses**, avec ses valeurs par défaut ;
- création de la table **Entrepot Non Vendable** ;
- ajout du champ « Entrepôts non commercialisables » dans **Parametres Livraison**.

La table est vide par défaut : seuls les lots périmés, les véhicules et le transit sont alors exclus du vendable.

La branche ne contient **aucun patch de données**, aucun champ personnalisé nouveau sur les DocTypes ERPNext et aucun index.

### 3.3 Builds

Les builds ne sont pas versionnés. Lancez-les depuis le bench, car `vite.config.ts` lit `../../../sites/common_site_config.json`.

```bash
cd ~/recette-bench/apps/log/Distribution && yarn install --frozen-lockfile && yarn build
```

```bash
cd ~/recette-bench/apps/log/ClientPortal && yarn install --frozen-lockfile && yarn build
```

```bash
cd ~/recette-bench && bench build --app log && bench --site recette.local clear-cache && bench restart
```

Le build du portail client produit `log/www/client.html`, dont dépend le test `test_pwa_icons` (§4.1).

---

## 4. Tests automatiques

### 4.1 Suite backend complète, sur un site de test vierge

Ne lancez pas `run-tests` sur la copie de production : les tests Frappe créent leurs propres enregistrements. Utilisez un site vierge du même bench :

```bash
cd ~/recette-bench && bench new-site tests.local --admin-password <mot-de-passe> --install-app erpnext --install-app log
```

```bash
cd ~/recette-bench && bench --site tests.local set-config allow_tests true
```

```bash
cd ~/recette-bench && bench --site tests.local run-tests --app log
```

Attendu : **817 tests, 0 échec** (référence : site de développement, 2026-12-01).

Les deux échecs historiques de `develop` sont résolus :

- `test_pwa_icons` passe dès que le build du portail client (§3.3) a été fait ;
- `test_distribution_departure` : le jeu de données du test a été complété (commit dédié, assertions inchangées).

### 4.2 Suite frontend

```bash
cd ~/recette-bench/apps/log && yarn --cwd Distribution test && yarn --cwd Distribution typecheck
```

Attendu : tous les tests passent, et aucune erreur de typage.

### 4.3 Contrôle d'intégration sur la copie de production

Ce contrôle est entièrement annulé à la fin (rollback).

```bash
cd ~/recette-bench && bench --site recette.local execute log.tests.integration_stock_sellable.run
```

Il passe par la vraie saisie de commande et par de vrais transferts et livraisons. Il vérifie :

- le stock vendable, y compris un lot qui se périme en stock ;
- les réservations : création, modification administrative, réduction, augmentation, changement d'entrepôt ;
- le rapport des réservations non couvertes et l'entrepôt en quarantaine ;
- Analyses et Pilotage, y compris la valorisation des lots au coût de l'entrepôt ;
- l'absence de requête par article.

Attendu : `25 / 25 contrôles réussis`.

Prérequis : deux dépôts de vente et un entrepôt de transit dans la société par défaut.

### 4.4 Réservations concurrentes (deux connexions MariaDB réelles)

```bash
cd ~/recette-bench && bench --site recette.local execute log.tests.concurrency_reservations.run
```

Chaque scénario lance deux processus, avec deux connexions et deux transactions distinctes, qui passent par `save_order`.

- Ce test **valide** ses transactions, car une connexion doit voir les données de l'autre.
- Toutes les données portent le préfixe `CC-RECETTE` et sont supprimées à la fin, y compris en cas d'échec.
- Le test se termine par « nettoyage complet ».

Attendu : `20 / 20 contrôles réussis ; nettoyage complet.` Durée : environ une minute.

| Scénario | Situation | Résultat attendu |
|---|---|---|
| Principal | Stock 100. A réserve 80 ; B réserve 60 en même temps. | B attend le verrou de A, puis est refusé (« seulement 20 »). En mode automatique, B est plafonné à 20. Jamais plus de 100 réservés. |
| Annulation | A réserve 80, puis annule (rollback). | B obtient ses 60. |
| Délai de verrou | A garde le verrou au-delà du délai de B. | B échoue proprement (`QueryTimeoutError`), sans réservation partielle. |
| Multi-articles | A et B réservent les mêmes articles, dans l'ordre inverse. | Pas d'interblocage : les verrous sont pris par ordre de code article. |
| Sans Bin | Article jamais stocké dans l'entrepôt. | 0 réservé, aucune erreur. |
| Modification concurrente | A porte sa commande à 90 pendant que B réserve. | B est refusé (« seulement 10 »). |
| Réception concurrente | Une réception arrive pendant une réservation. | La réservation attend la réception, puis voit le nouveau stock (150 vendables, 80 réservés). |
| Interblocage forcé | Un processus externe verrouille dans l'ordre inverse. | MariaDB détecte l'interblocage (1213). La victime est annulée en entier, la commande aboutit. |

Un seul scénario : `--kwargs "{'only': 'main'}"`.

### 4.5 Garanties et limites de la protection des réservations

**Garanties :**

- Le `Bin` de chaque article est verrouillé (`FOR UPDATE`) par ordre de code article.
- Sous ce verrou, le stock physique, les lots périmés et les réservations ouvertes sont relus **à jour** (lectures verrouillantes).
- La seconde transaction voit donc ce que la première a validé, malgré l'isolement REPEATABLE READ de MariaDB.
- Une transaction annulée ne laisse rien.
- Le code métier ne fait aucun commit intermédiaire.

**Limites :**

- Un article sans `Bin` dans l'entrepôt n'a rien à verrouiller. Comme son vendable est 0, aucune réservation n'est possible.
- Le portail B2B crée ses commandes sans contrôle de stock (inchangé, hors périmètre).
- Un délai de verrou dépassé (`innodb_lock_wait_timeout`, 50 s par défaut) renvoie une erreur à l'utilisateur, qui doit enregistrer à nouveau.
- Les réservations faites hors de LOG (Desk ERPNext, scripts) ne passent pas par ce contrôle.

---

## 5. Données historiques (copie de production)

Lancez les requêtes en lecture seule de `VALIDATION_ANALYSES.md` :

- §1.5 : cohérence Bin / Stock Ledger ;
- §4 : réservations, et en particulier les réservations déjà au-delà du vendable avant la mise en service ;
- S1 : lots migrés sans bundle.

Puis ouvrez **Pilotage › Stock › Réservations non couvertes**. Les réservations historiques qui dépassent le vendable y apparaissent. Elles sont conservées, ne sont jamais modifiées et peuvent être réduites à la main.

Contrôlez aussi **Pilotage › Stock › Péremption** :

- un lot est valorisé à sa valeur de lot, sinon au coût de stock de l'entrepôt, sinon au coût de la fiche article (marqué « ≈ ») ;
- sans aucune valorisation, la ligne affiche « Non estimable » au lieu de 0 ;
- comparez 3 lots au rapport *Stock Balance* d'ERPNext.

---

## 6. Performances

### 6.1 Mesure sur la copie de production

Lancez la mesure hors activité, sur la copie restaurée et migrée :

```bash
cd ~/recette-bench && bench --site recette.local execute log.analytics_benchmark.run --kwargs "{'periods': [30, 90, 365, 730], 'runs': 3}"
```

Pour 30, 90, 365 et 730 jours, et pour les vues Articles, Clients et Pilotage › Stock, le script donne :

- le temps total (meilleur et pire) ;
- le temps SQL et le temps Python ;
- le nombre de requêtes, et les 5 requêtes les plus lentes ;
- la taille JSON et le nombre de lignes.

Il n'écrit rien en base.

Charge : plusieurs connexions simultanées appellent la vue Articles sur 365 jours.

```bash
cd ~/recette-bench && bench --site recette.local execute log.analytics_benchmark.load --kwargs "{'days': 365, 'workers': 4, 'requests': 3}"
```

Temps de page : outils de développement du navigateur, onglet Réseau.

- Ouvrez **Pilotage › Aide à la décision**, puis **Pilotage › Stock**, sur ordinateur puis sur téléphone.
- Notez la durée de la requête `get_item_analytics` (*Waiting* et *Content Download*) et le moment où la page est stable.
- Mesurez aussi l'ouverture d'une commande et l'enregistrement d'une réservation.

Consignez les résultats dans le tableau du §6.3.

### 6.2 Référence indicative : jeu synthétique (ce ne sont PAS des données Modern Pharma)

Ces mesures ont été faites sur le site de développement, avec un jeu généré par `log.tests.benchmark_dataset`, puis supprimé :

- 1 500 articles, dont 20 % dormants ;
- 400 clients ;
- 43 800 BL et 258 825 lignes de BL sur 730 jours ;
- 291 300 écritures de stock avec bundles de lots ;
- 4 500 lots, dont un périmé par article ;
- 2 347 lignes de commandes ouvertes.

Machine : 4 cœurs, MariaDB 10.11 non optimisé, serveur de développement sans nginx.

Ce jeu est **pessimiste sur les lots** : chaque article a un lot périmé et un lot proche de la DLC. La lecture des soldes de lots porte donc sur tous les articles.

| Période | Vue | Total (s) | SQL (s) | Python (s) | Requêtes | JSON (Ko) | Lignes |
|---|---|---|---|---|---|---|---|
| 30 j | Articles | 3,54 | 3,29 | 0,25 | 44 | 7 281 | 1 504 |
| 30 j | Clients | 0,95 | 0,78 | 0,17 | 13 | 460 | 399 |
| 30 j | Pilotage › Stock | 1,67 | 1,63 | 0,03 | 61 | 5 | – |
| 90 j | Articles | 3,86 | 3,54 | 0,32 | 44 | 7 322 | 1 504 |
| 90 j | Clients | 1,42 | 1,12 | 0,30 | 13 | 464 | 401 |
| 90 j | Pilotage › Stock | 1,62 | 1,60 | 0,02 | 20 | 5 | – |
| 365 j | Articles | 5,61 | 5,01 | 0,60 | 44 | 7 332 | 1 504 |
| 365 j | Clients | 3,53 | 2,67 | 0,85 | 13 | 468 | 401 |
| 365 j | Pilotage › Stock | 1,69 | 1,66 | 0,03 | 20 | 5 | – |
| 730 j | Articles | 5,87 | 5,36 | 0,51 | 44 | 7 319 | 1 504 |
| 730 j | Clients | 3,30 | 2,51 | 0,79 | 13 | 463 | 401 |
| 730 j | Pilotage › Stock | 1,66 | 1,64 | 0,02 | 20 | 5 | – |

Pilotage › Stock fait 61 requêtes au premier appel, puis 20 : les métadonnées sont alors en cache Frappe.

**Charge** (Articles, 365 jours, 3 appels par connexion) :

| Connexions simultanées | Médiane (s) | p95 (s) | Max (s) | Débit (appels/min) |
|---|---|---|---|---|
| 1 | 6,09 | 6,09 | 6,22 | 9,7 |
| 4 | 9,26 | 9,68 | 9,91 | 25,4 |
| 8 | 17,21 | 20,58 | 20,98 | 27,2 |

**HTTP et navigateur**, avec le serveur de développement :

- `get_item_analytics` sur 30 jours répond en 3,7 s, et en 6,1 s sur 365 jours ;
- la réponse fait 5,8 Mo, et 477 Ko une fois compressée par gzip, ce que fait nginx en production ;
- la page Aide à la décision (90 jours) est stable en 6,3 s sur ordinateur et en 5,6 s sur téléphone, sans débordement horizontal.

**Lecture :**

- Le nombre de requêtes ne dépend ni de la période ni du nombre d'articles.
- Le temps est surtout du SQL. La requête dominante (1,1 à 1,8 s) lit les soldes de lots dans les bundles : elle ne dépend pas de la période.
- Sur 365 et 730 jours, la vue Articles dépasse l'objectif proposé de 5 s.
- Sous charge, la base est le goulot : au-delà de 4 consultations simultanées, la latence croît à peu près linéairement.
- La réponse Articles est volumineuse (≈ 5 Ko par article avant compression).

**Aucun index ni cache n'a été ajouté.** Conformément à la règle, la décision se prend sur les mesures de la copie de production. Si l'objectif n'y est pas atteint, les pistes à étudier, dans l'ordre, sont :

1. limiter la lecture des soldes de lots aux bundles des articles concernés, ou ajouter un index adapté sur `Serial and Batch Entry` ;
2. un index sur `Stock Ledger Entry (posting_date)` ;
3. un cache par société et par période ;
4. alléger la réponse Articles.

### 6.3 Résultats sur la copie de production (à remplir)

| Période | Vue | Total (s) | SQL (s) | Python (s) | Requêtes | JSON (Ko) | Lignes | Page (s) |
|---|---|---|---|---|---|---|---|---|
| 30 j | Articles | | | | | | | |
| 30 j | Clients | | | | | | | |
| 30 j | Pilotage › Stock | | | | | | | |
| 90 j | Articles | | | | | | | |
| 90 j | Clients | | | | | | | |
| 90 j | Pilotage › Stock | | | | | | | |
| 365 j | Articles | | | | | | | |
| 365 j | Clients | | | | | | | |
| 365 j | Pilotage › Stock | | | | | | | |
| 730 j | Articles | | | | | | | |
| 730 j | Clients | | | | | | | |
| 730 j | Pilotage › Stock | | | | | | | |

| Charge (365 j) | Médiane (s) | p95 (s) | Débit (appels/min) |
|---|---|---|---|
| 4 connexions | | | |

| Action | Temps (s) |
|---|---|
| Ouverture d'une commande | |
| Enregistrement d'une réservation | |

---

## 7. Checklist fonctionnelle

Cochez chaque ligne et notez l'écart éventuel. « Navigateur » signifie une vérification visuelle sur ordinateur **et** sur téléphone.

### Paramétrage

- [ ] **Parametres Analyses**
  - visible et modifiable par un Responsable, refusé aux autres rôles ;
  - valeurs par défaut : 90 / 7 / 120 / 7 / 10 % / 5 % / 20 % / 7 / 30 ;
  - un seuil incohérent est refusé, avec un message en français.
- [ ] **Parametres Livraison › Stock vendable**
  - ajouter un entrepôt avec le motif « Quarantaine » : son stock n'est plus vendable ;
  - le retirer : le stock redevient vendable.

### Analyses (lots 1, 2 et 2.1)

- [ ] **Stock moyen** : début, fin et moyenne conformes au rapport *Stock Balance* pour 3 articles (`VALIDATION_ANALYSES.md` §1).
- [ ] **Fiabilité des coûts** : statuts « historique », « élevée », « modérée » et « insuffisante » cohérents (§2).
- [ ] **Remises** : remise = tarif du BL × quantité − CA net. Un changement de tarif ne crée pas de remise.
- [ ] **Filtre client** : rotation, GMROI, couverture et matrice sont masqués.
- [ ] **Impacts** : cinq natures séparées, sans total, et sans double comptage.
- [ ] **Actions prioritaires** : niveaux urgent, prioritaire et à planifier, avec leur justification.
- [ ] **Rupture** : S3, S4 et S5 conformes ; panneau « Risque de rupture » lisible (navigateur).
- [ ] **Lots** : S1, S2, S6 et S7 conformes ; les lots non évalués sont affichés comme tels.
- [ ] **Export CSV** : s'ouvre dans un tableur.

### Stock vendable et réservations

- [ ] **Saisie de commande** sur un article avec lots périmés : le disponible baisse, et la fiche affiche « dont N non vendables » (navigateur).
- [ ] **Création** : la réservation automatique est plafonnée au vendable. Une saisie au-delà est refusée (« seulement N disponible(s) »).
- [ ] **Modification administrative** d'une commande réservée dont le stock est devenu périmé : date ou prix modifié, réservation inchangée, enregistrement accepté. Même test sur une commande validée.
- [ ] **Réduction** : toujours acceptée.
- [ ] **Augmentation** : seul le supplément est contrôlé.
- [ ] **Changement d'article ou d'entrepôt** : contrôlé comme une nouvelle réservation.
- [ ] **Commande partiellement livrée** (S9) : la réservation ouverte reste acquise.
- [ ] **Deux postes** réservent en même temps les dernières unités : la seconde sauvegarde attend, puis est plafonnée ou refusée (complète le §4.4).
- [ ] **Portail B2B** : inchangé. Aucun contrôle de stock, aucune quantité affichée.

### Préparation

- [ ] Stock uniquement périmé : création refusée, avec « N en lots périmés ».
- [ ] Stock uniquement en véhicule : création refusée, avec « N chargé(s) en véhicule ».
- [ ] Retour au dépôt : après le transfert, la liste peut être créée.
- [ ] Stock mixte : seuls les lots valables sont proposés. Un lot à DLC du jour est proposé.
- [ ] Préparation partielle : pas de double déduction.
- [ ] Lot périmé sur une liste brouillon : réaffecté. Déjà prélevé : la création du BL est bloquée (existant).

### Réception

- [ ] Réception d'un lot périmé la veille : refusée par ERPNext (message natif en anglais, voir `RECOMMANDATION_RECEPTION.md`).
- [ ] Réception d'un lot à DLC du jour : acceptée.

### Catalogue et Pilotage

- [ ] **Fiche article › Stock** : entrepôts de la société, colonne « dont périmés », disponible = vendable − max(commandé, réservé).
- [ ] **Pilotage › Stock › Réservations non couvertes** : articles, déficits et commandes liées. Rien n'est modifié ; le lien ouvre la commande.
- [ ] **Pilotage › Stock › Péremption** : montants limités à la société (S10). Valorisation conforme au §5, avec « Non estimable » au lieu de 0.
- [ ] **Pilotage › Stock › Lignes non réservées** : périmètre inchangé, commandes validées uniquement. Une ligne partiellement livrée et partiellement réservée est comptée (S9).

### Rendu (navigateur, ordinateur et téléphone)

- [ ] Pages **Aide à la décision**, **Pilotage › Stock**, **Fiche article** et **Saisie de commande** :
  - pas de débordement horizontal ;
  - info-bulles accessibles au clavier ;
  - thème sombre lisible.

---

## 8. Critères de validation

La recette est validée si :

1. la suite backend (§4.1) passe à 100 % ;
2. la suite frontend et le typage (§4.2) passent ;
3. le contrôle d'intégration (§4.3) donne 25 / 25 sur la copie de production ;
4. le test de concurrence (§4.4) donne 20 / 20, avec « nettoyage complet », sur la copie de production ;
5. la checklist (§7) est complète, et chaque écart est corrigé ou accepté par écrit ;
6. les tableaux du §6.3 sont remplis, et les temps sont jugés acceptables par Modern Pharma ;
7. les réservations historiques non couvertes (§5) sont connues, et leur traitement manuel est décidé.

Un temps jugé trop long ne bloque pas la recette fonctionnelle. Il déclenche l'étude d'une optimisation (§6.2), mesurée avant et après.

---

## 9. Retour arrière

### Sur le bench de recette

```bash
cd ~/recette-bench && bench --site recette.local restore <…-database.sql.gz> --with-public-files <…-files.tar> --with-private-files <…-private-files.tar>
```

```bash
cd ~/recette-bench/apps/log && git checkout develop
```

Ou, plus simplement, supprimez le bench de recette.

### Après une future mise en production (pour mémoire, hors de cette recette)

1. Faites une sauvegarde juste avant la mise en production (§2).
2. En cas de problème, remettez `apps/log` sur le commit précédent, puis refaites les builds (§3.3).
3. Lancez `bench --site <production> migrate`, puis `bench restart`.

Les deux DocTypes ajoutés (`Parametres Analyses`, `Entrepot Non Vendable`) peuvent rester en base sans effet. Le code précédent ne les lit pas.

Aucune donnée métier n'est transformée par la migration. La restauration de la base n'est donc nécessaire que si des commandes ont été saisies avec un comportement jugé incorrect.
