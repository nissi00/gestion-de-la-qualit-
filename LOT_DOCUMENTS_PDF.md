# Noms documentaires, équipe, sous-espaces et planning client

## Complément après la version 0.2.42 : création et copie

Tout utilisateur connecté, actif et ayant remplacé son mot de passe provisoire peut créer un espace autonome depuis **Créer un espace**. Il en devient automatiquement coordinateur et peut ensuite définir ses collaborateurs. L'administration conserve ses droits globaux et peut toujours attribuer un autre coordinateur lors d'une création.

Depuis **Sous-espaces**, le coordinateur du parent actif ou l'administrateur dispose de **Créer un sous-espace**. Le formulaire propose le parent et le type Sous-processus ; le créateur non administrateur est coordinateur de la nouvelle création. Le rattachement reste contrôlé par le serveur. Aucun membre du parent n'est automatiquement ajouté à l'enfant et aucun accès n'est donné aux autres espaces ni à l'administration des comptes.

Le formulaire d'un premier espace ne demande pas l'accès à l'annuaire réservé aux coordinateurs : il utilise le compte connecté. Après création, la gestion des collaborateurs conserve ses droits actuels. Si le serveur n'annonce pas `space_creation`, un nouveau client conserve la création administrative antérieure et attend la mise à jour du serveur pour l'ouvrir aux autres utilisateurs.

Dans **Registre qualité → Liste Maître**, un clic droit sur une fiche propose **Copier le nom complet**. Le presse-papiers reçoit toute la valeur construite, même si la colonne est étroite. Cette action fonctionne également en consultation et dans un espace archivé. Elle n'enregistre aucune modification de fiche. Le double-clic reste l'éditeur du nom simple. La connexion par mot de passe est conservée.

Les fonctions ci-dessous décrivent le lot livré en 0.2.42 et restent disponibles.

Base de ce lot : version 0.2.40 installée sur Tech_11. Les références restent uniques dans l'entreprise. Les droits propres aux espaces, leurs rattachements, l'archivage et les associations documentaires au planning conservent leurs règles.

## Registre qualité → Liste Maître

Le formulaire **Nouveau document / Modifier la fiche** présente **Nom** à la place d'Intitulé. Saisir uniquement le nom simple, par exemple `loi de france`. La colonne **Nom** affiche `REG-STR-001_loi_de_france_A` : référence, nom avec espaces remplacés par des tirets bas, puis indice. La présentation est recalculée à chaque lecture, donc après une modification du nom, de la référence ou une nouvelle révision.

Le nom simple reste conservé dans la fiche et réapparaît dans le formulaire ou l'éditeur de cellule. Le fichier Word/PDF et son emplacement ne sont jamais renommés. L'import Excel reste compatible avec **Intitulé**, **Intitulé du document**, **Nom** et **Nom du document**. Les données et historiques existants ne sont pas réécrits. Une ancienne fiche sans indice reste consultable ; pour lui attribuer un indice, utiliser **Nouvelle révision**.

Les champs du formulaire documentaire sont obligatoires : type, processus, nom, indice initial, date d'effet, rédacteur, vérificateur, approbateur, statut, classification et emplacement GED/lien. Les colonnes libres ajoutées à ce formulaire doivent également être renseignées. Une fiche ancienne incomplète demande ces informations avant l'enregistrement du formulaire. L'association à des tâches reste une action distincte et facultative ; une fiche peut être créée avant son utilisation dans le planning.

Les anciennes valeurs déjà importées restent consultables et les anciens clients conservent leur contrat API. Les prochaines saisies du nouveau formulaire sont contrôlées également par le serveur via la fonctionnalité `document_names`.

## Équipe et Sous-espaces

L'ancien onglet commun est séparé en **Équipe**, pour les membres et leur gestion, et **Sous-espaces**, pour la navigation. Ce dernier affiche les enfants directs sous forme de cartes reprenant l'accueil : type, titre, famille le cas échéant, coordinateur et bouton Ouvrir.

La grille est adaptative uniquement dans cet onglet : cinq colonnes au maximum, moins lorsque la largeur disponible l'exige. Les cartes supplémentaires passent à la ligne et un défilement vertical permet de toutes les atteindre. Les titres longs restent accessibles en infobulle. Un enfant conserve le bouton **Ouvrir l'espace parent**. Les petits-enfants sont accessibles après ouverture de leur parent.

## Export du planning PDF client

**Exporter en PDF** utilise la nature du projet renseignée dans l’espace. Pour un projet client, le document A4 paysage présente une vue par semaines ISO, regroupées par mois, sur la période réellement appliquée au planning. Toutes les lignes concernées sont exportées, avec répétition des en-têtes si plusieurs pages sont nécessaires.

Un dialogue propre à l'export permet de renseigner une date de livraison et des périodes de vacances, facultatives. Choisir un début et une fin dans les calendriers, puis cliquer sur **Ajouter une période**. La liste peut rester vide ou contenir plusieurs périodes. Une période sélectionnée peut être retirée. Ces repères restent uniquement des paramètres d'export : ils ne déplacent aucune tâche et ne modifient aucun rappel. Ils sont retenus pendant la session pour l'espace concerné, puis oubliés à la déconnexion ou à la fermeture.

Le rendu reprend le modèle transmis : opérations déjà réalisées en vert, opérations en cours en jaune, opérations à venir en bleu, vacances hachurées et semaine de livraison en rouge. La partie réalisée d'une tâche en cours peut être représentée en vert. Un repère concerne toute la semaine contenant la date ou la période. Les noms des mois et les années, la légende, le logo configuré dans l'administration et la date d'édition accompagnent le tableau. Sans logo configuré, le nom Tech Systèmes est affiché.

Les noms des responsables, les commentaires, les nombres de documents, les pourcentages, les flèches de dépendance et les alertes internes ne figurent pas dans ce document. Les tâches archivées et annulées sont exclues du PDF client, tout en restant conservées dans l'application. Le titre du projet, les noms des tâches et le numéro d'affaire éventuel restent visibles et doivent être adaptés au destinataire.

Les champs de tâche **Équipements concernés**, **Acteurs** et **Repère du planning** complètent le PDF client. Le rédacteur, l’indice et la remarque se renseignent à l’export. Le coordinateur peut figer les dates de référence des tâches déjà planifiées dans **Figer le planning initial**. Le PDF montre cette référence à côté des dates courantes, lorsque la référence existe.

## Mise à jour et vérifications

Mettre à jour le dossier programme complet du serveur, après arrêt des tâches Outlook/Serveur et sauvegarde du dossier de données, puis relancer le client via Toolhub ou le lanceur habituel. Conserver le dossier de données, les certificats, les comptes et les paramètres Outlook. Aucun nettoyage des espaces de test n'est inclus dans ce lot.

Vérifications : créer une fiche complète, modifier son nom, déclarer une révision et contrôler le nom calculé ; ouvrir plusieurs sous-espaces puis revenir au parent, redimensionner la fenêtre ; exporter un planning client avec vacances/livraison et contrôler le PDF. Les tests automatiques et le contrôle des exécutables s'effectuent exclusivement sur des données fictives temporaires et en mode mail simulation.
