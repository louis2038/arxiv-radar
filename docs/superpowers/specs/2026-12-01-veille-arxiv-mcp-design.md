# Veille arXiv — import MCP natif

> Document historique : les lanceurs de collecte et la structure étaient ceux du dépôt combiné. Voir la [séparation en deux dépôts](2026-12-02-veille-arxiv-deux-depots-design.md) pour l’organisation actuelle.

Ce document remplace les décisions **d’import HTTP/UTCP** de la [conception serveur initiale](2026-12-01-veille-arxiv-serveur-design.md). Le catalogue, la migration hors ligne, l’application web et ses espaces privés ne changent pas.

## Objectif et approche

Un client IA compatible MCP et `./collect.sh` peuvent appeler le même outil, **`import_articles`**, sur le serveur VPN. Un script peut l’appeler directement, sans modèle. L’outil appelle `catalog_import.import_articles()` en Python ; pas de requête REST interne, de processus MCP séparé, ni de passerelle. MCP Streamable HTTP est servi sur `/mcp`, avec des réponses JSON et sans état de session serveur. Une seule instance Podman et un seul processus applicatif servent `/mcp` et le site Flask. L’adaptation de Flask à ASGI ne change pas ses routes navigateur ni son CLI.

Approches considérées : garder REST/UTCP en plus de MCP conserverait les anciens clients mais laisserait deux entrées à maintenir ; un service MCP séparé ajouterait un déploiement sans bénéfice pour un seul outil. On choisit **MCP natif intégré** et on retire `/utcp` et `POST /api/import/articles` à la bascule. On ne remplace pas l’API utilisée par l’interface web.

## Contrat et limites

- Un seul outil : `import_articles`, arguments `{"articles":[…]}`, résultat structuré `{"inserted":1,"existing":0}`. Aucune ressource, aucun prompt, aucun outil de lecture, de compte ou d’évaluation. Aucune inférence déclenchée.
- Schéma article, normalisation arXiv, reprise des Scites strictement plus récents, validation et atomicité inchangés. Chaque lot reçoit 1 à 100 articles ; ses arguments en JSON compact UTF-8 sont limités à 1 Mio. Le corps HTTP MCP complet est borné à 2 Mio (enveloppe comprise), avec ou sans `Content-Length`.
- La clé `VEILLE_IMPORT_TOKEN` est exigée en `Authorization: Bearer …` pour toute requête MCP, y compris découverte. Sans clé configurée, l’accès MCP est fermé et le site reste utilisable. Un cookie web ne remplace pas la clé ; la clé ne donne aucun droit sur les API privées. Vérifier tout en-tête `Origin` contre l’origine web explicitement configurée dans `VEILLE_PUBLIC_URL` ; sans cette configuration, refuser les requêtes MCP qui présentent un `Origin`. Pas de CORS ouvert ni d’OAuth dans cette version ; les clients distants doivent pouvoir fournir un en-tête d’autorisation personnalisé.
- Le collecteur garde son navigateur, son cache et son export local. Les commandes `./collect.sh --push-url ORIGINE` et `push_articles.py --server ORIGINE --input FICHIER` restent identiques. Le client ajoute `/mcp`, ne suit pas les redirections et accepte HTTP comme HTTPS, sans restriction d’hôte. En HTTP, il ignore les proxys d’environnement. Réserver HTTP aux trajets protégés, par exemple lorsque WireGuard se termine sur l’hôte Podman. Il n’efface jamais l’export ; en cas d’échec, les lots déjà acceptés restent enregistrés et un renvoi est sûr.

## Déploiement et preuve attendue

Podman rootless sans Compose requis ; port publié sur la boucle locale par défaut. Pour l’accès distant, choisir entre une liaison HTTP sur l’adresse WireGuard de l’hôte et un proxy HTTPS privé accessible uniquement via le VPN. Base et volume existants du **serveur** réutilisables sans migration de schéma ; ni base ni navigateur dans l’image. Ne jamais modifier les fichiers historiques `articles.sqlite3` et `articles.json`. Vérifier sur des données temporaires avec le SDK MCP Python officiel, le CLI collecteur et une recette Podman avec connexion web, renvoi sans doublon et recréation du conteneur. Aucun appel de modèle dans les tests.
