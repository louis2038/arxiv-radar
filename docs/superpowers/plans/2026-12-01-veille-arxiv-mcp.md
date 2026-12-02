# Import MCP natif — Implementation Plan

> Document historique : les lanceurs de collecte et la structure étaient ceux du dépôt combiné. Voir la [séparation en deux dépôts](../specs/2026-12-02-veille-arxiv-deux-depots-design.md) pour l’organisation actuelle.

> Plan historique exécuté. La restriction HTTPS hors boucle locale décrite ci-dessous a ensuite été supprimée pour le déploiement WireGuard ; voir la spécification et le README à jour.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remplacer l’import REST/UTCP par un seul outil MCP, `import_articles`, utilisable par le collecteur et les clients IA.

**Architecture:** Uvicorn sert un routeur ASGI à un seul processus : `/mcp` va au SDK MCP, les autres routes à Flask via a2wsgi. L’outil appelle `catalog_import.import_articles()` directement ; aucun aller-retour HTTP interne. Le site et l’outil partagent la base sans partager leurs identifiants.

**Tech Stack:** Python 3.12, `mcp==1.30.0` (SDK officiel), `uvicorn==0.55.0`, `a2wsgi==1.10.10`, Flask, SQLite, Podman, `unittest`.

**Spec:** [2026-12-01-veille-arxiv-mcp-design.md](../specs/2026-12-01-veille-arxiv-mcp-design.md). Ce plan est un delta sur le serveur déjà implémenté dans le workspace Jujutsu `serveur` ; ne pas rejouer le plan initial.

## Global Constraints

- « Un seul outil : `import_articles`, arguments `{"articles":[…]}`, résultat structuré `{"inserted":1,"existing":0}`. » Ni évaluation ni données personnelles sur MCP.
- « Chaque lot reçoit 1 à 100 articles ; ses arguments en JSON compact UTF-8 sont limités à 1 Mio. Le corps HTTP MCP complet est borné à 2 Mio (enveloppe comprise), avec ou sans `Content-Length`. »
- Clé `VEILLE_IMPORT_TOKEN` séparée des comptes ; MCP fermé sans clé, connexion web inchangée. VPN seulement ; le client « ne suit pas les redirections et n’accepte que HTTPS hors boucle locale ».
- « Ne jamais modifier les fichiers historiques `articles.sqlite3` et `articles.json`. » Tests sur fichiers et volumes dédiés, sans TypeSafe. Pas de changement de schéma ni de Compose requis. Utiliser `jj commit` dans le workspace isolé.

## Review Focus

1. Cookie web valide ou clé absente : la découverte MCP reste fermée (T1).
2. Corps HTTP fragmenté sans taille annoncée : rejet à 2 Mio, sans importer (T1).
3. Un proxy redirige l’endpoint : le jeton ne part jamais vers la cible (T2).
4. Le deuxième lot échoue : l’export n’a pas changé et un nouvel envoi déduplique le premier lot (T2).
5. Redémarrage de l’image avec le même volume serveur : compte et article restent accessibles (T3).

### Task 1 — Outil MCP natif sur le serveur

**Fichiers :** créer `veille_mcp.py`, `veille_asgi.py`, `requirements-mcp.txt`, `tests/test_mcp_import.py` ; modifier `requirements-server.txt`.

**Interfaces :** `veille_asgi.create_asgi_app(config: Mapping[str, Any] | None = None)` retourne une app ASGI construite sur `veille_server.create_app(config)`. `veille_mcp.create_mcp(db: Path)` retourne une instance `FastMCP`. L’outil `import_articles(articles: list[dict])` retourne les deux compteurs structurés via un modèle de sortie typé. Réutiliser `catalog_import.import_articles(db, articles)` et son contrat ; la route REST reste provisoirement en place, jamais appelée par MCP.

- [ ] Écrire `test_discovery_and_replay` et `test_invalid_batch_is_atomic` : sur Uvicorn en loopback et SQLite temporaire, utiliser le SDK officiel pour `initialize`, `list_tools` et `call_tool`. Vérifier exactement un outil, aucune ressource ni prompt annoncé, résultats `{'inserted': 1, 'existing': 0}` puis `{'inserted': 0, 'existing': 1}` sur la même référence avec suffixe de version différent ; une entrée invalide dans un lot produit `isError` et aucune ligne nouvelle. Vérifier aussi la mise à jour des Scites strictement plus récents via les tests métier existants (les conserver à T3).
- [ ] Écrire `test_mcp_permissions_and_limits` : découverte sans jeton, avec mauvais jeton ou cookie web seul → `401` ; jeton valide mais `Origin` étranger → `403` ; sans clé configurée MCP → `401`, `/login` → `200` ; clé correcte seule sur `/api/data` → `401`. Envoyer un corps fragmenté de `2_097_153` octets sans `Content-Length` → `413`, puis des arguments compacts de `1_048_577` octets dans une enveloppe admise → `isError`, aucun ajout. Tester également une valeur exactement à la limite du lot.
- [ ] Lancer `python -m unittest tests.test_mcp_import -v` : rouge, `veille_asgi` absent.
- [ ] Ajouter `requirements-mcp.txt` avec le pin MCP et l’inclure depuis `requirements-server.txt` ; y pinner aussi Uvicorn et a2wsgi. Implémenter `create_mcp` en Streamable HTTP stateless avec réponse JSON et `/mcp` exact. Vérifier la taille compacte avant l’insertion ; exécuter le travail SQLite hors de la boucle ASGI. Laisser le SDK gérer la négociation MCP et son lifespan, pas de JSON-RPC maison.
- [ ] Implémenter `create_asgi_app` : router `/mcp` sans redirection ; appliquer avant le SDK l’authentification Bearer à comparaison constante, le contrôle d’`Origin` et la limite en comptant les octets reçus (interrompre au dépassement). Conserver le lifespan du SDK et adapter Flask avec `WSGIMiddleware(workers=4)`. Utiliser la config Flask `DB_PATH`, `IMPORT_TOKEN`, `PUBLIC_URL` ; ne jamais dépendre des cookies pour MCP.
- [ ] Installer `requirements-server.txt` dans l’environnement de test et relancer `python -m unittest tests.test_mcp_import tests.test_server_auth tests.test_server_spaces -v` → vert. `jj commit -m 'feat: add native MCP article import'`.

### Task 2 — Client MCP pour `collect.sh` et le replay

**Fichiers :** modifier `push_articles.py`, `tests/test_push_articles.py`, `install.sh`, `README.md` ; adapter l’aide de `scrape_scirate.py` si nécessaire. Modifier `requirements.txt` pour inclure `requirements-mcp.txt` ; garder le pin unique.

**Interfaces :** garder `push_export(path: Path, server_url: str, token: str) -> dict[str, int]`, l’affichage actuel des compteurs et les deux CLI. `server_url` est une origine, sans chemin, identifiant, query ni fragment. HTTP uniquement pour une adresse de boucle locale ou `localhost` ; HTTPS en dehors.

- [ ] Adapter `test_push_articles` à un vrai endpoint MCP T1 avec SDK, en refusant explicitement l’ancienne route REST dans la fixture : 101 articles → lots `[100, 1]`, compteurs `{'inserted': 101, 'existing': 0}` puis `{'inserted': 0, 'existing': 101}` ; le CLI garde les mêmes arguments et codes de sortie. Simuler l’échec du lot 2, vérifier l’export octet pour octet et le compte du renvoi après correction du serveur. Un serveur HTTP local qui renvoie `307` vers un second serveur ne produit aucun appel sur le second ; mauvais jeton, `isError` et résultat mal formé donnent une erreur sans imprimer le secret. URL HTTP hors loopback rejetée avant connexion.
- [ ] Lancer `python -m unittest tests.test_push_articles -v` : rouge, le client utilise encore `POST /api/import/articles`.
- [ ] Adapter `push_export` à une session SDK Streamable HTTP ouverte une seule fois par export : initialiser, appeler `import_articles` avec `{'articles': batch}` pour chaque lot, vérifier `isError` et les compteurs entiers non négatifs dont la somme égale la taille du lot. Conserver le filtrage des champs et les séparations par taille compacte : encodage `ensure_ascii=False`, séparateurs `(',', ':')`, UTF-8. Fournir au SDK un client HTTP configuré sans redirection ni désactivation des vérifications TLS, avec délai de 30 secondes ; convertir les erreurs de transport/protocole en message CLI sans secret. Importer le SDK à la demande dans le chemin d’envoi pour ne pas rendre la collecte hors ligne dépendante du réseau.
- [ ] Documenter les mêmes commandes avec une origine HTTPS et une clé dans l’environnement ; distinguer la recette de développement de la bascule Podman de T3. Vérifier que `install.sh` installe bien les dépendances du client via `requirements.txt`. Lancer `python -m unittest tests.test_push_articles tests.test_scrape_scirate -v` → vert. `jj commit -m 'feat: push collector exports through MCP'`.

### Task 3 — Bascule Podman et retrait de REST/UTCP

**Fichiers :** modifier `Dockerfile`, `.dockerignore`, `requirements-server.txt`, `veille_server.py`, `catalog_import.py`, `tests/test_catalog_import.py`, `tests/test_mcp_import.py`, `scripts/smoke-server.sh`, `README.md` ; supprimer `requirements-utcp-test.txt`. Conserver `compose.yaml` si présent, sans le rendre obligatoire.

**Interfaces :** cible image `veille_asgi:create_asgi_app --factory`, Uvicorn `--host 0.0.0.0 --port 8765 --workers 1` **dans** le conteneur. CLI Flask d’administration, volume `/data` et liaison Podman hôte `127.0.0.1` inchangés. Aucun client MCP embarqué dans le navigateur ; la recette utilise le client Python du projet sur l’hôte.

- [ ] Ajouter `test_retired_import_endpoints` : `/utcp` et `POST /api/import/articles` → `404` (même avec un compte connecté et CSRF valide). Déplacer les assertions métier indépendantes du transport de `tests/test_catalog_import.py` vers des appels directs à `import_articles` sur fichiers temporaires ; conserver `ARTICLE` et `TOKEN` utilisés par les autres tests. Faire appeler le vrai CLI MCP par `scripts/smoke-server.sh` sur un port loopback éphémère avec un export temporaire et un jeton généré ; vérifier affichage `1 new articles, 0 already known.` puis `0 new articles, 1 already known.` et retrouver l’article après recréation, connecté au même compte. Le Python hôte (`PYTHON`, défaut `python3`) doit avoir `requirements-mcp.txt`.
- [ ] Lancer `python -m unittest tests.test_mcp_import -v` puis `PYTHON="$(command -v python)" bash scripts/smoke-server.sh` : rouge, ancien import présent et `/mcp` non servi par l’image.
- [ ] Basculer l’image à Uvicorn, inclure explicitement les deux modules ASGI/MCP et le fichier de dépendances, retirer Gunicorn et conserver l’utilisateur non privilégié. Supprimer le manuel UTCP, la route REST d’import, son exemption d’auth Flask, son constructeur d’URL et les dépendances/tests spécifiques à UTCP. Garantir le `404` de l’ancien chemin : le filtre d’authentification Flask laisse Flask traiter les erreurs de routage (`request.url_rule is None`), mais contrôle toujours toute route `/api/` existante ; ne pas retirer la config web `MAX_CONTENT_LENGTH`.
- [ ] Mettre le README en conformité : URL `/mcp` pour les clients IA compatibles Streamable HTTP avec Bearer personnalisé, origine seule pour le CLI, stop/recréation avec **même volume serveur** et mise à jour conjointe du collecteur. Décrire proxy HTTPS VPN-only, `VEILLE_PUBLIC_URL`, cookie `Secure` et absence d’OAuth (pas de promesse de compatibilité universelle).
- [ ] En environnement de test : `python -m unittest discover -s tests -t .`, `node tests/test_filters.js`, `PYTHON="$(command -v python)" bash scripts/smoke-server.sh`, puis `git diff --check` → vert. Confirmer que le smoke n’a monté aucun catalogue utilisateur. `jj commit -m 'feat: deploy MCP and retire the legacy import endpoints'`.
