# Registre qualité adaptable

Base : **v0.2.35**, dernière version dont le déploiement a été confirmé. Aucun changement des comptes, des mots de passe, du planning, des rappels Outlook, des diagrammes ou des chemins des fichiers de travail.

## Utilisation

Dans un espace, ouvrir **Registre qualité**. La structure est propre à cet espace.

- La roue grise, juste avant **Importer le registre Excel**, ouvre **Réglages avancés**.
- **Existant** présente les feuilles et colonnes déjà présentes. **Nouveau** présente le même éditeur, initialement vide ; **+ Feuille** et **+ Colonne** permettent de construire une feuille.
- Les feuilles peuvent être renommées en double-cliquant leur onglet. Les colonnes se renomment en double-cliquant leur en-tête, ou dans les réglages avancés. Les identifiants restent stables : renommer ne retire aucune valeur.
- Une colonne libre accepte Texte, Nombre, Date, Oui/Non ou Liste de choix. Les options sont saisies une par ligne. Modifier explicitement ses options ou son type remplace son éventuelle liaison à une liste Excel.
- Le bouton **+** de la barre des sous-onglets permet aussi d’ajouter une feuille. Les deux petites flèches restent visibles ; elles sont désactivées avec huit feuilles ou moins. Au-delà, elles présentent les feuilles par groupes de huit. Les noms longs sont abrégés et restent lisibles en infobulle.
- Dans une feuille libre, **Nouvelle ligne** ouvre un formulaire construit à partir de ses colonnes. Double-cliquer une cellule permet ensuite sa modification. Entrée valide, Échap annule. Aucune commande de suppression de ligne n’est ajoutée.
- **Historique des cellules** présente les 500 dernières opérations, avec auteur, date, champ et anciennes/nouvelles valeurs. Le journal complet reste dans la base. Les opérations de structure et d’import sont également journalisées.

## Import Excel

1. Cliquer **Importer le registre Excel**, puis sélectionner un fichier `.xlsx` ou `.xlsm`.
2. Vérifier les feuilles, leurs colonnes et l’aperçu des 20 premières lignes. Le numéro de la ligne d’en-tête est détecté par une règle structurelle ; il peut être corrigé. **Sans en-têtes** conserve toutes les lignes et crée des noms de colonnes A, B, etc. Les lignes précédant un en-tête sont également conservées, comme lignes de données.
3. Lire les avertissements, puis cliquer **Importer**. Fermer ou annuler l’aperçu n’écrit rien sur le serveur.
4. Les feuilles importées sont ajoutées. Les feuilles existantes et leurs données ne sont pas écrasées : un nom déjà utilisé reçoit « (2) », puis « (3) », etc. Réimporter le même fichier ajoute donc une nouvelle série de feuilles ; ce n’est pas une synchronisation avec Excel.

Le lecteur ne cherche ni « Référence », ni « Statut », ni un nom de feuille particulier. Chaque feuille de calcul devient un tableau avec ses propres noms de colonnes et valeurs. Les en-têtes vides ou dupliqués reçoivent des noms distincts. Les dates sont reconnues à partir des formats Excel compatibles ; les nombres et booléens sont conservés avec leur type lorsque la colonne est homogène. Les colonnes hétérogènes restent textuelles.

Les listes explicites de validation de données sont reprises : listes écrites directement, plages verticales simples dans le classeur, noms définis simples, formats OOXML standard et extensions Excel x14. Les choix d’une plage sont reliés aux lignes importées de cette plage : modifier une valeur source dans la feuille importée actualise les choix. Une validation propre à certaines cellules ne contraint pas les autres cellules existantes de la colonne. La première liste détectée sert de choix aux nouvelles lignes.

Une plage garde les lignes présentes lors de l’import ; ajouter une ligne hors de cette plage n’agrandit pas automatiquement la liste. Une valeur source précédemment utilisée peut rester dans une cellule existante ; elle n’est plus proposée pour une nouvelle saisie après son retrait de la liste. Les listes dynamiques basées sur INDIRECT/OFFSET, les références externes, certaines références structurées et les validations numériques/de dates complexes sont signalées et ne sont pas reproduites. Aucune destination externe n’est consultée.

## Coexistence avec les fiches documentaires

Les sept rubriques documentaires intégrées restent disponibles. Leurs titres et les colonnes de Liste Maître / Historique peuvent être renommés. Des colonnes libres peuvent être ajoutées à **Liste Maître** ; elles apparaissent aussi dans **Nouveau document** et **Modifier la fiche**, avec les mêmes libellés et types. La fiche et ces valeurs supplémentaires sont enregistrées dans la même transaction.

Les colonnes documentaires intégrées conservent leur type et leurs règles métier. Dans Liste Maître, intitulé, date d’effet, personnes, statut, classification, emplacement et champs libres sont éditables directement. Les références et numéros restent attribués par le serveur ; le type/processus se change par **Modifier la fiche**, et l’indice par **Nouvelle révision**. Les prochaines revues et alertes restent calculées. L’historique des révisions est en lecture seule.

Les feuilles importées sont libres : elles ne créent pas automatiquement une fiche liée au planning, un circuit d’approbation, une référence ou un calcul de revue. Ainsi, importer une colonne nommée « Statut » ne lui donne pas de sens métier. Le tableau de bord intégré continue de compter uniquement les fiches documentaires intégrées. Les associations document/tâche déjà présentes continuent à fonctionner.

## Données, droits et limites

- Métadonnées, cellules et structure sont enregistrées dans `C:\Users\User\AppData\Local\TechProcess\serveur\tech_process.sqlite3`, dans le dossier de données existant. Aucun fichier Excel ou document Word/PDF supplémentaire n’est déposé.
- Membres : lecture et édition des cellules selon l’accès à l’espace. Coordinateur et administrateur : modification de structure et import. Un espace archivé est en lecture seule. Les contrôles sont effectués sur le serveur, y compris pour une requête directe.
- Les lignes et la structure possèdent des versions. Une écriture périmée est refusée : actualiser avant de recommencer. Un import ou changement de type invalide n’est pas partiellement enregistré.
- Aucun retrait de feuille ou de colonne existante n’est proposé dans ce lot, pour préserver les données.
- Classeur de 8 Mo maximum, contenu décompressé de 24 Mo maximum ; 64 feuilles au total, dont les sept rubriques intégrées ; 100 colonnes par feuille ; 5000 lignes libres et 150000 cellules libres par espace ; 16000 caractères par cellule. Les validations très volumineuses peuvent être refusées avant import.
- Excel `.xls`, fichiers chiffrés, macros, formules exécutables, mise en forme, objets, graphiques et cellules fusionnées ne sont pas reproduits. Seules les valeurs en cache des formules sont reprises ; un cache absent donne une valeur vide. Les feuilles masquées sont aussi proposées, puisqu’elles peuvent fournir les listes de choix : vérifier l’aperçu avant import.
- Les fichiers du serveur commun et les modifications Word continuent à être gérés comme auparavant. Ce lot n’ajoute ni détection automatique des changements Word, ni tableau de bord commercial.

## Mise à jour sur Tech_11

Les clients continuent à recevoir la version publiée par le lanceur habituel. Le serveur doit être remplacé séparément, comme lors des mises à jour précédentes :

1. Télécharger et extraire entièrement le paquet **TechProcess-Serveur** de cette version. Vérifier sa version avec `TechProcessServeur.exe --version` avant d’arrêter le service.
2. Sur Tech_11, ouvrir PowerShell **en administrateur**. Désactiver et arrêter les tâches **TechProcess-Outlook** puis **TechProcess-Serveur**. Vérifier l’arrêt de leurs processus avant toute copie de la base.
3. Sauvegarder tout le dossier de données `C:\Users\User\AppData\Local\TechProcess\serveur` dans le dossier de sauvegardes habituel. Conserver également l’ancien dossier programme.
4. Copier tout le nouveau dossier programme à côté de l’ancien, vérifier sa version, puis remplacer atomiquement le dossier `C:\Users\User\TechProcessServeur`. Ne pas remplacer le dossier de données, les certificats, la configuration mail ou les tâches planifiées.
5. Réactiver et démarrer **TechProcess-Serveur**. Vérifier `/health` avec l’autorité interne : version attendue, `ok: true`, `mail_mode: live`, `mail_provider: outlook`, fonctionnalité `register_structure`.
6. Réactiver et démarrer **TechProcess-Outlook** après le contrôle. Ouvrir le client par Toolhub / le lanceur de mise à jour, puis vérifier sa version.
7. Sur un espace de test, créer une feuille libre, modifier une cellule, actualiser et vérifier la relecture. Contrôler un document déjà associé au planning et l’accès à un sous-processus depuis son parent.

Les tables sont ajoutées à la base existante sans conversion destructive des fiches. En cas d’échec, arrêter les programmes et remettre l’ancien dossier programme. Un ancien client ne voit pas les feuilles libres. Pour revenir à l’état complet d’avant installation, conserver/restaurer ensemble la sauvegarde de données et le programme correspondant, serveur arrêté ; les saisies effectuées après cette sauvegarde ne feront pas partie de cet état.

## Vérifications

Les tests automatisés couvrent les droits, les archives, les versions concurrentes, l’import atomique, les listes directes et x14, les plages et noms définis, l’absence de calcul des formules, le renommage, les champs supplémentaires et les parcours Qt sur service HTTP local. La construction Windows exécute les tests sur Windows et vérifie aussi l’import, l’édition, la relecture et la pagination dans l’exécutable client compilé, sur des données fictives temporaires. Les contrôles existants de démarrage, rappels, planning et draw.io restent actifs.

À vérifier sur vos postes : votre classeur complet avec sa présentation réelle et vos attentes de ligne d’en-tête, vos droits Windows sur le partage, la mise à jour du client via Toolhub et l’usage simultané sur deux postes de l’entreprise. Aucun test automatisé sur vos données en production ni envoi de rappel réel n’est réalisé par ces contrôles.
