# Veille arXiv sur serveur privé Implementation Plan

> Document historique : les lanceurs de collecte et la structure étaient ceux du dépôt combiné. Voir la [séparation en deux dépôts](../specs/2026-12-02-veille-arxiv-deux-depots-design.md) pour l’organisation actuelle.

> Plan historique déjà exécuté. Pour la suite, le [plan MCP natif](2026-12-01-veille-arxiv-mcp.md) remplace l’import de la tâche 5 et adapte la recette Podman de la tâche 7, sans rejouer les autres tâches.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Déployer via VPN un catalogue arXiv commun avec comptes, axes de recherche privés et un seul outil UTCP d’import.

**Architecture:** Un serveur Flask/Gunicorn mono-processus sert l’interface existante adaptée aux axes et persiste dans SQLite. Le collecteur garde son stockage local et peut pousser ses exports par HTTP ; l’application héberge le manuel UTCP du même endpoint.

**Tech Stack:** Python 3.12, SQLite, Flask/Werkzeug, Gunicorn, JavaScript sans framework, SDK TypeSafe existant, Docker Compose, `unittest` et Node pour les tests.

**Spec:** [2026-12-01-veille-arxiv-serveur-design.md](../specs/2026-12-01-veille-arxiv-serveur-design.md)

## Global Constraints

- Un axe a un seul propriétaire ; catalogue et relevés de Scites communs ; axes, versions, évaluations, listes et réglages d’affichage privés.
- Aucun maximum, score global ou « meilleur axe » n’est affiché ou calculé pour les nouvelles évaluations. « Une seule évaluation à la fois pour l’instance ».
- « Le manuel UTCP déclare exactement un outil, `import_articles`, utilisant `POST /api/import/articles`. » Aucun jeton HTTP donnant accès à tous les comptes.
- « Aucun navigateur, pilote ni profil de navigateur dans l’image du serveur. » « Aucun port public par défaut. Ni secrets ni base existante dans l’image. »
- Cookies `HttpOnly`, `SameSite`, et `Secure` si HTTPS ; CSRF sur les changements depuis le navigateur ; aucun appel payant dans les tests.
- La base locale d’origine et les changements utilisateur déjà présents dans `collect.sh` et `install.sh` restent intacts. Vérifier l’identité Git et isoler le travail avant exécution ; ne pas embarquer de modifications étrangères aux commits de tâche.

## Review Focus

1. Une réinitialisation de mot de passe invalide aussi les sessions existantes (T1).
2. Deux comptes peuvent créer des axes et listes de même nom sans partager leurs données (T2).
3. Un jeton de confirmation copié ne peut être ni consommé ni invalidé par un autre compte (T3).
4. Un relevé Scites au même instant, même avec un décalage horaire différent, ne remplace rien (T5).
5. Une lettre d’axe réutilisée pour un autre sujet n’entraîne pas de réattribution silencieuse (T6).

---

## Carte des fichiers et ordre des livraisons

- **T1–T4 : espace personnel utilisable.** `veille_server.py` : fabrique Flask, authentification, HTTP et CLI ; `server_store.py` : données privées, utilisant `ArticleStore` pour le catalogue. `axis_evaluations.py` : coordination et appels TypeSafe par axe. `web/` : interface axes et filtres. Garder les anciennes commandes de collecte et de lecture SQLite comme outils locaux, jamais comme routes du nouveau serveur. T4 fait pointer `veille_ui.py` vers la nouvelle fabrique, en conservant `--db`/`--port` pour le démarrage local ; Gunicorn est le point d’entrée serveur.
- **T5 : import autonome.** `catalog_import.py` : schéma du lot et transaction catalogue ; `push_articles.py` : envoi depuis un export, utilisable séparément ou après collecte. `requirements-utcp-test.txt` : client officiel de test uniquement.
- **T6–T7 : exploitation.** `migrate_legacy.py` : migration hors ligne ; `Dockerfile`, `.dockerignore`, `compose.yaml` et guide `README.md` : installation, secrets, VPN et sauvegarde. Ces trois livraisons peuvent être relues séparément ; le déploiement final utilise les deux premières.

Les blocs de tests ci-dessous fixent les entrées et assertions essentielles ; créer la base temporaire, les deux comptes `alice`/`bob` et les doublures dans chaque module de test concerné. Commandes à exécuter depuis la racine dans l’environnement de développement.

### Task 1 — Connexion et administration locale

**Fichiers :** `veille_server.py`, `server_store.py`, `requirements-server.txt`, `tests/test_server_auth.py`.

**Interfaces produites :** `create_app(config: Mapping[str, Any] | None = None) -> Flask`, `ServerStore(path: Path)` (gestionnaire de contexte), `create_account(username: str, password: str) -> int`, `reset_password(username: str, password: str) -> None`. ID de compte entier exposé au serveur via `g.account_id`. Routes `GET /`, `GET/POST /login` et `POST /logout` ; requête navigateur anonyme vers `/` redirigée vers `/login`, API personnelle anonyme en `401` JSON. Mutations de session via formulaire et jeton CSRF, mutations JSON avec `X-CSRF-Token`.

- [ ] Écrire les tests de session et d’administration (`unittest` + client Flask) :
  ```python
  assert anonymous.get('/').status_code == 302
  assert login(alice, 'mauvais').status_code == 401
  assert login(alice, 'correct').status_code == 302
  assert 'HttpOnly' in session_header and 'SameSite=Lax' in session_header
  assert 'Secure' in https_session_header
  assert alice.post('/logout').status_code == 403
  reset_password('alice', 'nouveau')
  assert alice.get('/').status_code == 302
  assert login(alice, 'correct').status_code == 401
  ```
- [ ] Rouge : `python -m unittest tests.test_server_auth -v` échoue car la fabrique n’existe pas.
- [ ] Implémenter les comptes dans `ServerStore` et les commandes `flask --app veille_server create-account USERNAME` et `reset-password USERNAME`, avec saisie masquée et confirmation. Hacher avec Werkzeug scrypt ; conserver une révision d’authentification vérifiée à chaque requête pour révoquer les sessions après reset. Effacer l’ancienne session au login/logout.
- [ ] Implémenter `create_app` et ses routes ; `VEILLE_DB`, `VEILLE_SESSION_SECRET` requis en déploiement, `VEILLE_SECURE_COOKIE` configurable, `VEILLE_PUBLIC_URL` pour les URL publiques, `VEILLE_IMPORT_TOKEN` pour T5. Ne pas dériver l’origine publique d’un en-tête non fiable. Dépendances serveur séparées du collecteur ; ajouter le SDK via `requirements-model.txt` et ne pas lire le `.env` du projet dans le serveur.
- [ ] Vert : relancer le module, attendu `OK`, y compris login après reset et logout avec CSRF valide.
- [ ] Commit des quatre fichiers : `feat: add private server login and account commands`.

### Task 2 — Données privées : axes, listes et réglages

**Fichiers :** `server_store.py`, `veille_server.py`, `tests/test_server_spaces.py`.

**Interfaces produites :** `save_axis(owner_id: int, name: str, context: str, questions: list[str], *, axis_id: int | None = None, expected_version: int | None = None) -> dict` ; `axes(owner_id: int) -> list[dict]` ; `delete_axis(owner_id: int, axis_id: int, expected_version: int) -> None`. Une entrée d’axe a `id`, `name`, `version_id`, `version_number`, `context`, `questions`, `versions` (entrées `id`, `version_number`, `context`, `questions`). Écritures de l’espace courant : `POST /api/axes` avec `{name, context, questions, axis_id?, expected_version?}`, `POST /api/delete-axis` avec `{axis_id, expected_version}`, `POST /api/lists` et `POST /api/settings` avec leurs corps actuels. `GET /api/data` fournit `axes`, `articles`, `lists`, `area_rubric`, `area_weights`, `min_context`, `min_confidence` ; chaque article contient `list_ids` privés. Les identifiants étrangers ou inexistants renvoient le même `404`, les révisions périmées `409`.

- [ ] Écrire les tests de données et de routes :
  ```python
  assert alice_axis['id'] != bob_axis['id']      # tous deux nommés « Crypto »
  assert alice_list['list_id'] != bob_list['list_id']  # tous deux « À lire »
  assert alice_data['articles'][0]['arxiv_id'] == bob_data['articles'][0]['arxiv_id']
  assert bob_data['articles'][0]['list_ids'] == [bob_list['list_id']]
  assert [a['id'] for a in bob_data['axes']] == [bob_axis['id']]
  assert bob_update_alice_axis.status_code == bob_delete_alice_axis.status_code == 404
  assert bob_edit_alice_list.status_code == 404
  assert save_stale_revision.status_code == 409
  assert len(updated_axis['versions']) == 2
  assert bob_data['area_weights'] == [0, 10, 50, 100]
  ```
- [ ] Rouge : `python -m unittest tests.test_server_spaces -v` échoue sur les routes absentes.
- [ ] Ajouter tables privées `axes`, `axis_versions`, `account_lists`, `account_list_items`, `account_settings` et contraintes/unicités par compte. Les axes ont un ID stable ; les versions gardent contexte et questions, validés non vides. Enregistrer et comparer la version attendue dans la même transaction. Conserver les tables historiques pour les commandes locales et la migration ; le nouveau serveur ne s’en sert pas pour autoriser ou afficher des données.
- [ ] Brancher routes et `GET /api/data` ; reprendre les opérations de liste actuelles, mais avec portée du compte dans chaque requête. Refuser les écritures sans CSRF et les tentatives de révision ou d’accès hors compte.
- [ ] Vert : `python -m unittest tests.test_server_auth tests.test_server_spaces -v` → `OK`.
- [ ] Commit des trois fichiers : `feat: persist account-owned axes, lists and settings`.

### Task 3 — Évaluations unitaires par axe

**Fichiers :** `axis_evaluations.py`, `server_store.py`, `veille_server.py`, `tests/test_axis_evaluations.py`.

**Interfaces produites :** `AxisEvaluationService(db: Path)` avec `prepare(owner_id: int, ids: list[str], axis_ids: list[int], force: bool) -> dict`, `start(owner_id: int, review_id: str) -> dict`, `status(owner_id: int) -> dict`. `prepare` renvoie `{review_id, papers: [{arxiv_id, title}], axes: [{id, name, version_id, version_number}], force}` ; `POST /api/review` reçoit `{ids, axis_ids, force}`, `POST /api/run` reçoit `{review_id}`. `GET /api/data` ajoute `job`, `model_error`, et pour chaque article `evaluations` (objet indexé par ID d’axe), `history`. Chaque évaluation contient `axis_id`, `version_id`, `version_number`, `outdated`, `score`, `upper`, `uncertainty`, `confidence`, `context`, `probabilities`, `raw_score`, `model`, `input_tokens`, `evaluated_at`.

- [ ] Écrire un test sur deux comptes avec faux SDK et horloge simulée :
  ```python
  assert foreign_axis_response.status_code == 404
  assert bob_run_alice_review.status_code == 404
  assert alice_run_own_review.status_code == 200  # le refus ne consomme rien
  assert busy_alice_job['status'] == 'running' and bob_job['status'] == 'idle'
  assert sdk_called_axis_ids == [crypto_id]
  assert saved_optics_after == saved_optics_before
  assert reused_previous['outdated'] is True and calls_for_reuse == 0
  assert expired_review.status_code == 404  # après 600 s
  ```
- [ ] Rouge : `python -m unittest tests.test_axis_evaluations -v` échoue faute de service.
- [ ] Persister les résultats par `(arxiv_id, axis_version_id)` et enregistrer les métadonnées par appel, non par axe. Réutiliser la rubrique et `domain_scoring.metric`, pas `aggregate`. Priorité à un résultat complet courant, sinon au dernier résultat complet historique. Pour chaque article, grouper en un appel uniquement les axes demandés qui restent à noter ; stocker chaque article fini dans une transaction. Ne pas dupliquer les tokens dans le compteur par appel.
- [ ] Intégrer le service dans la fabrique ; capturer le contexte exact de chaque version dans la confirmation, la rendre à usage unique et liée au propriétaire ; refuser la suppression d’un axe référencé par un travail actif et invalider ses confirmations non exécutées. Le verrou d’exécution reste global ; seul l’initiateur voit son état. La consultation fonctionne sans clé TypeSafe.
- [ ] Vert : `python -m unittest tests.test_axis_evaluations tests.test_server_spaces -v` → `OK` avec SDK simulé.
- [ ] Commit des quatre fichiers : `feat: evaluate and display independent axis results`.

### Task 4 — Interface par axes (remplace Person)

**Fichiers :** `web/index.html`, `web/app.js`, `web/profile-editor.js` (renommer en `web/axis-editor.js`), `web/style.css`, `veille_server.py`, `veille_ui.py`, `tests/test_filters.js`.

**Interfaces :** consomme le JSON T2/T3. Ajouter dans `web/app.js` `columnsForAxes(axes, activeIds)` et `buildReview(ids, activeIds, force)` ; les IDs envoyés sont des nombres. Les détails et l’éditeur utilisent les versions d’axe ; l’API conserve les IDs et non les noms comme clés. L’HTML et les assets gardent les bibliothèques de rendu vendues avec le dépôt.

- [ ] Étendre `tests/test_filters.js` (harness Node actuel) avec résultats/getters de rendu et filtres :
  ```javascript
  assert.deepEqual(columnsForAxes([crypto, optics], new Set([crypto.id])), [crypto]);
  assert.deepEqual(buildReview(['1706.03762'], new Set([crypto.id]), false),
    {ids: ['1706.03762'], axis_ids: [crypto.id], force: false});
  assert.deepEqual(sortedByCrypto.map(a => a.arxiv_id), [highestCrypto, lowestCrypto, missingCrypto]);
  assert.equal(visibleAxisCellsForUnratedPaper[0], '—');
  assert.equal(runDisabledWithoutAxes, true);
  assert.equal(emptyAxesCatalogue.length, 3);
  ```
  Les trois articles du tri ont des notes inversées sur l’autre axe. Adapter les scénarios existants « au moins un » et « tous » aux IDs d’axe, en gardant les cas notes absentes/zéro et en vérifiant que les axes masqués sont ignorés.
- [ ] Rouge : `node tests/test_filters.js` échoue sur les nouveaux identifiants/colonnes.
- [ ] Remplacer le menu et l’éditeur Person par un éditeur d’axe (nom, contexte, questions, historique). Relier sélecteur, colonnes, tri explicite, détails, sélection et confirmation aux mêmes axes actifs ; préférer un tri par date si l’axe du tri est masqué. Afficher la version antérieure et ne jamais réintroduire un score agrégé. Conserver rendu Markdown/LaTeX, listes et filtres catalogue.
- [ ] Servir ces assets et initialiser le CSRF depuis la session de T1 ; remplacer l’entrée web locale de `veille_ui.py` par la fabrique Flask et documenter le lancement local dans `--help`. Ne pas exposer l’ancien handler sans contrôle d’accès.
- [ ] Vert : `node tests/test_filters.js` et `python -m unittest discover -s tests -t .` → code 0 ; ouvrir une session locale à deux axes et vérifier l’affichage/confirmation après désactivation d’un axe.
- [ ] Commit des fichiers listés : `feat: replace Person with selectable research axes`.

### Task 5 — Import HTTP/UTCP et envoi depuis le collecteur

**Fichiers :** `catalog_import.py`, `push_articles.py`, `scrape_scirate.py` (`build_parser`, `main`), `veille_server.py`, `requirements-utcp-test.txt`, `tests/test_catalog_import.py`, `tests/test_push_articles.py`, `README.md`.

**Interfaces produites :** `MAX_ARTICLES = 100`, `MAX_BODY_BYTES = 1_048_576`, `import_articles(db: Path, articles: list[dict]) -> dict[str, int]` → `{inserted, existing}` (IDs canoniques uniques ; répéter un ID dans le lot rejette le lot). `push_export(path: Path, server_url: str, token: str) -> dict[str, int]`. `GET /utcp` public sur le VPN, `POST /api/import/articles` exclusivement via le Bearer. `./collect.sh --push-url URL` envoie l’export produit ; `python push_articles.py --server URL --input FICHIER` renvoie un export existant. Les deux lisent `VEILLE_IMPORT_TOKEN` depuis l’environnement.

- [ ] Tests HTTP + client UTCP de référence sur vrai port local, et client collecteur sur serveur simulé :
  ```python
  assert manual_tool_names == ['import_articles'] and actual_token not in manual_text
  assert first_call == {'inserted': 1, 'existing': 0}
  assert replay == {'inserted': 0, 'existing': 1}  # suffixe v2 au lieu de v1
  assert catalogue_after_invalid_batch == catalogue_before_invalid_batch
  assert same_instant_different_offset['scites'] == 7  # tentative avec 99
  assert updated_with_newer_observation['scites'] == 8
  assert session_only_import.status_code == 401 and bearer_only_private_data.status_code == 401
  assert oversized_request.status_code == 413
  assert sent_batch_sizes == [100, 1]
  assert failed_push.returncode != 0 and export_after == export_before
  ```
- [ ] Rouge : `python -m unittest tests.test_catalog_import tests.test_push_articles -v` échoue sur l’import absent.
- [ ] Implémenter validation et transaction catalogue ; réutiliser la normalisation arXiv, préserver titre/abstract initiaux, comparer les Scites convertis en UTC strictement (`>`). Ne pas chaîner les méthodes historiques `add_articles` et `save_scites` puisqu’elles committent séparément. Refuser les objets invalides, bornes ou relevés incomplets avant toute mutation. Retourner `400` pour lot invalide, `401` pour Bearer absent/invalide, `413` pour corps trop grand. Appliquer la borne avant le décodage JSON.
- [ ] Servir le manuel depuis `VEILLE_PUBLIC_URL`, avec `tool_call_template` HTTP, `http_method: POST`, auth `api_key` avec `api_key: "Bearer $VEILLE_IMPORT_TOKEN"`, `var_name: Authorization`, `location: header`. Inputs : objet contenant `articles` ; vérifier l’encodage exact avec `utcp==1.2.0`, `utcp-http==1.1.15` installés uniquement pour le test, selon leur documentation officielle. Le test doit enregistrer le manuel par HTTP et appeler le vrai endpoint avec `UtcpClient.call_tool`, pas simuler le plugin. Documenter les tailles, les exemples et les retours.
- [ ] Implémenter l’envoi : projeter les champs catalogue, grouper selon le nombre **et** les octets JSON UTF-8 réellement transmis, délai réseau fini, pas de suivi de redirection avec le secret. Relier `--push-url` après le remplacement réussi de l’export. Signaler les erreurs sans détruire le fichier ; les lots acceptés restent acquis et le renvoi est sûr.
- [ ] Vert : installer `requirements-utcp-test.txt`, relancer les deux tests et `python -m unittest tests.test_scrape_scirate -v` → `OK` sans SciRate réel ni TypeSafe.
- [ ] Commit des fichiers listés : `feat: publish import_articles through HTTP and UTCP`.

### Task 6 — Migration hors ligne des données historiques

**Fichiers :** `migrate_legacy.py`, `server_store.py`, `tests/test_migrate_legacy.py`, `README.md`.

**Interfaces :** `migrate_legacy(source: Path, dest: Path, ownership: Mapping[str, Mapping[str, str]]) -> dict[str, Any]` ; `python migrate_legacy.py --source COPIE --dest DEST --mapping ATTRIBUTIONS.json`. Mapping : `{"profiles":{"ancien_nom":"alice"},"lists":{"17":"bob"}}`, clés de listes = IDs historiques sous forme de chaînes. Comptes précréés, destination sans catalogue ni espaces personnels ; un nouvel essai après succès est refusé avec un message clair.

- [ ] Test avec une base historique temporaire :
  ```python
  assert sha256(source.read_bytes()).digest() == original_digest
  assert report['skipped_aggregate_scores'] == 1
  assert report['skipped_unmatched_domains'] == 1  # même lettre, autre contexte
  assert report['unassigned_profiles'] == ['secret']
  assert alice_axes[0]['name'] == 'Alice-A'
  assert matching_score['score'] == 50 and matching_score['input_tokens'] == 123
  assert bob_list_names == ['À lire'] and alice_list_names == []
  assert snapshot_after_bad_mapping == snapshot_before_bad_mapping
  ```
- [ ] Rouge : `python -m unittest tests.test_migrate_legacy -v` échoue faute de commande.
- [ ] Lire un instantané de la source sans muter le fichier fourni ; contrôler le mapping avant d’écrire. Importer articles, relevés, listes et axes dans une transaction de destination. Pour un score historique par domaine, comparer le contexte et les questions ordonnées au contenu des axes créés dans **ce même ancien profil**, jamais à la lettre seule. Importer si une correspondance unique ; rapporter le reste, conserver le lien aux métadonnées d’inférence disponibles et ne pas relancer le modèle. En cas de doublon pour le couple cible, garder le score au relevé d’évaluation le plus récent.
- [ ] Vert : relancer le module → `OK` ; vérifier aussi que la base source n’a pas changé et que rien de non attribué n’apparaît via `/api/data`.
- [ ] Commit des quatre fichiers : `feat: migrate legacy catalogue and attributed research axes`.

### Task 7 — Conteneur Podman et recette VPN

**Fichiers :** `Dockerfile`, `.dockerignore`, `compose.yaml`, `scripts/smoke-server.sh`, `README.md`.

**Interfaces :** service Compose `web` ; SQLite `/data/articles.sqlite3`, volume `veille-data`, port interne `8765`, hôte `127.0.0.1` par défaut, surcharge `VEILLE_BIND_IP` vers l’adresse VPN. Gunicorn `--workers 1 --threads 4` ; Python 3.12 slim, utilisateur non privilégié, liste d’inclusion explicite des fichiers serveur. Commandes Flask de T1 exécutables via `docker compose run --rm web flask --app veille_server …`.

- [ ] Écrire une recette automatisée qui utilise des noms de conteneur et un volume dédiés au test ; créer un compte de test, importer le même article deux fois, vérifier le login et recréer le conteneur Podman, sans supprimer le volume. Assertions shell :
  ```bash
  test "$default_bind" = 127.0.0.1
  test "$first_counts" = '1 0'
  test "$replay_counts" = '0 1'
  test "$visible_id_after_recreate" = '1706.03762'
  ```
  Faire échouer la recette si l’image a un navigateur, une base préemballée ou un `.env` ; aucune clé TypeSafe dans l’environnement de test.
- [ ] Rouge avec Podman : `bash scripts/smoke-server.sh` échoue car l’image ne peut pas être construite sans le fichier de build.
- [ ] Créer l’image et Compose. Exclure les données, les environnements, les caches et les secrets du contexte. Rendre l’URL publique et les secrets de session et d’import explicites en exploitation ; monter uniquement les chemins d’entrée nécessaires pour les commandes de migration, source et mapping en lecture seule. Documenter démarrage, comptes, sauvegarde/restauration SQLite, reprise historique, port lié à l’IP du VPN ou reverse proxy VPN-only, et cookie `Secure` avec HTTPS. Ne jamais suggérer une publication sur `0.0.0.0` côté hôte.
- [ ] Vert : `bash scripts/smoke-server.sh`, `python -m unittest discover -s tests -t .`, `node tests/test_filters.js` → code 0. Exécuter la recette avec `podman build` et `podman run`, et un volume de test dédié. Compose reste optionnel : `podman compose` nécessite un fournisseur absent du poste actuel. Compléter la recette d’acceptation avec deux comptes/axes et un SDK simulé comme dans T2–T4.
- [ ] Commit des cinq fichiers : `feat: deploy the private server with Docker Compose`.
