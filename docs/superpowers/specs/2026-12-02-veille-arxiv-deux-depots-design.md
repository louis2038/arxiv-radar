# Veille arXiv — deux dépôts autonomes

## But

Rendre le serveur Podman et le collecteur SciRate/arXiv installables, testables et versionnables séparément. Le seul lien à l’exécution est l’outil MCP `import_articles` ; aucun import Python d’un projet vers l’autre, aucune dépendance vers le dossier voisin. Le [contrat MCP existant](2026-12-01-veille-arxiv-mcp-design.md) reste en vigueur, y compris HTTP direct sur WireGuard.

## Approches et choix

- Deux workspaces d’un même dépôt : simple pour alterner les vues mais conserve le même historique, magasin d’objets et remotes. Écarté : ce ne sont pas deux dépôts autonomes.
- Extraire deux historiques filtrés : permet de suivre le code des deux applications, mais réécrit les commits historiques et exige de trancher le sort des fichiers mixtes. Écarté : l’utilisateur a choisi un nouveau départ pour le collecteur.
- **Retenu : conserver l’historique Git côté serveur, démarrer un dépôt neuf côté collecteur.** Les deux dépôts sont locaux et Jujutsu avec backend Git. `../veille_arxiv-serveur` devient un dépôt autonome au même chemin ; `../veille_arxiv-collecteur` est son voisin. Rien n’est publié, et aucun remote de publication n’est configuré par défaut dans les nouveaux dépôts.

## Serveur — `../veille_arxiv-serveur`

- Conserver `Dockerfile`/Podman, Flask/ASGI, interface web, comptes, axes et évaluations, SQLite, sauvegarde/restauration et migration hors ligne depuis une copie historique. **Le catalogue de référence est sur le serveur** : `veille-data:/data` contient `/data/articles.sqlite3`, avec les articles et les données de compte. Le cache collecteur n’est pas requis pour consulter, filtrer ni évaluer les articles déjà importés. Les routes et la base de production existantes ne changent pas. Conserver les modules et tests historiques nécessaires à cette migration, pas les anciens lanceurs de collecte ou d’évaluation locale inutilisés.
- Retirer les fichiers propres à la collecte : `install.sh`, `collect.sh`, scrapeur, navigateur, réglages et liste manuelle du collecteur, client `push_articles.py` et tests correspondants. Mettre à jour le README serveur et conserver les anciens plans comme historique avec un lien vers cette spec.
- La suite serveur et `scripts/smoke-server.sh` fonctionnent seules, avec le client du SDK MCP officiel en tant que banc de test, pas avec le CLI de l’autre dépôt. Le smoke vérifie connexion web, import/rejeu et persistance après recréation du conteneur dans un volume de test dédié. Aucun besoin de navigateur, de clé TypeSafe ou de dépôt collecteur.

## Collecteur — `../veille_arxiv-collecteur`

- Un paquet Python 3.12 géré par `uv`, avec `pyproject.toml`, `uv.lock`, README et tests indépendants. Commandes : `uv run --locked collect --push-url ORIGINE` et `uv run --locked push-articles --server ORIGINE --input FICHIER`. Pas de script d’installation ni d’installation système automatique : documenter le navigateur, Xvfb selon le système, et Playwright en extra facultatif. `uv` résout Python et les dépendances Python ; il ne remplace pas ces prérequis système. Pas de clé ni de SDK TypeSafe.
- Préserver les moteurs et filtres actuels, les ajouts manuels, la réutilisation des métadonnées et les observations Scites horodatées. Les réglages de collecte se font par options, pas par une liste personnelle incorporée. Sans option, garder fenêtre de 7 jours et seuil de 1 Scite ; catégorie par défaut `quant-ph`, les autres restent sélectionnables. Les chemins relatifs sont résolus depuis le répertoire courant. `--project` et les annotations d’évaluation quittent le collecteur : elles relèvent du serveur.
- Un cache SQLite propre à la collecte (`collecteur.sqlite3` par défaut), sans comptes, axes, notes ou listes. L’export `export-collecteur.json` ne contient que la sélection et ses métadonnées de collecte ; le replay sait aussi lire les exports précédents avec une liste `articles`, sans les modifier. Ne pas utiliser l’ancienne base comme cache du nouveau CLI ; les anciennes données du serveur se reprennent par la migration prévue à cet effet.
- Côté réseau, conserver `VEILLE_IMPORT_TOKEN`, la validation de la réponse, les lots limités à 100 articles et 1 Mio d’arguments compacts UTF-8, le refus des redirections, HTTP sans proxy d’environnement et HTTPS avec vérification TLS. Un échec d’envoi conserve l’export ; une relance ne crée pas de doublons. Faire évoluer les deux côtés du contrat explicitement et les vérifier par un test de bout en bout.

## Préparer la suite sans l’implémenter

Les futurs jobs et notifications appartiendront au serveur. Un job pourra appliquer un filtre au catalogue, exploiter des notes par axe et produire une alerte si un seuil est franchi, sans poste de collecte connecté. Garder la validation et la persistance du catalogue, le calcul des évaluations et le transport MCP séparés. Ne faire dépendre aucune de ces règles métier du navigateur ou de la connexion d’un client MCP. L’import reste sans inférence automatique.

Une future version pourra exposer une ressource d’alertes privée et utiliser `resources/subscribe` et `notifications/resources/updated` sur un transport serveur-vers-client, si le client et le serveur annoncent et prennent en charge ces capacités. L’endpoint MCP actuel est sans session persistante et ne propose pas cet abonnement. La notification MCP signale un changement ; elle ne garantit ni livraison hors connexion ni rattrapage. Les futurs jobs, règles d’évaluation automatique, droits et reprise de notifications feront l’objet d’une spec séparée. Le jeton d’import **ne devra pas** autoriser la lecture ou l’abonnement aux alertes d’un compte. Dans cette bascule : **pas de scheduler, de table de jobs, de ressource d’alertes, de changement d’authentification ni d’abonnement**.

## Bascule et critères d’acceptation

- Préparer et tester la copie serveur autonome avant de la placer au chemin actuel. Conserver le contenu de l’ancien workspace comme sauvegarde, sans toucher ni au checkout d’origine `../veille_arxiv`, ni à ses changements en cours, ni au contenu des bases et exports historiques. Ne copier aucune donnée de travail, aucun secret, aucun profil de navigateur ni environnement virtuel dans les nouveaux checkouts. Le serveur conserve ses anciens commits tels quels, y compris les anciens fichiers déjà versionnés ; notamment, l’ancienne liste manuelle sort de l’arbre courant et n’entre pas dans le dépôt collecteur. Vérifier les empreintes des fichiers historiques avant et après.
- Vérifier que chacun des deux chemins a son propre stockage Git/Jujutsu et son propre historique de travail, sans référence au magasin d’objets de l’autre. Exécuter `uv sync --locked` et les tests du collecteur dans un environnement neuf. Exécuter les tests Python, JavaScript et la recette Podman côté serveur sans le dépôt collecteur.
- Tester également ensemble les deux dépôts : avec un export de fixture et un volume temporaire, appeler le vrai `uv run --locked push-articles` sur un serveur Podman local, deux fois ; vérifier un nouvel article puis un article déjà connu, et retrouver l’article connecté au site. Pas de navigation externe ni d’appel payant dans cette recette.
