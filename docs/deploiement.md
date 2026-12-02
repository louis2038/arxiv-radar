# Déployer le serveur sur un VPN

Commencez par le [démarrage local](../README.md#démarrer-en-local), puis choisissez comment les membres du VPN accèdent au service. **Ne publiez pas le port de l’application sur Internet.** Podman écoute sur `127.0.0.1` dans la commande de démarrage ; Compose n’est pas nécessaire.

## HTTP sur WireGuard

Si WireGuard termine sur l’hôte Podman, le conteneur peut écouter sur l’adresse WireGuard de l’hôte. Par exemple, pour `10.0.0.1` :

1. Dans `server.env`, indiquez `VEILLE_PUBLIC_URL=http://10.0.0.1:8765` et `VEILLE_SECURE_COOKIE=0`.
2. Dans `podman run`, remplacez `-p 127.0.0.1:8765:8765` par `-p 10.0.0.1:8765:8765`.
3. Autorisez `8765/tcp` uniquement via l’interface WireGuard. N’ouvrez ni ne redirigez ce port depuis l’interface publique.

Utilisez ensuite `http://10.0.0.1:8765` pour l’interface et `http://10.0.0.1:8765/mcp` pour les clients MCP. Les mots de passe et les jetons ne sont pas chiffrés par HTTP lui-même : utilisez cette configuration uniquement à l’intérieur du tunnel ou sur un trajet de confiance équivalent.

## HTTPS derrière un proxy

Laissez Podman sur `127.0.0.1`. Rendez le proxy HTTPS accessible uniquement via le VPN et utilisez un certificat reconnu par les clients. Dans `server.env`, indiquez l’origine HTTPS exacte vue par les clients, par exemple `VEILLE_PUBLIC_URL=https://veille.example.net`, et définissez `VEILLE_SECURE_COOKIE=1`.

Servez l’interface à la racine et transmettez `/mcp` sans redirection. Préservez `Authorization`, `Accept` et les en-têtes MCP. Pour `Host`, conservez l’autorité déclarée dans `VEILLE_PUBLIC_URL` ou utilisez celle du serveur loopback. Si le client envoie `Origin`, cet en-tête doit correspondre à `VEILLE_PUBLIC_URL`.

## Configuration

| Variable | Rôle |
| --- | --- |
| `VEILLE_SESSION_SECRET` | Obligatoire. Signe les sessions web ; conservez-le entre les redémarrages. |
| `VEILLE_IMPORT_TOKEN` | Facultatif. Jeton dédié à l’[import MCP](import-mcp.md). Vide, l’accès MCP est fermé. |
| `VEILLE_PUBLIC_URL` | Origine utilisée par les clients (schéma, adresse et, si nécessaire, port, sans chemin). |
| `VEILLE_SECURE_COOKIE` | `1` pour HTTPS, `0` pour HTTP à l’intérieur du VPN. |
| `TYPESAFE_API_KEY` | Facultatif. Active les évaluations avec TypeSafe pour les comptes du serveur. |
| `TYPESAFE_DEFAULT_MODEL` | Facultatif. Définit le modèle par défaut du SDK TypeSafe. |

Le volume `veille-data` est monté sur `/data` ; il contient `articles.sqlite3`. Conservez ce volume lorsque vous recréez le conteneur. Voir [sauvegarde et restauration](administration.md#sauvegarder-le-catalogue).

## Compose (facultatif)

Avec un fournisseur Compose installé, `compose.yaml` offre une alternative à `podman run`. Ne lancez pas les deux en même temps. Le fichier d’environnement doit être désigné par un chemin absolu :

```bash
VEILLE_ENV_FILE="$HOME/.config/veille-arxiv/server.env" podman compose up -d --build
```

Compose utilise le même volume `veille-data`. `VEILLE_BIND_IP` et `VEILLE_HOST_PORT` permettent de changer l’adresse et le port côté hôte (par défaut `127.0.0.1` et `8765`). Ces deux variables s’appliquent à l’invocation Compose, pas au fichier `server.env` du conteneur.
