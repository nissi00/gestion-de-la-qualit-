# Registre documentaire qualité

Ouvrir un espace protégé, puis l'onglet **Registre qualité**. Les tableaux sont propres à cet espace ; les utilisateurs extérieurs à l'espace ne peuvent pas consulter son registre. Les références et numéros déjà utilisés restent réservés à l'échelle de l'entreprise.

Ce registre reprend le fonctionnement de la Liste Maître Excel : les documents restent modifiés dans Word, puis la personne concernée déclare les informations de la fiche ou sa nouvelle révision dans Tech Process. Aucun fichier Word/PDF n'est déposé, ouvert ou copié par ce module. Les emplacements GED sont des informations textuelles.

## Écrans

- **Liste Maître** : tableau des références, intitulés, types, processus, numéros, indices, dates d'effet, rédacteurs, approbateurs, statuts, classifications, prochaines revues, alertes et emplacements GED. Recherche et filtres par processus/statut. Double-cliquer une fiche ou utiliser les boutons pour la modifier et enregistrer une révision.
- **Fiche de révision** : choisir une fiche existante, puis renseigner l'indice, la date d'effet, le statut, la nature et le motif de modification, le rédacteur et l'approbateur. Le serveur met à jour la fiche et ajoute la révision à l'historique en une seule opération.
- **Historique des révisions** : consultation des révisions enregistrées et des changements de référence, avec l'acteur et la date de saisie. La date d'effet du document reste distincte de cette date de saisie. Les anciennes entrées importées sont identifiées comme imports Excel.
- **Tableau de bord** : nombre de fiches, documents en vigueur, part en vigueur, documents en cours, à réviser, revues en retard ; répartitions par processus/statut et par type/processus, prochaines références disponibles.
- **Données d'entrée** : catalogues des processus, types, statuts, classifications, motifs et noms, périodicité des revues. Les modifications des paramètres sont réservées au coordinateur et à l'administration ; un code utilisé ne peut pas être supprimé.
- **Page de garde** : titre, référence et indice du registre, classification, participants et date d'effet, modifiables dans les réglages.
- **Mode d'emploi** : rappel des règles de saisie.

La colonne **Contrôle** et son indicateur ne sont pas repris. Les champs de formulaire sont validés à l'enregistrement. La clé technique de numérotation du classeur n'est pas affichée ; sa fonction est assurée par le service central.

## Règles du classeur

Une création reçoit une référence **Type–Processus–N°**, avec au moins trois chiffres. Le numéro est attribué à l'enregistrement et ne se modifie pas manuellement. Il reste réservé après mise en obsolescence ou changement de référence. Une nouvelle révision conserve la même référence ; un changement de type/processus exige une confirmation et attribue une nouvelle référence, en conservant la précédente dans l'historique.

Les cinq statuts sont **En rédaction**, **En approbation**, **En vigueur**, **A réviser** et **Obsolète**. Ils sont déclaratifs : renseigner le nom de l'approbateur ou le statut En vigueur ne remplace pas son approbation réelle. Cette version n'ajoute pas de circuit de vérification/approbation par comptes ni de signature électronique.

Les propositions d'indice suivent le VBA du modèle : A à Z, puis AA ; les indices numériques sont incrémentés. Les autres indices sont saisis manuellement. La révision exige un indice différent de l'actuel, une date valide, un statut, une nature, un motif, un rédacteur et un approbateur. Un conflit d'édition oblige à recharger la fiche pour préserver la modification de l'autre personne.

Les revues ne concernent que les fiches **En vigueur** ou **A réviser** avec date d'effet renseignée. La prochaine revue est cette date plus la périodicité, **36 mois** par défaut. L'alerte devient **< 3 mois** lorsqu'il reste au plus **90 jours**, puis **En retard** après l'échéance. Il s'agit des alertes visuelles du classeur : aucun nouvel envoi de mail documentaire n'est déclenché. Les rappels existants des tâches continuent à fonctionner séparément.

Le retrait d'un document se fait par le statut **Obsolète**, sans effacer sa fiche ni réutiliser son numéro. Un espace archivé conserve son registre consultable, en lecture seule.

## Reprendre le classeur existant

Le coordinateur ou l'administrateur peut utiliser **Importer Excel** dans un registre vide. Choisir le classeur `.xlsm` ou `.xlsx`, vérifier le nombre de fiches et de révisions annoncé, puis confirmer. L'import conserve les références, numéros, indices, dates d'effet, noms, statuts, classifications, emplacements, paramètres et lignes historiques.

Le classeur est lu localement ; seuls les champs du registre sont envoyés au service. Aucune macro n'est exécutée et le fichier Excel n'est pas conservé. Les formules de référence et de revue ne sont pas copiées : leurs règles sont appliquées par le service. Les changements Word/PDF et leurs versions de contenu restent gérés en dehors de Tech Process.

L'import est limité à 8 Mo compressés, 24 Mo décompressés et 5 000 fiches ou entrées historiques. Il ne remplace pas un registre déjà utilisé. Une référence déjà utilisée dans un autre espace annule l'import complet ; aucune reprise partielle n'est enregistrée.

## Déploiement

Ce lot nécessite une mise à jour du **serveur complet**, avec sa sauvegarde habituelle, puis la mise à jour des clients via le lanceur. La migration SQLite ajoute des tables sans effacer les données existantes ; le format de mise à jour reste compatible. Le client affiche une indication si le serveur ne propose pas encore le registre. Le service publie alors la capacité `quality_registry` dans `/health`.

Le registre est compris dans la sauvegarde SQLite existante. Ses données ne sont ni dans GitHub ni dans le paquet des exécutables.
