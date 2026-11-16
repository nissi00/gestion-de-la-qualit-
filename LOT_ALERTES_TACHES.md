# Alerte à la création et fréquence des relances

Base : version 0.2.46. Ce lot ajoute deux réglages au formulaire des tâches.

- **Alerter maintenant** : case décochée par défaut, disponible uniquement à la création. À l’enregistrement réussi, un mail unique est préparé pour le responsable. Il peut être pris en charge par Outlook sans attendre la période de rappel ni l’heure habituelle de début des envois. L’adresse du responsable doit être valide ; sinon le formulaire signale l’erreur et la création n’est pas enregistrée avec une alerte perdue.
- **Fréquence des relances** : intervalle de 1 à 365 jours, 1 par défaut. Le coordinateur ou l’administrateur peut le régler à la création et le modifier dans la fiche. Le champ existant **Rappel avant échéance** conserve le début de la période de relance. Les relances ordinaires conservent l’heure configurée sur le serveur.

L’intervalle se compte en jours calendaires locaux, par tâche et responsable. Une alerte initiale prise en charge un lundi ne provoque pas un second rappel le lundi. Avec une fréquence de 3 jours, la prochaine relance peut avoir lieu le jeudi, si sa période de rappel a commencé. Si cette période commence plus tard, elle reste déterminante. Les relances continuent après l’échéance tant que la tâche reste active, non terminée et non annulée.

L’alerte est enregistrée dans la même transaction que la tâche. Elle reste en attente si Outlook est indisponible, y compris après un redémarrage ou un changement de jour. Son contenu est actualisé au moment de sa réservation si les consignes ou dates ont été corrigées. Une réaffectation, clôture, archive, désactivation du responsable ou perte de ses droits annule une alerte devenue sans objet. Une édition n’envoie pas une nouvelle alerte de création.

Les règles existantes de prudence sur les erreurs d’envoi sont conservées : un résultat incertain n’est pas renvoyé automatiquement. Les tentatives techniques restent distinctes de la fréquence des nouvelles relances. Une alerte de création en attente empêche un rappel ordinaire concurrent pour la même tâche et le même responsable.

Le mode **test** redirige aussi les alertes initiales vers le destinataire de test. Le mode **simulation** n’envoie aucun mail ; son historique n’est pas transformé en alerte réelle lors d’une activation ultérieure. L’agent Outlook, son compte, ses identifiants et sa tâche planifiée sont conservés.

## Reprise de l’existant

La migration ajoute `tasks.reminder_interval_days`, avec la valeur 1 pour toutes les tâches existantes. La file des mails reçoit un type de message ; les anciennes entrées restent des rappels ordinaires. Aucune alerte de création rétroactive n’est générée. Les documents, affectations documentaires, comptes, plannings, états et avancements ne sont pas remis à zéro.

Le serveur annonce `task_mail_options`. Un nouveau client face à un ancien serveur conserve le formulaire précédent sans envoyer de réglage non pris en charge. Les anciens clients conservent la fréquence déjà enregistrée lorsqu’ils modifient une tâche sans ce champ.

## Vérification

Tests des alertes avant l’heure normale et hors de la période de rappel, absence de doublon, intervalles de plusieurs jours et retards, mode test/simulation, reprise après interruption, annulation des alertes obsolètes, permissions, validation et transaction atomique. Le contrôle de l’exécutable Windows crée une tâche depuis le formulaire et exerce une file Outlook fictive sans envoyer de mail réel.
