# Rappels et relances avec Microsoft 365

Tech Process peut envoyer les rappels depuis **la boîte professionnelle personnelle choisie** dans Microsoft 365 / Exchange Online. Outlook n'a pas besoin de rester ouvert. Les collaborateurs reçoivent des mails ordinaires ; leur connexion à Tech Process reste distincte de Microsoft. Cette intégration ne crée pas de rendez-vous ni de tâches Outlook.

**L'envoi réel n'est pas activé par la seule installation d'une nouvelle version.** Sans configuration, le service reste en simulation. L'informatique doit préparer l'autorisation Microsoft 365 et configurer la machine centrale. Une boîte Outlook.com personnelle ou une boîte Exchange uniquement sur site ne correspond pas à cette configuration.

## Préparer la boîte avec l'informatique

Le serveur doit rester allumé pour traiter les échéances, avec un accès HTTPS sortant vers `login.microsoftonline.com` et `graph.microsoft.com`. Aucun port entrant depuis Internet n'est nécessaire pour ces envois.

L'administrateur Microsoft 365 prépare :

- Une inscription d'application Entra **dans le tenant de l'entreprise**, destinée à Tech Process.
- Les GUID du tenant et de l'application, ainsi que l'adresse exacte de la boîte expéditrice autorisée.
- Un secret d'application avec une expiration et un responsable de renouvellement. Il s'agit de sa **valeur**, pas de son identifiant, et jamais du mot de passe Outlook de la personne.
- Le rôle Exchange **`Application Mail.Send`**, limité à cette seule boîte avec **Application RBAC**. Aucun droit de lecture des messages n'est requis.

Ne pas ajouter un consentement Entra `Mail.Send` non borné : les autorisations Entra et Exchange RBAC s'additionnent. Un périmètre RBAC seul ne réduit pas une autorisation plus large déjà consentie dans Entra. L'informatique doit auditer les deux systèmes. [Référence Microsoft : Application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac).

Exemple à adapter **par l'administrateur Exchange**, après `Connect-ExchangeOnline`. Les valeurs ci-dessous sont fictives :

```powershell
$clientId = "GUID-APPLICATION"
$principalId = "GUID-OBJET-APPLICATION-ENTREPRISE"
$sender = "prenom.nom@entreprise.fr"

New-ServicePrincipal -AppId $clientId -ObjectId $principalId -DisplayName "Tech Process"
New-ManagementScope -Name "TechProcess-Expediteur" -RecipientRestrictionFilter "PrimarySmtpAddress -eq '$sender'"
New-ManagementRoleAssignment -Name "TechProcess-Envoi" -App $principalId -Role "Application Mail.Send" -CustomResourceScope "TechProcess-Expediteur"
Test-ServicePrincipalAuthorization -Identity $principalId -Resource $sender
Test-ServicePrincipalAuthorization -Identity $principalId -Resource "autre.boite@entreprise.fr"
```

Utiliser l'**Object ID du principal de service dans Applications d'entreprise**, et non l'Object ID de l'inscription d'application. Vérifier que le filtre ne sélectionne que la boîte choisie. Le contrôle doit montrer l'expéditeur dans le périmètre et l'autre boîte hors périmètre. Ce contrôle RBAC ne teste pas les consentements Entra ; la propagation effective peut prendre jusqu'à deux heures. Références : [principal de service](https://learn.microsoft.com/en-us/powershell/module/exchangepowershell/new-serviceprincipal?view=exchange-ps), [périmètre Exchange](https://learn.microsoft.com/en-us/powershell/module/exchangepowershell/new-managementscope?view=exchange-ps), [contrôle RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac#testing-authorization).

L'authentification du service utilise OAuth `client_credentials` pour Microsoft Graph. Le pilote accepte un secret ; une évolution vers un certificat pourra être étudiée avec l'informatique. [Référence Microsoft : authentification du service](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow).

## Configurer le serveur, une seule fois

Sur **la machine qui héberge le service central**, arrêter Tech Process et ouvrir un terminal autorisé dans le dossier complet de `TechProcessServeur.exe`. Le chemin des données doit être celui de l'installation réelle, sur disque local :

```powershell
.\TechProcessServeur.exe --configure-mail --data-dir "C:\TechProcessData"
.\TechProcessServeur.exe --mail-status --data-dir "C:\TechProcessData"
```

La configuration demande le tenant, le client, l'expéditeur, le secret masqué, le mode, le destinataire de test et l'heure locale de début des envois (8 h par défaut, valeur de 0 à 23). Choisir d'abord **`test`** avec une adresse de contrôle explicitement autorisée. `--mail-status` permet de vérifier les paramètres sans afficher le secret. Les changements sont chargés au prochain démarrage du service ; une configuration invalide bloque les envois.

| Mode | Comportement attendu |
| --- | --- |
| `simulation` | Rappels enregistrés sans envoi de mail. |
| `test` | Tous les rappels sont redirigés vers `test_recipient`, obligatoire. Le corps indique le destinataire initialement prévu. |
| `live` | Rappels vers les responsables des tâches, à leurs adresses enregistrées dans Tech Process. |

Les paramètres sont locaux dans `C:\TechProcessData\mail-private\mail-config.json`. Le champ `secret_file` référence un secret protégé sous `mail-private\mail-secret-UUID.bin` ; le nouveau JSON n'est publié qu'après l'écriture du nouveau secret. La configuration et le dossier `mail-private` ne doivent être ni publiés sur le partage commun, ni envoyés dans GitHub, ni inclus dans une sauvegarde à distribuer. Ne jamais communiquer le secret dans une conversation ou une commande.

Sur Windows, le secret est chiffré avec DPAPI à l'échelle de la machine. **Les ACL restent indispensables** : un autre utilisateur de cette machine pourrait déchiffrer un fichier lisible. Exécuter `--configure-mail` sous **le même compte Windows que la tâche serveur** : le dossier autorise ce compte et SYSTEM, et retire l'héritage des droits. Sur le pilote actuel, il s'agit de `tech_11\user`, données dans `C:\Users\User\AppData\Local\TechProcess\serveur`. Le configurateur refuse de modifier les paramètres tant que le serveur utilise ce dossier. [Référence Microsoft : DPAPI machine](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).

## Tester, puis activer

```powershell
.\TechProcessServeur.exe --test-mail --data-dir "C:\TechProcessData"
```

Cette commande nécessite le mode `test` ou `live` et la confirmation locale **`ENVOYER`**. Elle envoie **un seul message réel** au `test_recipient` en mode `test`, ou à la boîte expéditrice en mode `live`. Elle est refusée en simulation et ne déclenche pas un envoi aux collaborateurs.

Vérifier sa réception et l'expéditeur. Une acceptation par Graph ne garantit pas à elle seule la livraison : contrôler aussi les courriers indésirables ou le suivi des messages Exchange en cas d'absence. [Référence Microsoft : `sendMail`](https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0).

Redémarrer ensuite le service avec ses options habituelles (`--serve`, données, port et certificats). Tester une tâche attribuée à un compte de contrôle, les délais et le journal des rappels dans l'administration. Vérifier les adresses des collaborateurs. Quand ce contrôle est concluant, arrêter le service, relancer `--configure-mail`, choisir `live`, confirmer **`ACTIVER`**, puis redémarrer. La configuration seule ne crée pas le démarrage automatique du serveur.

En mode réel, les mails partent avec l'identité de la boîte choisie ; les réponses peuvent donc arriver dans cette boîte. Le serveur central doit fonctionner même lorsque personne n'a ouvert l'application. La démonstration locale reste en simulation.

## Suivre les rappels

Le service vérifie les tâches chaque minute et prépare les rappels à partir de l'heure locale configurée. Une tâche non terminée/non annulée reçoit un rappel quotidien pendant sa période d'alerte, le jour de l'échéance et chaque jour de retard. Les rappels des jours précédents sont annulés : un redémarrage ne provoque pas une rafale de rattrapage.

Le journal distingue les simulations, les envois acceptés, les échecs et les résultats **incertains**. Certaines erreurs survenues avant l'envoi, ainsi que les réponses 401 ou 429, permettent au maximum trois tentatives. Un timeout lors de l'envoi ou une réponse 5xx peut masquer une acceptation déjà effectuée : l'application ne renvoie pas automatiquement ce message. Vérifier le suivi Exchange avant toute action manuelle, pour éviter un doublon. L'acceptation ne vaut pas accusé de lecture.

## Mettre à jour le service central

Le lanceur met à jour les **clients**, pas le serveur. Pour cette nouvelle fonction :

1. Prévoir une courte interruption et arrêter le service ainsi que sa tâche de redémarrage éventuelle.
2. Sauvegarder la base et les documents avec l'utilitaire prévu ; conserver le dossier des données local intact. L'utilitaire ne sauvegarde pas la configuration mail ni le secret. Ne pas remplacer cette sauvegarde par une copie complète de ces fichiers vers le partage.
3. Extraire le **paquet serveur complet** de la version validée dans un nouveau dossier. Conserver l'ancien pour retour arrière. L'exécutable et son dossier `_internal` doivent provenir du même paquet ; ne pas copier uniquement le `.exe` par-dessus une ancienne version.
4. Adapter la cible de la tâche/service à ce dossier, en conservant le même `--data-dir`, l'identité Windows et les certificats. Configurer et tester le mail sur cette machine avant l'activation réelle.
5. Redémarrer, vérifier la connexion d'un client, le mode mail, le test de réception et l'historique des rappels. Réactiver le démarrage automatique prévu par l'informatique.

Une restauration de données ou un changement de machine nécessite de **reconfigurer le mail** et de fournir un secret valide sur la machine cible. Ne pas compter sur la portabilité des fichiers `mail-private\mail-secret-UUID.bin`. Une sauvegarde ancienne peut contenir des rappels en attente qui ont depuis été envoyés : restaurer dans un dossier vide, garder la simulation et vérifier le journal avant de réactiver le réel. Éviter une réactivation le même jour sans rapprochement avec les éléments envoyés. Renouveler le secret avant expiration en relançant `--configure-mail`, puis tester et redémarrer.

En cas d'erreur d'authentification, vérifier tenant/client, valeur et expiration du secret. En cas de refus d'envoi, faire contrôler le rôle et son périmètre Exchange, les consentements Entra et la propagation. Les journaux et `--mail-status` servent au diagnostic ; ne pas y ajouter de secret. Pour suspendre les envois, configurer `simulation` et redémarrer le service.
