# Registre documentaire qualité

La Liste Maître affiche désormais **Nom**, composé automatiquement de la référence, du nom simple et de l'indice. Le formulaire documentaire présente **Nom** et exige ses champs de métadonnées. Les fichiers partagés ne sont pas renommés et les anciens imports restent compatibles. Voir [Noms, sous-espaces et PDF client](LOT_DOCUMENTS_PDF.md).

Le registre comprend des feuilles libres configurables, en complément du modèle documentaire décrit ici. L’import compare le classeur au modèle, alimente les rubriques reconnues et ajoute les compléments. Voir [Registre adaptable](REGISTRE_ADAPTABLE.md) pour ce fonctionnement et ses limites. Les fiches documentaires existantes, leurs références et les associations au planning sont conservées.

Ouvrir un espace protégé, puis l'onglet **Registre qualité**. Les tableaux sont propres à cet espace ; les utilisateurs extérieurs à l'espace ne peuvent pas consulter son registre. Les références et numéros déjà utilisés restent réservés à l'échelle de l'entreprise.

Ce registre reprend le fonctionnement de la Liste Maître Excel : les documents restent modifiés dans Word, puis la personne concernée déclare les informations de la fiche ou sa nouvelle révision dans Tech Process. Les fichiers restent sur le serveur commun. La fiche contient leur chemin réseau ; le bouton **Ouvrir** du planning ouvre l’original sur le poste du collaborateur, sans le copier dans Tech Process. Enregistrer dans Word modifie cet original, mais ne change pas automatiquement l’indice, le statut ou la date de la fiche.

## Écrans

- **Liste Maître** : tableau des références, intitulés, types, processus, indices, dates d'effet, rédacteurs, vérificateurs, approbateurs, statuts, classifications, prochaines revues, alertes et emplacements GED. La colonne N° est masquée ; le numéro reste conservé dans la référence et les données de la fiche. Recherche et filtres par processus/statut. Double-cliquer une cellule éditable pour la modifier ; utiliser les boutons pour la fiche complète ou une nouvelle révision. Les références, numéros, indices et valeurs calculées conservent leurs commandes dédiées.
- **Nouvelle révision** : depuis la Liste Maître, sélectionner une fiche puis choisir l'action de révision. L'onglet séparé « Fiche de révision » est masqué. Le formulaire permet de renseigner l'indice, la date d'effet, le statut, la nature et le motif de modification, le rédacteur et l'approbateur. Le champ **Vérificateur**, facultatif, est un nom déclaré comme le rédacteur et l’approbateur. Il est conservé dans l’historique, sans circuit de validation automatique. Le serveur met à jour la fiche et ajoute la révision à l'historique en une seule opération.
- **Historique des révisions** : consultation des révisions enregistrées et des changements de référence, avec l'acteur et la date de saisie. La date d'effet du document reste distincte de cette date de saisie. Les anciennes entrées importées sont identifiées comme imports Excel.
- **Tableau de bord** : nombre de fiches, documents en vigueur, part en vigueur, documents en cours, à réviser, revues en retard ; répartitions par processus/statut et par type/processus, prochaines références disponibles.
- **Données d'entrée** : catalogues des processus, types, statuts, classifications, motifs et noms, périodicité des revues. Les modifications des paramètres sont réservées au coordinateur et à l'administration ; un code utilisé ne peut pas être supprimé.
- **Page de garde** : titre, référence et indice du registre, classification, participants et date d'effet, modifiables dans les réglages.
- **Mode d'emploi** : rappel des règles de saisie.

La colonne **Contrôle** et son indicateur ne sont pas repris. Les champs de formulaire sont validés à l'enregistrement. La clé technique de numérotation du classeur n'est pas affichée ; sa fonction est assurée par le service central.

## Règles du classeur

Une création reçoit une référence **Type–Processus–N°**, avec au moins trois chiffres. Le numéro est attribué à l'enregistrement et ne se modifie pas manuellement. Il reste réservé après mise en obsolescence ou changement de référence. Une nouvelle révision conserve la même référence ; un changement de type/processus exige une confirmation et attribue une nouvelle référence, en conservant la précédente dans l'historique.

Les cinq statuts sont **En vigueur**, **En rédaction**, **En approbation**, **En vérification** et **Obsolète**. Ils sont déclaratifs : renseigner le nom de l'approbateur ou le statut En vigueur ne remplace pas son approbation réelle. Cette version n'ajoute pas de circuit de vérification/approbation par comptes ni de signature électronique.

Les propositions d'indice suivent le VBA du modèle : A à Z, puis AA ; les indices numériques sont incrémentés. Les autres indices sont saisis manuellement. La révision exige un indice différent de l'actuel, une date valide, un statut, une nature, un motif, un rédacteur et un approbateur. Un conflit d'édition oblige à recharger la fiche pour préserver la modification de l'autre personne.

Les revues concernent les fiches **En vigueur** ou **En vérification** dont la date d'effet est renseignée. La prochaine revue est calculée depuis cette date, avec la périodicité générale (**36 mois** par défaut) ou la périodicité propre à la fiche. L'alerte devient **< 3 mois** lorsqu'il reste au plus **90 jours**, puis **En retard** après l'échéance. Il s'agit des alertes visuelles du classeur : aucun nouvel envoi de mail documentaire n'est déclenché. Les rappels existants des tâches continuent à fonctionner séparément.

Le retrait d'un document se fait par le statut **Obsolète**, sans effacer sa fiche ni réutiliser son numéro. Un espace archivé conserve son registre consultable, en lecture seule.

## Reprendre le classeur existant

Le coordinateur ou l’administrateur peut utiliser **Importer le registre Excel**, vérifier les destinations proposées et la ligne d’en-tête dans l’aperçu, puis confirmer. Les feuilles correspondant au modèle alimentent leurs rubriques ; les colonnes et feuilles supplémentaires sont conservées. Les fiches existantes ne sont pas écrasées et les références déjà présentes dans cet espace sont reconnues.

Le classeur est lu localement ; seules sa structure et ses valeurs sont envoyées au service. Aucune macro n’est exécutée et le fichier Excel n’est pas conservé. Dans les feuilles libres, les formules deviennent leurs valeurs en cache et ne sont pas recalculées. L’import comparatif réutilise les règles métier des fiches reconnues ; l’ancien point d’entrée spécialisé reste disponible pour les anciens clients.

L'import est limité à 8 Mo compressés, 24 Mo décompressés et 5 000 fiches ou entrées historiques. Il ne remplace pas un registre déjà utilisé. Une référence déjà utilisée dans un autre espace annule l'import complet ; aucune reprise partielle n'est enregistrée.

## Déploiement

Ce lot nécessite une mise à jour du **serveur complet**, avec sa sauvegarde habituelle, puis la mise à jour des clients via le lanceur. La migration SQLite ajoute des tables sans effacer les données existantes ; le format de mise à jour reste compatible. Le client affiche une indication si le serveur ne propose pas encore le registre. Le service publie alors la capacité `quality_registry` dans `/health`.

Le registre est compris dans la sauvegarde SQLite existante. Ses données ne sont ni dans GitHub ni dans le paquet des exécutables.

## Lier le registre au planning

1. Créer ou modifier une fiche du registre. Renseigner **Emplacement GED / lien**, éventuellement avec **Choisir le fichier partagé…**. Le client convertit un lecteur réseau Windows (par exemple `M:`) en chemin UNC, comme `\\SERVEUR-PC\Nouveau commun\Qualite\procedure.docx`. Un fichier local doit d’abord être placé sur le partage par son propriétaire. Laisser le chemin vide est possible. Les anciens emplacements importés restent conservés ; corriger les chemins locaux ou textuels pour pouvoir ouvrir leur fichier depuis le planning.
2. Sélectionner une tâche du Gantt, puis **Associer un document** et cocher des fiches de cet espace. Décocher retire seulement l’association. Le bouton **Retirer le lien** retire la fiche sélectionnée de la tâche affichée.
3. Autre entrée : **Registre qualité → Modifier la fiche → Tâches associées**. Les deux écrans manipulent les mêmes liens. Une tâche peut avoir plusieurs documents ; un document peut servir à plusieurs tâches ; aucune association n’est obligatoire.
4. **Ouvrir** lance le fichier original avec le logiciel du poste. Chaque utilisateur doit avoir les droits Windows sur le partage. Le serveur ne vérifie pas le contenu ni l’existence du fichier. En cas de déplacement, corriger le chemin dans la fiche.

Les associations se limitent au même espace. Le responsable de la tâche, son coordinateur et l’administrateur peuvent les modifier ; les autres tâches sont grisées. Les tâches archivées conservent leurs liens en lecture seule. Une modification concurrente impose une actualisation. Une pièce obligatoire exige au moins un document associé avec un chemin partagé utilisable déclaré (ou une ancienne pièce déposée avant nettoyage). Cela ne vérifie ni la qualité du contenu, ni l’approbation, ni l’accessibilité du partage depuis tous les postes.

La case **Tous les documents de cet espace** montre les fiches de tout le registre, y compris celles sans tâche. Les icônes du Gantt comptent les fiches associées ; une pièce requise sans chemin exploitable reste signalée. Le bouton **Enregistrer une copie** est retiré. Aucun changement Word n’est détecté automatiquement ; les informations du registre, l’avancement et le statut des tâches restent déclarés manuellement.

L’import Excel reconnaît aussi la colonne facultative **Vérificateur** dans la Liste Maître et l’Historique. Son absence dans les anciens classeurs est acceptée.

## Nettoyer les anciens fichiers déposés sur Tech_11

Le passage aux liens ne tente pas de retrouver chaque original. Les anciennes pièces jointes déposées sont retirées de l’application et leurs copies locales sont supprimées. Les fiches du registre, leurs révisions, les tâches et les fichiers du serveur commun sont conservés. Le nettoyage n’est jamais lancé par la simple ouverture de l’application.

Après la sauvegarde et le remplacement du dossier programme complet, **avant de redémarrer les tâches serveur et Outlook**, exécuter sur Tech_11 :

```powershell
& "C:\Users\User\TechProcessServeur\TechProcessServeur.exe" --cleanup-legacy-documents --data-dir "C:\Users\User\AppData\Local\TechProcess\serveur"
if ($LASTEXITCODE -ne 0) { throw "Nettoyage incomplet : lire le resultat avant de redemarrer." }
```

La commande crée d’abord un ZIP `avant-liens-documents-...zip` dans le dossier `sauvegardes` voisin du dossier serveur. Ce ZIP contient une sauvegarde SQLite cohérente et les anciennes copies référencées. Il est conservé pour le retour arrière et occupe encore de l’espace de sauvegarde. Si la sauvegarde échoue, aucune ancienne pièce n’est supprimée. Les fichiers non référencés du dossier documents ne sont pas effacés. La commande refuse les liens symboliques et les chemins sortant du dossier de stockage.

Le résultat doit indiquer `"ok": true` et `"pending_files": 0`. Un fichier verrouillé reste en attente ; fermer ce qui le bloque puis relancer exactement la commande reprend la suppression, sans nouvelle sauvegarde. Après nettoyage, les dépôts par les anciens clients sont refusés : utiliser le lanceur à jour. Les anciens clients peuvent encore consulter les projets, mais ne savent pas afficher les associations au registre.

Le nouveau serveur annonce `registry_task_links` et `document_verifier`. Avec un ancien serveur, les nouveaux champs sont masqués et le bouton d’association reste désactivé. Pour revenir à l’ancien fonctionnement après nettoyage, arrêter les services puis restaurer **ensemble** les anciens binaires et la sauvegarde base/documents dans un dossier vide. Ne pas restaurer uniquement les exécutables : les anciennes copies ont été retirées de la base active. Les nouvelles saisies postérieures à la sauvegarde seraient perdues par une restauration complète et doivent être traitées avant de la lancer.
