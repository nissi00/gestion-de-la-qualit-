# Registre qualité adaptable

Base de cette correction : **v0.2.38**, dont le déploiement a été confirmé sur Tech_11. Le mappage documentaire initial est rétabli, en complément des feuilles libres. Aucun changement des comptes, mots de passe, planning, rappels Outlook, diagrammes ou chemins des fichiers de travail.

## Utilisation

Dans un espace, ouvrir **Registre qualité**. La structure est propre à cet espace.

- La roue grise, juste avant **Importer le registre Excel**, ouvre **Réglages avancés**.
- **Existant** présente les feuilles et colonnes déjà présentes. **Nouveau** présente le même éditeur, initialement vide ; **+ Feuille** et **+ Colonne** permettent de construire une feuille.
- Les feuilles peuvent être renommées en double-cliquant leur onglet. Les colonnes se renomment en double-cliquant leur en-tête, ou dans les réglages avancés. Les identifiants restent stables : renommer ne retire aucune valeur.
- Une colonne libre accepte Texte, Nombre, Date, Oui/Non ou Liste de choix. Les options sont saisies une par ligne. Modifier explicitement ses options ou son type remplace son éventuelle liaison à une liste Excel.
- Le bouton **+** de la barre des sous-onglets permet aussi d’ajouter une feuille. Les deux petites flèches restent visibles ; elles sont désactivées avec huit feuilles ou moins. Au-delà, elles présentent les feuilles par groupes de huit. Les noms longs sont abrégés et restent lisibles en infobulle.
- Pour retirer une feuille ajoutée, faire un clic droit sur son onglet, choisir **Supprimer la feuille…**, puis confirmer. Les lignes et les colonnes sont supprimées. Si une liste déroulante utilise cette feuille, retirer d’abord le lien indiqué par Tech Process.
- Dans une feuille libre, **Nouvelle ligne** ouvre un formulaire construit à partir de ses colonnes. Double-cliquer une cellule permet ensuite sa modification. Entrée valide, Échap annule. Aucune commande de suppression de ligne n’est ajoutée.
- **Historique des cellules** présente les 500 dernières opérations, avec auteur, date, champ et anciennes/nouvelles valeurs. Le journal complet reste dans la base. Les opérations de structure et d’import sont également journalisées.

## Import Excel

1. Cliquer **Importer le registre Excel**, puis sélectionner un fichier `.xlsx` ou `.xlsm`.
2. Vérifier les feuilles, leurs colonnes et l’aperçu des 20 premières lignes. L’aperçu annonce la destination de chaque feuille, le nombre de rubriques reconnues, de nouvelles feuilles et de colonnes ajoutées. Le numéro de ligne d’en-tête peut être corrigé. **Sans en-têtes** crée des noms A, B, etc. Dans un tableau libre, les lignes précédant l’en-tête sont conservées ; dans une Liste Maître ou un historique reconnu, elles restent des titres/cartouches et ne deviennent pas des fiches.
3. Lire les avertissements, puis cliquer **Importer**. Fermer ou annuler l’aperçu n’écrit rien sur le serveur.
4. Si la structure correspond au modèle initial, les fiches alimentent **Liste Maître**, les révisions alimentent **Historique des révisions**, et les paramètres/cartouches alimentent leurs rubriques. Les calculs, formulaires et associations au planning restent utilisables. Il n’est pas créé de « Liste Maître (2) ». Quatre feuilles correspondant à quatre rubriques du modèle alimentent ces quatre rubriques ; les autres rubriques existantes restent présentes.
5. Les colonnes supplémentaires de Liste Maître et de l’historique sont ajoutées à leurs tableaux. Les valeurs sont rattachées à la fiche par référence ou à la ligne historique correspondante. Les colonnes libres de l’historique sont éditables, ses données documentaires restent en lecture seule. Les colonnes supplémentaires d’un cartouche, d’un tableau de bord, d’un mode d’emploi ou des catalogues sont conservées dans un tableau **« … — compléments »** lorsqu’elles sortent de la disposition initiale, sans transformer le formulaire métier en grille libre.
6. Les feuilles étrangères au modèle deviennent des tableaux libres. Une feuille libre de même nom est réutilisée et ses colonnes manquantes sont ajoutées. Les feuilles et colonnes absentes du fichier ne sont pas supprimées. Les structures personnalisées sont propres à chaque espace.

Les noms et colonnes sont comparés sans tenir compte de la casse, des accents et de la ponctuation ; des synonymes explicites du modèle sont reconnus, par exemple « Intitulé » / « Intitulé du document ». Deux sources ambiguës pour un même champ sont refusées. Une feuille appelée Liste Maître sans les éléments permettant d’identifier une fiche reste un tableau complémentaire, annoncé dans l’aperçu. Une référence complète peut fournir le type, processus et numéro si leurs colonnes sont absentes. Une référence incohérente ou un champ métier invalide produit une erreur, sans import partiel.

Les références déjà présentes **dans cet espace** sont conservées avec leurs valeurs actuelles et leurs liens aux tâches. De nouveaux documents sont ajoutés ; les champs libres manquants peuvent être complétés, sans remplacer une valeur déjà renseignée. Les révisions déjà importées sont reconnues ; les occurrences identiques présentes dans le fichier restent conservées en nombre. Les lignes libres entièrement identiques sont également reconnues au réimport. Une ligne libre modifiée dans Excel est ajoutée, car aucune clé métier arbitraire n’est inventée pour remplacer une ancienne ligne. Ce n’est pas une synchronisation bidirectionnelle avec Excel.

Les références documentaires restent uniques dans l’entreprise : une référence réservée dans un autre espace provoque le conflit déjà prévu par le modèle initial. Les réglages existants restent prioritaires ; les nouveaux codes, noms et options de catalogue sont ajoutés. Les colonnes techniques du modèle initial **Contrôle** et **Clé N° (auto)** restent exclues comme auparavant. Les feuilles importées en tableaux libres par la v0.2.38 ne sont ni supprimées ni converties rétroactivement : un nouvel import du fichier source applique ce nouveau mappage.

Le modèle reconnu utilise les champs documentaires connus ; les autres feuilles conservent leurs propres colonnes et valeurs sans interprétation métier. Les en-têtes vides ou dupliqués reçoivent des noms distincts. Les dates sont reconnues à partir des formats Excel compatibles ; nombres et booléens conservent leur type dans les colonnes homogènes. Les colonnes hétérogènes restent textuelles.

Les listes explicites de validation de données sont reprises : listes écrites directement, plages verticales simples dans le classeur, noms définis simples, formats OOXML standard et extensions Excel x14. Les choix d’une plage sont reliés aux lignes importées de cette plage : modifier une valeur source dans la feuille importée actualise les choix. Une validation propre à certaines cellules ne contraint pas les autres cellules existantes de la colonne. La première liste détectée sert de choix aux nouvelles lignes.

Une plage garde les lignes présentes lors de l’import ; ajouter une ligne hors de cette plage n’agrandit pas automatiquement la liste. Une valeur source précédemment utilisée peut rester dans une cellule existante ; elle n’est plus proposée pour une nouvelle saisie après son retrait de la liste. Les listes dynamiques basées sur INDIRECT/OFFSET, les références externes, certaines références structurées et les validations numériques/de dates complexes sont signalées et ne sont pas reproduites. Aucune destination externe n’est consultée.

## Coexistence avec les fiches documentaires

Les sept rubriques documentaires intégrées restent disponibles. Leurs titres et les colonnes de Liste Maître / Historique peuvent être renommés. Des colonnes libres peuvent être ajoutées à **Liste Maître** ; elles apparaissent aussi dans **Nouveau document** et **Modifier la fiche**, avec les mêmes libellés et types. La fiche et ces valeurs supplémentaires sont enregistrées dans la même transaction.

Les colonnes documentaires intégrées conservent leur type et leurs règles métier. Dans Liste Maître, intitulé, date d’effet, personnes, statut, classification, emplacement et champs libres sont éditables directement. Les références et numéros restent gérés par le serveur ; le type/processus se change par **Modifier la fiche**, et l’indice par **Nouvelle révision**. Les prochaines revues et alertes restent calculées. Chaque fiche peut toutefois utiliser une périodicité particulière ; à défaut, le réglage général s’applique. Les champs documentaires de l’historique sont en lecture seule, ses colonnes libres sont éditables.

Les feuilles reconnues alimentent les fiches et le tableau de bord du modèle. Une feuille libre ne crée pas automatiquement une fiche liée au planning, un circuit d’approbation ou un calcul de revue. Une colonne « Statut » isolée dans une feuille étrangère au modèle reste donc une colonne libre. Les associations document/tâche déjà présentes continuent à fonctionner.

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
5. Réactiver et démarrer **TechProcess-Serveur**. Vérifier `/health` avec l’autorité interne : version attendue, `ok: true`, `mail_mode: live`, `mail_provider: outlook`, fonctionnalités `register_structure` et `register_mapping`.
6. Réactiver et démarrer **TechProcess-Outlook** après le contrôle. Ouvrir le client par Toolhub / le lanceur de mise à jour, puis vérifier sa version.
7. Vérifier l’aperçu d’un classeur correspondant au modèle : destination Liste Maître, aucune feuille dupliquée. Tester une colonne supplémentaire et une feuille étrangère dans un espace autorisé. Contrôler un document déjà associé au planning et l’accès à un sous-processus depuis son parent.

Les tables sont ajoutées à la base existante sans conversion destructive des fiches. En cas d’échec, arrêter les programmes et remettre l’ancien dossier programme. Un ancien client ne voit pas les feuilles libres. Pour revenir à l’état complet d’avant installation, conserver/restaurer ensemble la sauvegarde de données et le programme correspondant, serveur arrêté ; les saisies effectuées après cette sauvegarde ne feront pas partie de cet état.

## Vérifications

Les tests automatisés couvrent les droits, les archives, les versions concurrentes, l’import atomique, les listes directes et x14, les plages et noms définis, l’absence de calcul des formules, le renommage, les champs supplémentaires et les parcours Qt sur service HTTP local. La construction Windows exécute les tests sur Windows et vérifie aussi l’import, l’édition, la relecture et la pagination dans l’exécutable client compilé, sur des données fictives temporaires. Les contrôles existants de démarrage, rappels, planning et draw.io restent actifs.

À vérifier sur vos postes : votre classeur complet avec sa présentation réelle et vos attentes de ligne d’en-tête, vos droits Windows sur le partage, la mise à jour du client via Toolhub et l’usage simultané sur deux postes de l’entreprise. Aucun test automatisé sur vos données en production ni envoi de rappel réel n’est réalisé par ces contrôles.
