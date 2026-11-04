# Comptes, archives, calendrier et navigation

## Comptes dans Administration

Sélectionner un compte dans **Administration → Comptes**, puis utiliser **Modifier le compte**, **Réinitialiser le mot de passe**, **Activer / Désactiver** ou **Supprimer le compte**. Le nom, l’identifiant, l’adresse mail et le rôle sont modifiables. Une modification d’identifiant ou de droits ferme les sessions de la personne ; la modification du nom ou du mail les conserve.

Les nouveaux comptes et les mots de passe réinitialisés sont provisoires. La personne doit se connecter avec ce mot de passe, puis définir son mot de passe personnel avant d’accéder aux espaces. Le nouveau mot de passe doit être différent et comporter au moins 12 caractères. Les comptes déjà présents avant cette mise à jour conservent leurs mots de passe et leur accès. Le bouton **👁** affiche uniquement le texte en cours de saisie ; aucun mot de passe existant n’est consultable. **Mon mot de passe**, dans la barre latérale, permet de changer son propre mot de passe.

Le dernier administrateur actif est protégé. Il est impossible de supprimer ou désactiver son propre compte. Avant de désactiver une personne, réaffecter ses espaces et tâches actifs. Un compte lié à une activité ou un historique doit être désactivé, plutôt que supprimé. L’administration conserve la liste des comptes désactivés ; ils ne peuvent plus se connecter ni recevoir les rappels actifs.

## Espaces et tâches

**Administration → Espaces** liste les espaces actifs et archivés. Double-cliquer pour ouvrir l’espace. Le coordinateur ou l’administrateur peut ensuite modifier ses informations, archiver, restaurer ou supprimer l’espace. L’accueil possède aussi un filtre **Inclure les archives**, disponible après connexion.

Dans le planning, sélectionner une tâche puis utiliser **Archiver la tâche**, **Restaurer la tâche** ou **Supprimer la tâche**. Le filtre **Inclure les tâches archivées** rend les archives accessibles. Les archives sont en lecture seule ; leurs documents et leur historique restent consultables. Restaurer un élément avant de le modifier.

- **Suppression** : uniquement pour une tâche vierge (sans avancement, document, commentaire, tâche dépendante ou envoi tenté), un espace vide sans activité autre que sa création, ou un compte sans références métier. Les traces génériques de création/suppression sont conservées. Sinon l’application demande d’archiver ou désactiver.
- **Archivage** : retire les éléments des vues actives et arrête leurs rappels en attente. Une tâche préalable doit être détachée de ses successeurs ou ses successeurs archivés d’abord.
- **Sous-espaces** : archiver un parent archive ses descendants actifs. La restauration rétablit ceux archivés avec lui et préserve les sous-espaces déjà archivés séparément. Gérer tous les descendants exige les droits sur chacun ; sinon demander à l’administrateur.
- **Restauration** : nécessite un parent, un coordinateur, des responsables et des tâches préalables utilisables. Les tâches archivées individuellement restent archivées lors de la restauration de leur espace.

Les droits sont vérifiés côté serveur. Les rattachements d’espaces ne peuvent pas former de boucle. La hiérarchie de sous-tâches ne fait pas partie de cette version ; les dépendances fin-début restent disponibles.

## Calendrier

Le Gantt s’ouvre sur le mois courant, avec aujourd’hui visible. **Début / Fin → Appliquer** choisit une plage, y compris sans tâches. Les raccourcis **Ce mois**, **3 prochains mois**, **Tout le projet**, **Mois précédent/suivant** et **Aujourd’hui** facilitent la navigation.

La vue **Jour / Semaine / Mois** règle le niveau de détail. À vue identique, l’échelle ne rétrécit pas automatiquement quand la période s’allonge. Les noms restent fixes à gauche et les dates en haut ; les barres de défilement parcourent la grille. Les mois et années sont affichés, le trait orange marque aujourd’hui. Les tâches chevauchant la plage restent visibles ; des flèches indiquent les portions hors période. La période est limitée à 36 525 jours pour éviter une grille excessivement grande.

**Actualiser** conserve la période, la vue, la sélection, les onglets et la position du calendrier. Le nombre de tâches affichées sur la période est indiqué ; les indicateurs du projet concernent les tâches chargées, même hors de cette période.

## Retour

La flèche **← Retour** suit l’historique de navigation dans la fenêtre, en conservant les filtres, onglets, sélections et positions. **Accueil** revient directement aux espaces. Le passage entre parent et sous-espace conserve les vues. L’historique est effacé à la déconnexion et ne prolonge pas la durée de session. Quitter un formulaire modifié sans enregistrer demande confirmation.

## Mise à jour et restauration

Mettre à jour le **serveur central** en plus des clients. Arrêter les tâches `TechProcess-Outlook` et `TechProcess-Serveur`, sauvegarder la base et les documents, puis remplacer le dossier programme complet. Les paramètres mail et les certificats restent aux emplacements existants. Au démarrage, le serveur ajoute les colonnes nécessaires sans supprimer les données ; le protocole de distribution conserve `data_schema: 1`.

Le client détecte les fonctions annoncées par le serveur. Si le serveur est encore ancien, le planning reste accessible et les nouvelles commandes de gestion sont indisponibles jusqu’à sa mise à jour. Les anciens clients doivent être relancés avec le lanceur pour gérer les nouveaux mots de passe provisoires.

Un ancien serveur ignore les nouveaux états de désactivation et d’archivage : **ne pas revenir aux anciens binaires seuls après utilisation de ces fonctions**. En cas de retour arrière, restaurer ensemble les binaires correspondants et la sauvegarde cohérente de la base/documents, service arrêté, dans un dossier vide. Les changements effectués après cette sauvegarde doivent être pris en compte avant restauration. La configuration mail et les clés ne sont pas dans la sauvegarde métier ; conserver les procédures Microsoft 365/Outlook existantes.
