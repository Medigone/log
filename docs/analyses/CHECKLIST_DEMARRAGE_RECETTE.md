# Checklist de démarrage : recette Modern Pharma

À compléter **avant** d'ouvrir la recette fonctionnelle.

- La procédure détaillée est dans `RECETTE.md` ; les numéros de section ci-dessous (§) y renvoient.
- Les décisions, les définitions et les limites sont dans `ETAT_DU_PROJET.md`.

Règle : la recette démarre seulement quand toutes les lignes **bloquantes** (🔴) sont cochées.

| Champ | Valeur |
|---|---|
| Date prévue de démarrage | |
| Responsable de la recette (Modern Pharma) | |
| Référent technique (installation, tests) | |
| Branche et commit testés | `claude/hopeful-fermat-k8ndh2` @ ________ |

---

## A. Organisation et décisions

- [ ] 🔴 Le responsable de la recette côté Modern Pharma est nommé ; il valide les écarts.
- [ ] 🔴 Le référent technique est nommé ; il installe le bench, lance les tests et le benchmark.
- [ ] Testeurs désignés, au moins un par rôle utilisé au quotidien :
  - responsable ;
  - saisie de commande ;
  - préparation ;
  - planification ;
  - livraison, si concernée.
- [ ] Créneau réservé hors activité pour le benchmark (§6.1), pour ne pas fausser les mesures.
- [ ] Mode de suivi des écarts choisi : tableau du §G ou outil de tickets.
- [ ] Rappel partagé avec l'équipe :
  - la recette se fait sur une **copie**, rien n'est saisi en production ;
  - aucune fusion dans `develop` ni mise en production sans autorisation explicite.

## B. Infrastructure (§1)

- [ ] 🔴 **Bench de recette dédié**, distinct du bench de production : autre répertoire, conteneur ou serveur.
  - Le code et les builds d'une app sont partagés par tous les sites d'un bench.
- [ ] 🔴 Base de données de recette séparée, ou utilisateur MariaDB dédié.
- [ ] 🔴 Versions relevées sur la production, en lecture seule (`bench version`, `bench --site <production> list-apps`) :

  | Élément | Version en production |
  |---|---|
  | Frappe | |
  | ERPNext | |
  | Autres apps | |

- [ ] 🔴 Le bench de recette a les mêmes versions et les mêmes applications.
- [ ] Machine de recette de puissance comparable à la production (cœurs, mémoire, disque), pour que le benchmark soit représentatif. Caractéristiques notées : ________
- [ ] Node 18 ou plus récent et Yarn 1 installés (builds et tests front).
- [ ] Accès SSH et accès au Desk de recette donnés au référent technique.

## C. Données (§2, §3)

- [ ] 🔴 Sauvegarde **récente** de la production (`bench --site <production> backup --with-files`). Les trois fichiers ont été copiés vers la recette. Date de la sauvegarde : ________
- [ ] 🔴 Restauration terminée sur `recette.local`, sans erreur.
- [ ] La sauvegarde couvre au moins 24 mois d'historique, si disponible (benchmark 730 jours). Profondeur réelle : ________
- [ ] Volumétrie notée, pour comparaison avec le jeu synthétique :

  | Volume | Valeur |
  |---|---|
  | Articles actifs | |
  | Clients | |
  | Lignes de BL sur 2 ans | |
  | Écritures de stock | |
  | Lots en stock | |
  | Commandes ouvertes | |

## D. Neutralisation des effets externes (§3.1)

Ces étapes se font **avant toute autre action** sur la copie, car elle contient de vrais clients.

- [ ] 🔴 Planificateur désactivé (`bench --site recette.local scheduler disable`).
- [ ] 🔴 E-mails coupés (`bench --site recette.local set-config mute_emails 1`).
- [ ] 🔴 Notifications push du portail client désactivées ou redirigées.
- [ ] 🔴 Webhooks et intégrations sortantes (géocodage, routage, autres) désactivés ou pointés vers un environnement de test.
- [ ] `allow_tests` activé sur le **seul** site de recette (`set-config allow_tests true`).
- [ ] Bandeau ou nom de site explicite (« RECETTE »), pour éviter toute confusion avec la production.

## E. Installation et contrôles techniques de démarrage (§3.2, §3.3, §4)

- [ ] 🔴 Branche installée dans `apps/log` du bench de recette. Commit noté en tête de document.
- [ ] 🔴 `bench --site recette.local migrate` terminé sans erreur. Contrôles :
  - `Parametres Analyses` existe, avec ses valeurs par défaut ;
  - `Parametres Livraison` affiche « Entrepôts non commercialisables », vide.
- [ ] 🔴 Builds faits : Distribution et ClientPortal, puis `clear-cache` et `restart`.
- [ ] 🔴 La société par défaut a **deux dépôts de vente** et **un entrepôt de transit**. C'est un prérequis du contrôle d'intégration.
- [ ] 🔴 Suite backend sur un site vierge `tests.local` (§4.1). Attendu : 817 tests, 0 échec. Obtenu : ________
- [ ] 🔴 Suite frontend et typage (§4.2). Attendu : 510 tests, 0 erreur. Obtenu : ________
- [ ] 🔴 Contrôle d'intégration sur la copie (§4.3). Attendu : 25 / 25. Obtenu : ________
- [ ] 🔴 Test de concurrence sur la copie (§4.4). Attendu : 20 / 20, nettoyage complet. Obtenu : ________
- [ ] Contrôle rapide : connexion avec un compte Responsable, puis ouverture d'**Aide à la décision** et de **Pilotage › Stock** sans erreur.

## F. Préparation fonctionnelle

- [ ] 🔴 Un compte de test par rôle (§A), avec les mêmes rôles qu'en production. Les mots de passe ne sont communiqués qu'aux testeurs.
- [ ] **6 articles témoins** choisis dans les données réelles (`VALIDATION_ANALYSES.md` §0) :

  | Profil | Article |
  |---|---|
  | Best-seller | |
  | Sans vente sur la période | |
  | Réapprovisionné pendant la période | |
  | Avec retours clients | |
  | Géré par lots, DLC à moins de 60 jours | |
  | Présent dans un véhicule | |

- [ ] Article avec **lot périmé encore en stock** identifié (scénario S6) : ________
- [ ] Commande **partiellement livrée et réservée** identifiée (scénario S9) : ________
- [ ] Entrepôt de test choisi pour l'essai « Quarantaine » (checklist §7, Paramétrage) : ________
- [ ] Deux postes disponibles en même temps pour l'essai de réservations simultanées (§7).
- [ ] Un téléphone, ou l'émulation mobile du navigateur, pour les contrôles de rendu.
- [ ] Rapport *Stock Balance* d'ERPNext accessible aux testeurs (contrôles du stock moyen et de la valorisation des lots).

## G. Points à arbitrer pendant ou après la recette

Ces sujets sont connus. Ils ne sont pas bloquants pour démarrer :

- [ ] Liste des **réservations historiques non couvertes** (Pilotage › Stock) exportée en début de recette, pour décider de leur traitement manuel.
- [ ] Usage des **réservations saisies depuis le Desk ERPNext** recensé : qui les saisit, à quelle fréquence. Ce chemin n'est pas contrôlé (`ETAT_DU_PROJET.md` §5).
- [ ] **Objectif de temps de réponse** fixé par Modern Pharma pour Aide à la décision. Proposition : 5 s.
- [ ] **Réceptions antidatées** : existent-elles en pratique ? (`RECOMMANDATION_RECEPTION.md`)

## H. Journal des écarts (modèle)

| N° | Date | Testeur | Écran ou étape (§) | Constat | Attendu | Gravité (bloquant / majeur / mineur) | Décision | Statut |
|---|---|---|---|---|---|---|---|---|
| 1 | | | | | | | | |

---

## Feu vert de démarrage

- [ ] Toutes les lignes 🔴 des sections A à F sont cochées.
- [ ] Les résultats des tests automatiques (§E) sont reportés.

Signatures :

| Rôle | Nom | Date |
|---|---|---|
| Responsable recette | | |
| Référent technique | | |

Une fois le feu vert donné, dérouler `RECETTE.md` à partir du §5 (données historiques), puis le §6 (performances) et le §7 (checklist fonctionnelle).
