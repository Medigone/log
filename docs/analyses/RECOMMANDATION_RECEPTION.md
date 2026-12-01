# Réception de lots périmés ou à DLC courte : constat et recommandation

Statut : **constat vérifié ; aucune évolution n'est implémentée ni prévue dans ce lot.**
Les validations natives d'ERPNext sont conservées telles quelles et ne sont contournées nulle part.

## Constat (vérifié sur ERPNext v16, site de développement, le 2026-12-01)

1. **ERPNext v16 refuse nativement la réception d'un lot déjà périmé.**
   - Le contrôle est fait dans `StockController.validate_serialized_batch` → `validate_batch_is_usable`.
   - Il s'applique à tout document de stock dont une ligne a un lot et une quantité positive : réception d'achat, entrée de stock, etc.
   - Il compare la DLC du lot à la **date de comptabilisation** du document. Si la DLC est antérieure, le document est refusé (`BatchExpiredError`).
2. **La réception LOG est concernée.**
   - `receipt_ops.save_receipt_lines` crée une réception d'achat ERPNext, avec le lot sur la ligne (`use_serial_batch_fields`).
   - Vérification réelle, avec annulation complète :
     - lot périmé la veille : refusé dès l'enregistrement du brouillon. Message natif : « Row #1: The batch … has already expired. » ;
     - lot dont la DLC est le jour même : accepté (la DLC est incluse, comme dans le stock vendable).
3. **Conséquence.** Un lot périmé présent en stock est un lot qui s'est périmé **après** sa réception. Le stock vendable l'exclut, puis Analyses (« Lots périmés ») et Pilotage › Stock › Péremption le signalent.
4. **Limites du contrôle natif**, à connaître en recette :
   - La comparaison porte sur la date de comptabilisation. Une réception **antidatée** (LOG accepte une date passée, jamais future) à une date antérieure à la DLC est acceptée, même si le lot est périmé au jour de la saisie.
   - Une DLC courte mais non dépassée n'est jamais signalée à la réception.
   - Le message natif est en anglais.

## Ce qui n'est pas fait (hors périmètre, conformément à la décision)

Aucun des éléments suivants n'est implémenté :

- alerte à la réception ;
- durée minimale de commercialisation ;
- validation exceptionnelle ;
- quarantaine automatique ;
- journal d'exceptions ;
- retour fournisseur suggéré.

Les règles commerciales de réception ne sont pas modifiées.

## Pistes pour une décision ultérieure (non engagées)

Ces pistes sont consignées pour mémoire. Elles ne seront étudiées que sur demande explicite :

- **Avertissement sur DLC courte**, sans blocage, avec un seuil à définir. Le seuil « DLC proche » de `Parametres Livraison` sert à la préparation : il ne doit pas être réutilisé sans décision.
- **Réception en entrepôt de quarantaine.** Le mécanisme « Entrepôts non commercialisables » existe déjà dans `Parametres Livraison` : un lot reçu dans un tel entrepôt est tracé et valorisé, mais ni vendable ni réservable.
- **Traduction du message natif** de lot périmé.

## Décisions attendues, le cas échéant

- Faut-il traiter les réceptions antidatées (contrôle de la DLC au jour de la saisie) ?
- Souhaite-t-on un avertissement sur DLC courte, et avec quel seuil ?
