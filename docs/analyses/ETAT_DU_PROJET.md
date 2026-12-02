# Analyses et stock vendable : état du projet

Document de référence, mis à jour le 2026-12-02, après validation du rapport de stabilisation finale.

- Branche : `claude/hopeful-fermat-k8ndh2`, gelée dans son état stable. Elle n'est pas fusionnée dans `develop` et n'est déployée nulle part.
- Prochaine étape : la recette sur une copie de la production Modern Pharma (`RECETTE.md`).
- Règle : aucune nouvelle fonctionnalité. Pas de fusion dans `develop` ni de mise en production sans autorisation explicite du responsable.

Documents liés :

| Document | Contenu |
|---|---|
| `RECETTE.md` | Procédure de recette unique : installation, tests, benchmark, checklist, critères, retour arrière |
| `VALIDATION_ANALYSES.md` | Formules détaillées, requêtes SQL de contrôle, scénarios S1 à S10 |
| `PLAN_STOCK_VENDABLE.md` | Analyse initiale et plan de l'alignement du stock vendable (historique) |
| `RECOMMANDATION_RECEPTION.md` | Réception des lots périmés : constat et limites |

---

## 1. Avancement

| Lot | Contenu | Statut |
|---|---|---|
| 1 | Fiabilité analytique : stock moyen, coûts, remises, filtre client | Terminé techniquement, validé |
| 2 | Moteur décisionnel : paramètres, disponibilité, FEFO, rupture, impacts, priorités | Terminé techniquement, validé |
| 2.1 | Consolidation : soldes de lots, simulation chronologique, fiabilité des approvisionnements, périmètre société | Terminé techniquement, validé |
| 2.2 | Stock vendable unifié, réservations concurrentes, valorisation des lots dans Pilotage, stabilisation | Terminé techniquement, validé |
| Recette | Sur une copie de la production Modern Pharma | **À faire : prochaine étape** |
| 3 | Customer Intelligence | Non commencé |
| 4 | Actions décisionnelles exécutables | Non commencé |

Le statut « terminé techniquement » ne vaut pas validation sur données réelles : celle-ci se fait en recette.

---

## 2. Décisions métier validées

### Analyses

- **Fiabilité des coûts**, selon la part du CA au coût estimé :

  | Part du CA au coût estimé | Statut |
  |---|---|
  | 0 % | Historique |
  | moins de 5 % | Élevée |
  | 5 % à moins de 20 % | Modérée |
  | 20 % et plus | Insuffisante |

  - Sans coût de substitution fiable, le statut est toujours « Insuffisante ».
  - Si seul le tarif d'achat est connu, le statut est au mieux « Modérée ».
- **Paramètres** dans un DocType Single séparé, `Parametres Analyses`.
  - Pas de surcharge par article, marque ou groupe pour l'instant.
  - Le seuil « DLC proche » reste uniquement dans `Parametres Livraison` (source unique), et s'affiche en lecture seule dans Analyses.
- **Prudence sur les montants.**
  - Une perte estimée n'est jamais présentée comme certaine : elle est précédée de « ≈ ».
  - Les cinq natures d'impact ne sont jamais additionnées.
  - Un montant impossible à estimer s'affiche « Non estimable », jamais 0.
- **Moteur de prévision.** Les hypothèses actuelles sont conservées jusqu'à observation sur données réelles : les engagements clients consomment la prévision, sans double comptage.
- **Filtre client.** Il masque rotation, GMROI, couverture et matrice, qui n'ont pas de sens pour un seul client.

### Stock vendable et réservations

- Le stock vendable exclut :
  - les lots périmés ;
  - le stock chargé en véhicule ou en transit ;
  - les entrepôts déclarés non commercialisables.
- Une réservation n'est **jamais annulée automatiquement**.
- Une **modification administrative** (date, prix, autre ligne) n'est jamais bloquée par le stock.
- Une **réduction** de réservation est toujours acceptée.
- Une **augmentation** ou une **nouvelle réservation** est contrôlée contre le vendable. Un changement d'article ou d'entrepôt compte comme une nouvelle réservation.
- Les réservations historiques au-delà du vendable sont conservées et signalées dans le rapport « Réservations non couvertes ». Leur traitement est manuel.
- Le contrôle de création des listes de préparation exclut le stock en véhicule.

### Ce qui reste inchangé (décision)

- **Portail B2B** : aucun contrôle de disponibilité, aucune quantité en stock affichée au client. C'est un choix commercial.
- **Réception** : aucune règle commerciale ajoutée. ERPNext v16 refuse nativement un lot déjà périmé ; ce contrôle est conservé sans contournement. Ne sont **pas** implémentés : alertes, durée minimale de commercialisation, validations exceptionnelles, quarantaine automatique.
- **Indicateur « Lignes non réservées »** : son périmètre reste les commandes validées.

### Performances

- Aucun index ni cache n'est ajouté avant une mesure sur une copie de la production.
- Les temps mesurés sur données synthétiques sont jugés acceptables à ce stade (§7).

---

## 3. Définitions des indicateurs

Les formules complètes et les requêtes de contrôle sont dans `VALIDATION_ANALYSES.md`, aux sections indiquées.

### Performance (lot 1)

| Indicateur | Définition |
|---|---|
| CA livré | Σ montant net des lignes de BL validés de la période, retours déduits (§2) |
| Coût | Coût historique de la ligne (`incoming_rate`). Sinon un coût estimé, signalé par le statut de fiabilité. |
| Remise accordée | Σ (tarif du BL × quantité) − CA net, sur les lignes ayant un tarif. Un changement de tarif ultérieur ne crée pas de remise. |
| Stock moyen | Moyenne des valeurs de fin de journée sur la période. Elle est reconstituée depuis le Bin et les mouvements du Stock Ledger (§1.2). |
| Rotation | Coût des ventes annualisé / stock moyen |
| GMROI | Marge × 365 / jours / stock moyen. Le KPI global vaut Σ marges / Σ stocks moyens, et non la moyenne des GMROI (§1.3). |
| « n.d. » | Historique de stock incohérent ou stock moyen nul. L'article est compté dans le bandeau de fiabilité. |

### Stock et disponibilité (lots 2, 2.1 et 2.2)

| Quantité | Définition |
|---|---|
| Stock physique | Bin de tous les entrepôts de la société, véhicules compris |
| Stock vendable | Voir §4 |
| Réservé | Σ par ligne de (réservation stockée − quantité sortie du dépôt), jamais négatif |
| Engagement d'une ligne | max(reste à sortir, réservation ouverte) |
| Disponible à la vente | Vendable − réservé |
| Disponible net | Vendable − Σ engagements par ligne |
| Quantité sortie du dépôt | BL validés, plus BL brouillons déjà chargés en véhicule |

### Décision (lots 2 et 2.1)

- **Péremption (FEFO).**
  - Simulation jour par jour : la demande écoule les lots valables par DLC croissante. Un lot affecté par une liste de préparation sort en priorité.
  - Chaque lot reçoit une seule catégorie : périmé, probablement écoulé, à risque ou non évalué (§5).
- **Rupture.**
  - Simulation chronologique sur l'horizon max(délai de réapprovisionnement, couverture faible), selon deux scénarios.
  - Scénario prudent : seules les réceptions datées dans l'horizon sont comptées.
  - Scénario optimiste : les réceptions en retard ou sans date sont supposées arriver aujourd'hui.
  - La demande non servie est reportée, pas comptée d'office comme perdue (§6).
- **Impacts.** Cinq natures séparées, sans total :
  - pertes réalisées ;
  - écarts commerciaux ;
  - capital immobilisé ;
  - capital menacé ;
  - marge future menacée.

  Une même valeur de stock n'est comptée qu'une fois.
- **Priorités.** Paliers urgent, prioritaire et à planifier. À palier égal, les données fiables passent avant les autres, puis le montant décroissant. La justification est affichée (§7).

### Pilotage › Stock

| Indicateur | Définition |
|---|---|
| Lignes non réservées | Lignes de commandes **validées**, non clôturées et pas entièrement livrées, dont la quantité commandée − max(réservé, sorti du dépôt) est positive. Le reste est valorisé au prix net de la ligne. |
| Réservations non couvertes | Articles dont les réservations ouvertes d'un dépôt dépassent son stock vendable : déficit et commandes liées. Lecture seule. |
| Péremption | Lots périmés ou proches de la DLC, limités à la société, valorisés selon la règle ci-dessous. |

**Valorisation d'un lot**, par ordre de priorité :

1. valeur propre du lot (lots à valorisation par lot) ;
2. coût du stock de l'entrepôt (valeur / quantité du Bin) ;
3. coût de la fiche article, marqué « ≈ » (estimation) ;
4. sinon « Non estimable » : le lot est compté à part et exclu des montants.

---

## 4. Règles de calcul du stock vendable

Source unique : `log/stock_sellable.py`. Saisie de commande, réservations, préparation, catalogue, Analyses et Pilotage l'utilisent tous.

**Vendable d'un entrepôt = stock physique (Bin) − lots périmés de cet entrepôt.**

Ce vendable vaut 0 si l'entrepôt est :

- un entrepôt de véhicule ou de transit ;
- ou un entrepôt déclaré dans `Parametres Livraison` › « Entrepôts non commercialisables » (table `Entrepot Non Vendable`, vide par défaut).

Règles :

- **Lot périmé** : DLC strictement antérieure à aujourd'hui. Un lot reste vendable le jour de sa DLC.
- **Soldes de lots** :
  - les deux sources sont additionnées, en valeurs signées, avant le filtrage des soldes : bundles (`Serial and Batch Entry`) et ancien champ `batch_no` ;
  - les soldes sont calculés par société et par entrepôt ;
  - `Batch.batch_qty` n'est pas utilisé ;
  - les lots désactivés encore en stock sont comptés.
- **Niveau société** (Analyses, préparation) : somme des dépôts de vente de la société, hors véhicules et transit.
- **Disponible en saisie de commande** : vendable de l'entrepôt − réservations ouvertes des autres commandes.
- **Le vendable peut être inférieur aux réservations existantes.** Le disponible est alors négatif, et le cas apparaît dans « Réservations non couvertes ».

---

## 5. Mécanisme de réservation : garanties et limites

### Garanties

Vérifiées par un test réel avec deux connexions MariaDB (8 scénarios, 20 contrôles, `RECETTE.md` §4.4).

1. **Verrou.** À l'enregistrement, le `Bin` de chaque article concerné est verrouillé (`SELECT … FOR UPDATE`), par ordre de code article. Il n'y a donc pas d'interblocage entre deux commandes.
2. **Lecture à jour sous le verrou.** Le stock physique, les lots périmés et les réservations ouvertes sont relus avec des lectures verrouillantes. La seconde transaction voit ce que la première a validé, malgré l'isolement REPEATABLE READ de MariaDB.
   - Défaut corrigé : avant ce correctif, 140 unités pouvaient être réservées pour 100 en stock.
3. **Jamais plus que le vendable.** Une demande au-delà est refusée (« seulement N disponible(s) »). En mode automatique, la réservation est plafonnée.
4. **Atomicité.** Une transaction annulée, ou un délai de verrou dépassé, ne laisse aucune réservation partielle. Le code métier ne fait aucun commit intermédiaire.
5. **Réceptions concurrentes.** Une réservation qui attend une réception voit le stock reçu.
6. **Interblocage externe.** MariaDB le détecte (erreur 1213) et annule une seule des transactions, entièrement.

### Limites

- **Réservations faites depuis le Desk ERPNext : non contrôlées.**
  - Le champ « Qté réservée » (`custom_qte_reservee`) de la ligne de commande est modifiable dans le formulaire Sales Order du Desk, y compris après validation.
  - Aucun contrôle serveur ne s'applique à ce chemin : pas de verrou, pas de comparaison au vendable.
  - Une saisie dans le Desk peut donc dépasser le stock vendable. Le dépassement apparaît ensuite dans « Réservations non couvertes ».
  - Les scripts, imports de données et appels directs à l'API ERPNext sont dans le même cas.
  - Recommandation d'usage : ne saisir les réservations que dans LOG (saisie de commande).
  - Un contrôle côté Desk serait une évolution, à décider : il n'est pas prévu dans le périmètre actuel.
- **Portail B2B** : il crée ses commandes sans réservation ni contrôle de stock. C'est une décision.
- **Article sans `Bin` dans l'entrepôt** : il n'y a rien à verrouiller. Le vendable est 0 : aucune réservation n'est acceptée.
- **Délai de verrou** (`innodb_lock_wait_timeout`, 50 s par défaut) : en cas de dépassement, l'utilisateur reçoit une erreur et doit enregistrer à nouveau.
- **Péremption après réservation** : une réservation reste acquise même si son stock se périme ensuite. Elle est signalée, jamais annulée.
- **Réservation native ERPNext** : les « Stock Reservation Entry » ne sont pas utilisées par LOG ni prises en compte dans ce mécanisme.

---

## 6. Résultats définitifs des tests (site de développement, 2026-12-01)

Environnement : Frappe 16.62, ERPNext 16.61, MariaDB 10.11.

| Suite | Commande | Résultat |
|---|---|---|
| Backend complet | `bench --site <site> run-tests --app log` | **817 tests, 0 échec** |
| Frontend | `yarn --cwd Distribution test` | **510 tests** (73 fichiers), 0 échec |
| Typage | `yarn --cwd Distribution typecheck` | 0 erreur |
| Intégration sur base réelle | `bench --site <site> execute log.tests.integration_stock_sellable.run` | **25 / 25**, tout annulé |
| Concurrence (2 connexions MariaDB) | `bench --site <site> execute log.tests.concurrency_reservations.run` | **20 / 20**, nettoyage complet |

Échecs historiques de `develop`, résolus :

- `test_pwa_icons` : ce test dépend du build du portail client (`log/www/client.html`, non versionné). Il passe une fois ce build fait.
- `test_distribution_departure` : le jeu de données du test était périmé depuis le regroupement des BL en visites (commit 6360d88). Il a été complété dans un commit dédié, avec des assertions inchangées.

Ces résultats sont à reproduire en recette (`RECETTE.md` §4).

---

## 7. Performances et optimisations différées

### Mesures sur jeu synthétique

Ces mesures **ne sont pas** faites sur des données Modern Pharma.

- Jeu : 1 500 articles, 259 000 lignes de BL, 291 000 écritures de stock.
- Machine : 4 cœurs.

| Vue | 30 j | 90 j | 365 j | 730 j |
|---|---|---|---|---|
| Articles | 3,5 s | 3,9 s | 5,6 s | 5,9 s |
| Clients | 1,0 s | 1,4 s | 3,5 s | 3,3 s |
| Pilotage › Stock | 1,7 s | 1,6 s | 1,7 s | 1,7 s |

Sous charge (vue Articles, 365 j) :

| Connexions simultanées | Médiane |
|---|---|
| 4 | 9,3 s |
| 8 | 17,2 s |

Réponse de la vue Articles : 5,8 Mo, soit environ 480 Ko compressés par gzip.

Le détail est dans `RECETTE.md` §6.2. Ces temps sont jugés acceptables à ce stade.

### Optimisations différées

À décider **uniquement** après le benchmark sur la copie de production (`RECETTE.md` §6.3). Chaque optimisation est mesurée avant et après. Par ordre d'étude :

1. **Lecture des soldes de lots** dans les bundles : c'est la requête dominante (1,1 à 1,8 s), et elle ne dépend pas de la période. Pistes : la restreindre aux bundles des articles concernés, ou ajouter un index adapté sur `Serial and Batch Entry`.
2. **Index sur `Stock Ledger Entry (posting_date)`** : utile pour le stock moyen sur de longues périodes.
3. **Cache** par société et par période, invalidé à chaque mouvement de stock ou BL validé.
4. **Allègement de la réponse de la vue Articles** : environ 5 Ko par article avant compression.
5. **Instantanés journaliers** du stock, si les options précédentes ne suffisent pas.

Aucune de ces optimisations n'est implémentée.

---

## 8. Roadmap restante

1. **Recette sur une copie de la production Modern Pharma** : prochaine étape, selon `RECETTE.md`. Elle comprend :
   - un bench dédié ;
   - les tests automatiques ;
   - les contrôles d'intégration et de concurrence ;
   - les données historiques ;
   - le benchmark ;
   - la checklist fonctionnelle.
2. **Décisions après recette** :
   - optimisations de performance (§7) ;
   - traitement des réservations historiques non couvertes ;
   - éventuel contrôle des réservations saisies dans le Desk (§5) ;
   - éventuelles évolutions de la réception, en suspens dans `RECOMMANDATION_RECEPTION.md` : réceptions antidatées, avertissement sur DLC courte, traduction du message natif.
3. **Intégration dans `develop`**, puis mise en production : uniquement sur autorisation explicite.
4. **Lot 3, Customer Intelligence** : non commencé, à engager après validation de la recette.
   - clients absents et en décroissance ;
   - segmentation RFM ;
   - recommandations commerciales.
5. **Lot 4, actions décisionnelles exécutables** : non commencé.
   - intégration aux documents métier existants ;
   - création de propositions ou de brouillons ;
   - affectation des actions ;
   - suivi et mesure des résultats.

   Aujourd'hui, les actions prioritaires d'Analyses sont uniquement des recommandations affichées : aucune n'est exécutable.

Chaque lot doit fonctionner indépendamment des suivants et sera présenté pour validation avant le suivant.
