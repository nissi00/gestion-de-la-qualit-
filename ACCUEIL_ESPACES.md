# Accueil des espaces : projets, processus et archives

L’accueil en quatre colonnes a été livré en v0.2.35. Le lot suivant, basé sur cette version déployée, masque désormais les sous-processus sur l’accueil et ajoute le [registre adaptable](REGISTRE_ADAPTABLE.md). Les améliorations de reconnexion restent hors périmètre.

## Présentation de l'accueil

- Deux sections : **Projets** et **Processus**.
- Quatre cartes par ligne dans chaque section, quel que soit le nombre de cartes. Des lignes s'ajoutent et la page défile verticalement. Une dernière ligne incomplète conserve les quatre emplacements.
- Les sous-processus sont masqués sur l’accueil, sans être archivés ou supprimés. Ils restent accessibles depuis l'onglet **Sous-espaces** de leur parent, séparé de **Équipe**, et dans l’administration. Les enfants directs y sont présentés en cartes adaptatives, cinq maximum par ligne. Les compteurs de l’accueil comptent les projets et processus affichables, sans leurs sous-processus.
- Les cartes affichent le type, le titre, la famille pour les processus, le coordinateur et le bouton d'ouverture. Le titre complet et la description publique sont accessibles en infobulle. Les titres longs sont présentés sur deux lignes avec points de suspension.
- Le libellé affiché **Processus qualité** devient **Processus**, y compris dans les formulaires et l'administration. Les trois types Projet, Processus et Sous-processus restent disponibles. Les anciennes valeurs techniques stockées restent inchangées, ce qui préserve les données et la compatibilité des anciens clients.

## Recherche et filtres

La recherche porte toujours sur le nom, le coordinateur et la description publique.

Le filtre **Type d'espace** propose Tous les types, Projet et Processus. Les sous-processus restent masqués avec tous les filtres. Le filtre **Famille de processus** propose Toutes les familles, Management, Réalisation et Support.

Choisir une famille bascule le type sur Processus. Choisir Projet désactive et remet à zéro la famille. Choisir Tous les types remet aussi la famille à zéro pour réafficher les deux catégories. Les filtres et la position de défilement sont conservés lors d'un retour depuis un espace.

Une famille non renseignée n'est pas déduite de celle du parent. Ces espaces restent visibles dans Toutes les familles. Pour renseigner une famille, modifier la fiche de l'espace avec les droits existants.

## Archives et droits

L'accueil affiche les espaces actifs ; il ne contient plus la case Inclure les archives. L'administrateur retrouve les espaces dans **Administration → Espaces**, avec le filtre **Actifs / Archivés / Tous**. Le choix du filtre est conservé lors du retour depuis un espace.

Double-cliquer sur un espace archivé ouvre sa fiche en lecture seule. Les commandes existantes permettent sa restauration avec les droits prévus. L'archivage ne supprime pas les tâches, le registre qualité, les diagrammes ni leur historique.

Les cartes restent publiques. La famille fait désormais partie des informations publiques nécessaires au filtre d'accueil. Les numéros d'affaire, dates de début des projets clients, membres, tâches et documents restent protégés par l'authentification et les droits de l'espace.

## Mise à jour

Le lot comporte une petite évolution du serveur : la route publique `/cards` fournit la famille et `/health` annonce `home_families`. Le format de base et l'API restent en version 1. Aucune migration de données ni reconfiguration Outlook n'est nécessaire.

**Mettre également le serveur à jour** pour disposer du filtre des familles. Avec un serveur v0.2.33 ou antérieur, le nouveau client reste utilisable ; ce filtre est désactivé et demande la mise à jour du serveur. Les anciennes données de famille sont conservées.

Sur Tech_11, utiliser la procédure habituelle : sauvegarde après arrêt de TechProcess-Serveur et TechProcess-Outlook, conservation de l'ancien dossier programme, remplacement du paquet serveur complet sous `C:\Users\User\TechProcessServeur`, redémarrage et contrôle HTTPS local, puis redémarrage de l'agent Outlook. Ne pas remplacer le dossier de données `C:\Users\User\AppData\Local\TechProcess\serveur`.

La publication et le lanceur existants continuent de mettre à jour les clients via le partage interne et Toolhub. Aucun Python ni téléchargement des sources n'est nécessaire pour les collaborateurs.

## Vérifications

Les tests exercent l'API réelle et l'interface Qt avec des données fictives : quatre colonnes sur plusieurs lignes à 1120 et 1536 pixels, absence de débordement horizontal, filtres et retour arrière, sous-processus, retrait des archives de l'accueil, consultation et restauration depuis l'administration, confidentialité des attributs clients, compatibilité des trois types et fonctionnement avec l'ancien serveur.

Les captures locales ont été inspectées. Le workflow Windows exécute la suite, construit les exécutables, vérifie leur démarrage et teste l'éditeur draw.io et ses exports avant de publier. Le déploiement sur Tech_11 et le rendu sur vos écrans restent à confirmer après installation.
