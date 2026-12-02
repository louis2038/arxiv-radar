# Veille SciRate + arXiv

Un catalogue arXiv commun et des espaces privés : chaque compte possède ses axes de recherche (contexte et questions), ses évaluations, ses listes et ses réglages d’affichage. La collecte SciRate/arXiv tourne séparément, sur la machine qui dispose d’un navigateur. Le serveur ne contient ni navigateur ni collecteur.

## Déployer sur le VPN avec Podman

Le déploiement de référence utilise Podman rootless ; Compose n’est pas requis. Depuis le dépôt :

```bash
podman build -t localhost/veille-arxiv:local .
podman volume create veille-data
```

Créer un fichier d’environnement **hors du dépôt**, lisible uniquement par l’exploitant (`chmod 600`). Exemple :

```dotenv
VEILLE_SESSION_SECRET=<secret-de-session-long-et-aleatoire>
VEILLE_IMPORT_TOKEN=<autre-secret-long-et-aleatoire>
VEILLE_PUBLIC_URL=http://127.0.0.1:8765
VEILLE_SECURE_COOKIE=0
# TYPESAFE_API_KEY=...
# TYPESAFE_DEFAULT_MODEL=...
```

Générer deux valeurs différentes, par exemple avec `openssl rand -hex 32`. Ne pas réutiliser la clé d’import comme mot de passe ou secret de session. Sans clé TypeSafe, le catalogue, les comptes et les listes fonctionnent encore ; seule l’évaluation est désactivée. Les utilisateurs qui évaluent des articles consomment les crédits de la clé serveur.

```bash
VEILLE_ENV_FILE="$HOME/.config/veille-arxiv/server.env"
export VEILLE_BIND_IP=127.0.0.1

# Créer le premier compte. Le mot de passe est demandé sans être affiché.
podman run --rm -it --env-file "$VEILLE_ENV_FILE" -v veille-data:/data \
  localhost/veille-arxiv:local flask --app veille_server create-account alice

podman run -d --name veille-arxiv --env-file "$VEILLE_ENV_FILE" \
  -v veille-data:/data -p "${VEILLE_BIND_IP}:8765:8765" \
  localhost/veille-arxiv:local
```

Par défaut, le port hôte écoute **uniquement sur la boucle locale**. Pour un accès direct, remplacer `VEILLE_BIND_IP` par l’adresse attribuée au serveur **sur le VPN** et mettre l’origine correspondante dans `VEILLE_PUBLIC_URL`. Vérifier le pare-feu, les routes et l’absence de transfert de port public. Ne pas publier sur toutes les interfaces. L’accès direct en HTTP convient à la consultation via le tunnel et à l’envoi HTTP du collecteur ; pour le client UTCP de référence hors loopback, utiliser HTTPS.

Avec un proxy HTTPS sur le même hôte, laisser le conteneur publié sur `127.0.0.1`, rendre le proxy accessible **uniquement via le VPN**, mettre son origine HTTPS dans `VEILLE_PUBLIC_URL` et activer `VEILLE_SECURE_COOKIE=1`. Utiliser un certificat approuvé par les clients. Le site et ses API doivent être servis à la racine de l’origine. Ne pas ouvrir un port public pour la validation de ce certificat.

- Pour ajouter un compte ou réinitialiser son mot de passe, relancer la commande d’administration ci-dessus avec `create-account` ou `reset-password`. Une réinitialisation invalide les sessions existantes du compte.
- `podman logs veille-arxiv` affiche les journaux. Sauvegarder le volume avant toute mise à jour. Pour remplacer le conteneur, conserver le même volume `veille-data` ; supprimer le conteneur ne nécessite pas de supprimer le volume. Une évaluation en cours est interrompue au redémarrage, mais les résultats déjà enregistrés restent disponibles.
- Si un fournisseur Compose est installé, `VEILLE_ENV_FILE="$VEILLE_ENV_FILE" podman compose up -d --build` est une alternative au `podman run` (ne pas lancer les deux à la fois). `compose.yaml` reprend la même adresse de liaison et le volume `veille-data`.

## Utiliser les axes et les listes

1. Connectez-vous et créez un axe dans **Research axes**, avec un nom, un contexte et au moins une question. Markdown et LaTeX sont acceptés.
2. Activez les axes souhaités dans **Active axes**, puis cochez les articles. La table affiche une colonne par axe actif et `—` pour une note absente. Pour le tri par score, choisissez l’axe à utiliser. Les filtres de score portent sur au moins un ou sur tous les axes actifs.
3. **Review evaluation** vous montre les articles et les versions d’axe qui seront évalués ; **Confirm and send** déclenche l’envoi. Le modèle ne voit que les axes confirmés. Masquer un axe ne supprime pas ses notes. **Recalculate** force une nouvelle évaluation ; sinon les notes complètes déjà enregistrées sont réutilisées, y compris les résultats d’une version antérieure, signalés comme tels.
4. **Save in list** enregistre votre sélection dans une liste privée. Le filtre **List** s’applique sans modifier le catalogue. **Remove from list** retire l’article de la liste, jamais de la base commune.

Un appel TypeSafe peut regrouper plusieurs axes d’un même article, mais les notes ne sont pas agrégées. Chaque axe reçoit un score sur 100 issu des probabilités des quatre niveaux de pertinence, avec les poids d’affichage ajustables. Les détails montrent les probabilités, la confiance et le contexte séparément. Un compte ne peut pas lire les axes, l’historique ou les listes des autres comptes.

## Collecter et envoyer des articles

Sur le poste de collecte uniquement : `./install.sh` prépare Python et le navigateur ; sous Linux, `./install.sh --system-deps` propose aussi l’installation des paquets système. `./collect.sh --help` indique les moteurs et filtres. Exemples :

```bash
./collect.sh --range 7 --alpha 3 --categories quant-ph cs.CR
./collect.sh --manual-only --add 1706.03762
```

Le collecteur conserve son cache SQLite et son export JSON local. Pour pousser l’export, configurer `VEILLE_IMPORT_TOKEN` dans le shell du collecteur (la clé du serveur, jamais la clé TypeSafe) :

```bash
./collect.sh --push-url https://veille.exemple-vpn
.venv/bin/python push_articles.py --server https://veille.exemple-vpn --input articles.json
```

La seconde commande n’ouvre pas le navigateur. Ces commandes utilisent désormais MCP : pour les essayer avant la bascule de l’image, lancer `python -m uvicorn veille_asgi:create_asgi_app --factory --host 127.0.0.1 --port 8765` avec un environnement serveur de test et utiliser l’origine `http://127.0.0.1:8765`. Un échec conserve l’export ; les lots acceptés restent enregistrés et réenvoyer ne crée pas de doublons. `POST /api/import/articles` (`Authorization: Bearer …`) reçoit `{"articles":[…]}`, 100 articles et 1 Mio par lot au maximum. La réponse `{"inserted":1,"existing":0}` compte les IDs arXiv canoniques uniques ; répéter un ID canonique dans le même lot est invalide. Les métadonnées initiales restent intactes et seuls les relevés de Scites strictement plus récents remplacent les précédents. L’import ne lance aucune évaluation.

`GET /utcp` publie `import_articles` seul, sans clé intégrée. Avec `utcp==1.2.0` et `utcp-http==1.1.15`, enregistrer le manuel sous `veille`, fournir `veille_VEILLE_IMPORT_TOKEN` côté client, puis appeler `veille.import_articles` avec `{"body":{"articles":[…]}}`. Le plugin HTTP officiel exige HTTPS hors loopback ; l’envoi direct depuis le collecteur n’utilise pas ce plugin.

## Reprendre une base existante sans la modifier

1. Faire une sauvegarde cohérente, par exemple `sqlite3 articles.sqlite3 '.backup sauvegarde-veille.sqlite3'`. Conserver cette copie et le fichier d’origine. Ne jamais monter ni ouvrir le fichier historique en écriture depuis le conteneur.
2. Dans un environnement Python 3.12 avec `requirements-server.txt`, choisir une **nouvelle** base, par exemple `veille-server.sqlite3`. Créer les comptes de destination :

   ```bash
   export VEILLE_DB="$PWD/veille-server.sqlite3"
   export VEILLE_SESSION_SECRET="$(openssl rand -hex 32)"  # suffisant pour la commande locale
   flask --app veille_server create-account alice
   ```

3. Créer un fichier `attributions.json` comme `{"profiles":{"ancien_nom":"alice"},"lists":{"17":"alice"}}`. Pour retrouver les IDs de liste, consulter `SELECT id, name FROM paper_lists` sur la copie.
4. Lancer `python migrate_legacy.py --source sauvegarde-veille.sqlite3 --dest "$VEILLE_DB" --mapping attributions.json`. La source est ouverte en lecture seule et doit être distincte de la destination. Le serveur refuse de démarrer directement sur une base historique. Ne pas importer les articles par HTTP avant la migration : la commande refuse une destination déjà remplie.
5. Vérifier le rapport, fermer la base migrée, puis utiliser la procédure ci-dessous pour la charger dans **un volume neuf**. Les comptes ont déjà été créés dans cette base ; ne pas relancer l’initialisation des comptes avant le chargement.

La migration reprend le catalogue et les Scites, puis les axes et listes attribués. Les anciennes notes par axe sont reprises seulement lorsque le contexte et les questions identifient l’axe sans ambiguïté. Les notes purement agrégées et les données non attribuées restent dans la sauvegarde, hors du serveur. Aucune inférence n’est déclenchée.

## Sauvegarder et restaurer le volume serveur

Faire un instantané SQLite cohérent, même si le serveur tourne, avec la méthode `backup` :

```bash
umask 077
podman exec veille-arxiv python -c 'import sqlite3; s = sqlite3.connect("file:/data/articles.sqlite3?mode=ro", uri=True); d = sqlite3.connect("/tmp/veille-backup.sqlite3"); s.backup(d); d.close(); s.close()'
podman cp veille-arxiv:/tmp/veille-backup.sqlite3 ./veille-backup.sqlite3
```

Pour restaurer, utiliser d’abord un volume **distinct** et une copie de la sauvegarde (ou de la base migrée) :

```bash
podman volume create veille-restauration
podman run --rm -i -v veille-restauration:/data localhost/veille-arxiv:local \
  python -c 'import shutil, sys; f = open("/data/articles.sqlite3", "xb"); shutil.copyfileobj(sys.stdin.buffer, f); f.close()' \
  < veille-backup.sqlite3
```

Le mode `xb` refuse d’écraser une base. Pour vérifier ou mettre en service la restauration, démarrer le conteneur avec `-v veille-restauration:/data` à la place du volume initial. Conserver l’ancien volume jusqu’à validation.

## Développement et tests

```bash
python -m pip install -r requirements.txt -r requirements-server.txt -r requirements-utcp-test.txt
python -m unittest discover -s tests -t .
node tests/test_filters.js
bash scripts/smoke-server.sh
```

La recette Podman construit une image, utilise un volume temporaire distinct et vérifie la connexion, l’import, le renvoi sans doublon et la persistance après recréation du conteneur. Les tests ne consomment pas de crédits TypeSafe. `python veille_ui.py --help` décrit le lancement local sur la boucle locale ; utiliser une base distincte du catalogue historique.
