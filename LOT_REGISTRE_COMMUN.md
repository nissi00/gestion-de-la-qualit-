# Registre qualité commun et consultation des espaces

## Interface

- Le menu **Registre qualité**, sous **Modélisation**, ouvre le registre commun : Liste Maître, révisions, historique, tableau de bord, données d’entrée, page de garde, mode d’emploi et feuilles personnalisées.
- L’onglet **Registre documentaire** de chaque espace ne contient qu’un tableau et les commandes d’ajout/actualisation. La fenêtre **Ajouter des documents** reprend la Liste Maître avec une case à cocher par document. Les colonnes personnalisées, le nom construit et les dates sont affichés comme dans le registre général.
- Les commandes Modifier/Archiver/Supprimer l’espace se trouvent dans l’en-tête. Nouvelle tâche occupe leur ancien emplacement dans le planning.
- L’onglet Conception et les titres de l’éditeur deviennent **Identification**. Le menu Modélisation conserve son nom. Les codes et libellés métier des catalogues documentaires ne sont pas renommés.
- Aucun déplacement des onglets par glisser-déposer n’est ajouté.

## Affectation documentaire

Une fiche existe une seule fois dans la Liste Maître. Elle peut être non affectée ou affectée à **un seul espace**, processus, sous-processus ou projet. Les fiches déjà affectées sont indisponibles dans un autre espace, même si leur espace est archivé. L’ajout n’effectue aucune copie de fiche ni de fichier. Ce lot n’ajoute pas de commande de retrait ou de transfert entre espaces.

L’affectation est vérifiée dans une transaction SQLite, pour toute la sélection avant écriture. Deux utilisateurs ne peuvent pas affecter simultanément la même fiche à deux espaces. Les liens vers les tâches restent limités à l’espace d’affectation. Une correction ou révision dans le registre général est immédiatement reprise à l’actualisation du registre de l’espace concerné.

## Droits

Tous les comptes actifs connectés ayant terminé le changement de mot de passe provisoire peuvent consulter les espaces, leurs tâches, documents, commentaires, historiques et diagrammes. Les visiteurs restent en lecture seule. Les contrôles d’écriture sont appliqués par le serveur, indépendamment des boutons du client.

Les rôles existants d’écriture des espaces sont conservés : coordinateur/administrateur pour la gestion de l’espace et des membres, responsable de tâche pour son avancement, membres pour les commentaires et les diagrammes. Les membres, coordinateurs et administrateurs peuvent ajouter des documents au registre documentaire actif. Les espaces et tâches archivés restent en lecture seule.

Le registre qualité **commun** est consultable et modifiable par tous les comptes connectés : fiches, révisions, réglages, import et structure. Cela inclut les métadonnées des fiches affectées à des espaces archivés. Ces droits sur le registre ne donnent pas de droits d’écriture sur les tâches ni sur l’affectation d’un espace dont on n’est pas membre. Les mots de passe et l’administration des comptes sont conservés.

## Migration et compatibilité

Au premier démarrage, la migration rend nullable la portée des tables du registre dans une transaction unique et contrôle les clés étrangères avant validation. Les identifiants, références réservées, indices, auteurs, historiques, liens vers les tâches et affectations existantes sont conservés. Un document historique reste affecté à son espace d’origine, y compris archivé.

Les catalogues sont regroupés sans retirer les valeurs existantes. Les feuilles libres et colonnes complémentaires sont rassemblées ; les collisions de noms/identifiants sont distinguées par leur espace d’origine. Les anciens réglages et modèles par espace restent conservés en base. La première couverture renseignée devient la couverture commune ; les autres couvertures distinctes restent consultables comme feuilles libres. Les dates de revue existantes sont conservées même si les anciennes périodicités différaient. Un changement du réglage général s’applique aux fiches qui le suivent ; les périodicités particulières choisies dans une fiche restent inchangées.

Le serveur annonce `global_quality_registry` et `shared_space_read` dans `/health`. Un nouveau client face à un ancien serveur demande sa mise à jour pour ces écrans. Les anciens points d’entrée de registre par espace restent lisibles mais refusent les écritures avec une invitation à mettre à jour le client. Les API du registre commun utilisent `/quality`, et celles d’affectation `/processes/{id}/document-register`.

Conserver la procédure habituelle avant mise à jour : arrêter serveur/rappels, sauvegarder toutes les données, conserver l’ancien programme, installer le nouveau, vérifier `/health` et le mode Outlook avant de relancer les rappels. Ne pas restaurer une ancienne base après reprise du travail sans examiner les opérations intervenues depuis la sauvegarde.

## Vérification

Les tests couvrent l’affectation exclusive et concurrente, les refus d’écriture des visiteurs, les anciennes données (y compris archives, paramètres, colonnes, feuilles, historiques et associations), l’idempotence et l’annulation d’une migration interrompue. Le contrôle des exécutables Windows exerce le registre général, son affectation à un espace, le refus de réutilisation et la consultation d’un autre espace en lecture seule.
