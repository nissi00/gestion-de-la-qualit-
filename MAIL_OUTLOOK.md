# Rappels avec Outlook classique — Tech_11

Ce mode utilise **Outlook classique installé sur Tech_11**, avec le compte `info@techsystemes.fr` déjà testé. Aucune inscription d’application Microsoft 365 ni mot de passe Outlook supplémentaire n’est demandé par Tech Process. Les règles de sécurité Outlook restent en vigueur ; aucune protection n’est désactivée.

Le serveur central conserve la base et les tâches. **TechProcessOutlook.exe** fonctionne dans la session Windows connectée et transmet les mails à Outlook. Il ne lit pas directement SQLite. Le PC doit rester allumé, la session `tech_11\user` connectée et Outlook configuré. Une fermeture de session arrête l’agent ; à la connexion suivante, il reprend les rappels encore pertinents du jour, sans rattraper les jours anciens.

## Installation initiale

1. Mettre à jour le **dossier serveur complet** avec le nouveau paquet validé, après arrêt et sauvegarde comme pour la version 0.2.12. Le dossier `C:\Users\User\TechProcessServeur` doit contenir `TechProcessServeur.exe`, `_internal` et le nouveau `TechProcessOutlook.exe`. Conserver le dossier des données et les certificats existants.
2. Sous **le même compte Windows qui utilise Outlook**, ouvrir PowerShell. Arrêter le serveur et configurer ce mode :

```powershell
Stop-ScheduledTask -TaskName 'TechProcess-Serveur'
& 'C:\Users\User\TechProcessServeur\TechProcessServeur.exe' --configure-outlook --data-dir 'C:\Users\User\AppData\Local\TechProcess\serveur'
```

Choisir d’abord **test**, expéditeur `info@techsystemes.fr`, destinataire de test `info@techsystemes.fr`, heure 8, port 8765. Le certificat proposé est `C:\Users\User\AppData\Local\TechProcess\certificats\autorite.crt`. Tous les rappels du mode test vont uniquement à cette adresse. L’heure est locale au serveur ; aucune génération avant cette heure.

3. Installer l’agent à la connexion Windows, puis démarrer serveur et agent :

```powershell
& 'C:\Users\User\TechProcessServeur\TechProcessServeur.exe' --install-outlook-task --data-dir 'C:\Users\User\AppData\Local\TechProcess\serveur'
Start-ScheduledTask -TaskName 'TechProcess-Serveur'
Start-ScheduledTask -TaskName 'TechProcess-Outlook'
Get-ScheduledTask -TaskName 'TechProcess*' | Format-Table TaskName,State
```

Si Windows refuse la création de la tâche, réessayer avec les droits nécessaires **sous ce même compte**, sans sélectionner un autre compte administrateur. Le serveur conserve sa tâche S4U au démarrage ; l’agent utilise une tâche **Interactive**, à la connexion. Il n’a pas besoin d’une fenêtre Tech Process ouverte. Son exécutable et les commandes PowerShell internes sont masqués pendant le fonctionnement normal.

4. Dans l’administration de Tech Process, renseigner les adresses professionnelles et vérifier le dernier contact de l’agent. Créer une tâche de contrôle arrivant à échéance aujourd’hui, puis vérifier le mail reçu et la ligne **Remis à Outlook**. Sans tâche éligible, aucun mail n’est créé automatiquement par l’installation.
5. Après validation, arrêter **les deux tâches**, relancer `--configure-outlook`, choisir **live** et confirmer `ACTIVER`. Redémarrer serveur puis agent. Les rappels partent alors vers les responsables réels.

## Suivi et dépannage

Le formulaire des tâches propose **Alerter maintenant** à la création et **Fréquence des relances** en jours. L’alerte initiale peut être traitée avant l’heure habituelle ; les relances ordinaires gardent leur période avant échéance et cette heure de début. La fréquence vaut 1 jour pour les tâches existantes. Voir [LOT_ALERTES_TACHES.md](LOT_ALERTES_TACHES.md) pour les règles de cadence, de reprise et de compatibilité.

- **Remis à Outlook** signifie que `Send()` a accepté le message ; cela ne garantit ni réception ni lecture. Contrôler aussi la boîte d’envoi et les éléments envoyés Outlook.
- Avant toute réservation, l’agent contrôle le compte Outlook et son état en ligne. Si Outlook est indisponible, les rappels restent en attente et sont revérifiés chaque minute.
- En cas d’interruption pendant l’envoi, l’état devient **Incertain**. Il n’y a pas de réexpédition automatique de ce mail. Vérifier Outlook avant toute action manuelle.
- Journal local : `C:\Users\User\AppData\Local\TechProcess\serveur\mail-private\outlook-agent.log`. Il n’enregistre pas le contenu des messages ni la clé locale.
- Les échanges agent/serveur utilisent HTTPS sur `127.0.0.1`, le certificat interne et une clé locale générée et protégée par Windows. Les routes agent sont refusées depuis les autres postes et aux sessions utilisateur ordinaires.
- Ne pas supprimer `outlook-receipt.json` pour débloquer un envoi : ce reçu protège contre les doublons après une coupure. La confirmation est reprise sans renvoyer le mail.
- Les paramètres, la clé et le reçu restent sur Tech_11 dans `mail-private`, hors GitHub et du partage commun. Comme le mode Graph, ils ne sont pas inclus dans la sauvegarde métier ; une restauration se prépare en simulation dans un dossier vide.

Pour suspendre les mails : arrêter `TechProcess-Outlook`, arrêter le serveur, configurer le mode **simulation** puis redémarrer le serveur. Les utilisateurs continuent à travailler.
