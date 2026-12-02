# Veille arXiv sur serveur privé : conception v1

> Document historique : les lanceurs de collecte et la structure étaient ceux du dépôt combiné. Voir la [séparation en deux dépôts](2026-12-02-veille-arxiv-deux-depots-design.md) pour l’organisation actuelle.

## Objectif

Plusieurs utilisateurs accèdent via le VPN à la même veille scientifique. Le catalogue d’articles est commun, mais chaque compte se connecte avec un identifiant et un mot de passe pour retrouver ses axes de recherche et ses listes. L’application serveur ne dépend ni de SciRate ni d’un navigateur pour recevoir des articles.

## Approches

- **Retenue : API HTTP dans l’application et manuel UTCP.** Le collecteur existant ou un agent compatible appelle le même endpoint. Pas de service supplémentaire à déployer pour un seul outil.
- **Écartée pour la v1 : passerelle UTCP séparée.** Utile si plusieurs applications doivent un jour publier leurs outils ensemble ; introduit ici un service sans gain immédiat.
- Le partage direct de SQLite avec le collecteur est exclu : le collecteur et le serveur doivent pouvoir tourner sur des machines différentes et la clé d’import ne doit pas donner accès aux données personnelles.

## Comptes et espaces personnels

- Comptes créés et mots de passe réinitialisés par l’exploitant via une commande locale, sans inscription publique ni récupération par courriel. Mots de passe hachés via une bibliothèque éprouvée ; session par cookie `HttpOnly`, `SameSite`, et `Secure` si HTTPS ; protection CSRF des changements depuis le navigateur. Le VPN limite l’accès réseau, mais ne remplace pas l’identification ni les contrôles côté serveur.
- Un compte possède zéro, un ou plusieurs axes ; un axe a un seul propriétaire. Deux comptes peuvent utiliser le même nom d’axe ou de liste sans conflit. Le catalogue et les relevés de Scites sont communs. Les axes, versions, évaluations, listes et réglages d’affichage sont privés. L’application déduit le propriétaire de la session et contrôle chaque lecture et modification, y compris si un identifiant est fourni directement à l’API.

## Axes, tableau et évaluations

- L’entité `Person` et le profil qui regroupe plusieurs axes disparaissent de l’application. Le menu permet de gérer directement des axes nommés, identifiés indépendamment de leur nom et de leur position à l’écran. Un axe contient un contexte et au moins une question. Modifier son contenu crée une version sans modifier les autres axes ni effacer les résultats précédents.
- La sélection des axes actifs sert à la fois pour le tableau et pour la prochaine demande d’évaluation. Chaque axe actif a une colonne de score sur 100 ; un score absent s’affiche `—`. Masquer un axe ne supprime rien. Sans axe actif, le catalogue reste consultable et le bouton d’évaluation est désactivé. Les filtres de score portent sur les axes actifs, avec le choix « au moins un » ou « tous » ; le tri par score cible un axe actif explicitement, avec les notes absentes en dernier. Aucun maximum, score global ou « meilleur axe » n’est affiché ou calculé pour les nouvelles évaluations.
- La confirmation liste les articles et axes sélectionnés. TypeSafe ne reçoit que les axes confirmés pour ces articles ; les axes d’un autre compte sont refusés côté serveur. Un article peut toujours faire l’objet d’un seul appel regroupant plusieurs axes confirmés. Par défaut, on réutilise les résultats complets existants, y compris d’une version antérieure, signalée comme telle. Réévaluer utilise les versions confirmées sans toucher aux axes non sélectionnés. Le score, ses détails et son historique sont rattachés au couple article–version d’axe.
- La clé TypeSafe reste côté serveur et les appels sont facturés sur cette clé. Les confirmations et l’état affiché appartiennent au compte initiateur ; une seule évaluation à la fois pour l’instance, sans exposer aux autres comptes son contenu ni sa progression. Pas de quotas par compte dans cette version ; sans clé, consultation et import restent utilisables.

## Collecte et outil UTCP

> Section historique : la [conception MCP native](2026-12-01-veille-arxiv-mcp-design.md) remplace ce contrat d’import pour la prochaine version.

- `./collect.sh` continue de collecter SciRate et arXiv là où le navigateur fonctionne. Il garde son cache et son export locaux ; un mode d’envoi explicite permet de pousser le résultat ou de renvoyer un export existant sans recollecter. L’échec d’un envoi ne supprime pas l’export et doit être signalé avec un code de sortie non nul. Aucun navigateur, pilote ni profil de navigateur dans l’image du serveur.
- Le manuel UTCP déclare exactement un outil, `import_articles`, utilisant `POST /api/import/articles`. Le contrat et l’appel sont vérifiés avec un client UTCP de référence. Le manuel peut être lu sur le VPN et ne contient aucun secret. L’appel utilise une clé d’import distincte des comptes, fournie à l’exécution dans `Authorization: Bearer …`. Cette clé ne peut lire ni écrire aucune donnée personnelle ; une session web seule ne peut pas importer.
- Le corps est un lot JSON `{"articles": [...]}`. Chaque article contient `arxiv_id`, `date`, `authors`, `title`, `abstract` et `categories` au format de l’export actuel ; `scites` et `scites_fetched_at` sont facultatifs, mais doivent être fournis ensemble ou être tous deux absents/nuls. Le serveur fixe et documente des limites de taille ; le client découpe les gros exports en lots. La réponse indique combien d’articles sont nouveaux et combien sont déjà connus.
- Chaque lot est validé et enregistré atomiquement. L’ID arXiv canonique ignore le suffixe de version. Réenvoyer un lot valide ne crée ni doublon ni appel au modèle. Les métadonnées arXiv initiales sont conservées ; seul un relevé de Scites strictement plus récent peut remplacer un relevé existant. Une observation manquante n’efface rien. Une entrée invalide rejette le lot entier sans modifier le catalogue. Le serveur ne navigue pas vers les sources et n’exécute pas de commande à la réception du lot.

## Conteneur et données existantes

- Un conteneur web sur un seul serveur, avec un serveur HTTP de production et un seul processus applicatif pour conserver la coordination actuelle des évaluations. Docker Compose fournit une configuration de référence : volume SQLite persistant, secrets injectés au démarrage, accès depuis une adresse du VPN ou derrière un proxy accessible seulement via le VPN. Aucun port public par défaut. Ni secrets ni base existante dans l’image. Le guide indique comment limiter le port au VPN et configurer HTTPS si un proxy TLS est disponible.
- Une installation neuve part d’un volume vide. Pour reprendre l’existant, l’exploitant sauvegarde la base et travaille sur une copie. Le catalogue est repris en bloc ; l’exploitant attribue explicitement les anciens profils et listes à des comptes. Chaque axe du profil courant est migré séparément (par défaut, nom de l’ancien profil et lettre de l’axe). On reprend les résultats par axe lorsque le contexte et les questions historiques correspondent sans ambiguïté à un axe migré ; une lettre seule ne prouve pas cette correspondance, car l’ordre a pu changer. Les scores seulement agrégés, les correspondances historiques ambiguës et les données non attribuées ne sont pas publiés. Le rapport de migration les signale ; la base originale reste disponible et inchangée.
- Vérification attendue : deux comptes voient le même article importé mais ne peuvent pas accéder aux axes, notes ou listes de l’autre, même directement via l’API. Avec deux axes sur un compte, en désactiver un masque sa colonne ; une évaluation simulée ne reçoit que l’axe actif et laisse intactes les notes de l’autre. Tester aussi la migration, la persistance après recréation du conteneur et un import UTCP puis son renvoi, sans appel payant.

## Hors périmètre

Pas d’accès public, de SSO, de rôles avancés, d’axes partagés, de jeton HTTP donnant accès à tous les comptes, de recommandation UTCP ni de planification de la collecte. L’administration des comptes reste locale au serveur. Un futur outil `find_relevant_articles` devra être autorisé au nom d’un compte et ne réutilisera pas la clé d’import.
