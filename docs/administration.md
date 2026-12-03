# Administrer le serveur

## Gérer les comptes

Il n’y a pas d’inscription publique. Pour activer l’écran d’administration sur un serveur déjà en fonctionnement, exécutez en terminal privé :

```bash
podman exec -it veille-arxiv flask --app veille_server set-admin-password
```

La commande initialise ou renouvelle le mot de passe de l’identité technique `admin`, sans l’afficher. Ouvrez `/admin` : la boîte de dialogue du navigateur demande `admin` et son mot de passe. Sans provisionnement l’administration est indisponible. Gardez HTTP Basic sur le loopback ou dans un tunnel WireGuard ; utilisez HTTPS partout ailleurs. Le navigateur peut garder ces identifiants en mémoire même après la déconnexion de l’application. Sur un poste partagé, ouvrez une fenêtre privée pour administrer, puis fermez-la entièrement.

Le tableau permet de compter, créer et supprimer les comptes ainsi que d’ouvrir leur espace exactement comme eux, sauf pour le changement de mot de passe. Une délégation dure au plus 30 minutes et concerne tous les onglets de cette session de navigation : vérifiez le bandeau avant d’agir et utilisez le bouton de retour au tableau lorsque vous avez terminé. La suppression exige la ressaisie du nom et efface les données privées du compte, pas le catalogue commun ni les sauvegardes. Vérifiez une sauvegarde restaurable avant de supprimer des comptes. Une évaluation en cours dans le compte empêche sa suppression jusqu’à la fin.

Vous pouvez aussi créer un compte ordinaire en CLI, par exemple `alice` :

```bash
VEILLE_ENV_FILE="$HOME/.config/veille-arxiv/server.env"
podman run --rm -it --env-file "$VEILLE_ENV_FILE" -v veille-data:/data \
  localhost/veille-arxiv:local flask --app veille_server create-account alice
```

Un utilisateur connecté peut modifier son mot de passe sur `/change_password` avec son mot de passe actuel. En cas d’oubli, remplacez `create-account` par `reset-password` dans la commande ci-dessus. Le nouveau mot de passe est demandé sans être affiché. Un changement ou une réinitialisation invalide les sessions et délégations du compte. Continuez à utiliser `set-admin-password` pour l’identité technique.

## Sauvegarder le catalogue

Le volume `veille-data` contient le catalogue et les données de compte. Utilisez la sauvegarde SQLite en ligne pour obtenir un instantané cohérent, même si le serveur tourne :

```bash
umask 077
podman exec veille-arxiv python -c '
import sqlite3
with sqlite3.connect("file:/data/articles.sqlite3?mode=ro", uri=True) as source:
    with sqlite3.connect("/tmp/veille-backup.sqlite3") as destination:
        source.backup(destination)
'
podman cp veille-arxiv:/tmp/veille-backup.sqlite3 ./veille-backup.sqlite3
chmod 600 ./veille-backup.sqlite3
podman exec veille-arxiv rm /tmp/veille-backup.sqlite3
```

Conservez la sauvegarde à l’abri : elle contient aussi les données privées des comptes. Sauvegardez le fichier `server.env` séparément, dans un emplacement protégé.

## Restaurer dans un volume distinct

Utilisez une copie de la sauvegarde pour créer un nouveau volume :

```bash
podman volume create veille-restauration
podman run --rm -i -v veille-restauration:/data localhost/veille-arxiv:local \
  python -c 'import shutil, sys; f = open("/data/articles.sqlite3", "xb"); shutil.copyfileobj(sys.stdin.buffer, f); f.close()' \
  < veille-backup.sqlite3
```

Le mode `xb` refuse d’écraser une base. Pour vérifier la restauration, démarrez un conteneur avec `-v veille-restauration:/data`, un autre nom et un port local libre. Conservez le volume initial jusqu’à validation.

## Mettre à jour le serveur

Sauvegardez le volume, reconstruisez l’image, puis arrêtez et recréez le conteneur avec **le même volume `veille-data`** et le même fichier d’environnement. Une évaluation en cours est interrompue au redémarrage ; les notes déjà enregistrées sont conservées. Pour le diagnostic, utilisez `podman logs veille-arxiv`.

## Reprendre un catalogue local existant

Sur une machine avec Python 3.12, `sqlite3` et les dépendances de `requirements-server.txt` :

1. Créez une copie cohérente de la base locale, par exemple `sqlite3 articles.sqlite3 '.backup sauvegarde-veille.sqlite3'`. Ne montez pas la base d’origine dans le conteneur.
2. Initialisez une nouvelle base de destination et créez les comptes à qui attribuer les données privées :

   ```bash
   export VEILLE_DB="$PWD/veille-server.sqlite3"
   export VEILLE_SESSION_SECRET="$(openssl rand -hex 32)"
   flask --app veille_server create-account alice
   ```

3. Créez un fichier `attributions.json`, par exemple `{"profiles":{"ancien_nom":"alice"},"lists":{"17":"alice"}}`. Pour trouver les identifiants de liste, exécutez `SELECT id, name FROM paper_lists` sur la copie.
4. Lancez `python migrate_legacy.py --source sauvegarde-veille.sqlite3 --dest "$VEILLE_DB" --mapping attributions.json`. La source est lue sans modification ; la destination ne doit encore contenir aucun article. Vérifiez le rapport, puis chargez la base migrée dans un nouveau volume selon la procédure de [restauration](#restaurer-dans-un-volume-distinct).

La migration reprend les articles, les Scites, et les axes et listes attribués. Elle ne reporte les notes par axe que si le contexte et les questions identifient l’axe sans ambiguïté. Les scores globaux et les données sans attribution restent dans la sauvegarde. Aucun appel au modèle n’est effectué.
