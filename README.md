# Veille arXiv — serveur

Un catalogue arXiv partagé pour une équipe, avec un espace privé par compte. Chacun définit ses axes de recherche, filtre les articles et organise ses lectures en listes. Les évaluations, facultatives, restent propres à chaque axe et à chaque compte.

Le serveur héberge l’interface web et le **catalogue de référence** : une base SQLite stockée dans le volume Podman `veille-data`. Le projet compagnon `veille_arxiv-collecteur` tourne sur un autre poste et envoie les articles via MCP. Le catalogue reste accessible quand le collecteur est hors ligne.

## Démarrer en local

Prérequis : [Podman](https://podman.io/) sans privilèges root et `openssl`. Exécutez les commandes depuis ce dépôt :

```bash
podman build -t localhost/veille-arxiv:local .
podman volume create veille-data

VEILLE_ENV_FILE="$HOME/.config/veille-arxiv/server.env"
install -d -m 700 "$(dirname "$VEILLE_ENV_FILE")"
(umask 077; cp -n .env.example "$VEILLE_ENV_FILE")
chmod 600 "$VEILLE_ENV_FILE"
```

Dans `server.env`, renseignez `VEILLE_SESSION_SECRET` et `VEILLE_IMPORT_TOKEN` avec **deux valeurs différentes** générées par `openssl rand -hex 32`. Le jeton d’import peut rester vide si vous ne souhaitez pas ouvrir l’accès MCP. Aucune clé TypeSafe n’est nécessaire pour démarrer.

```bash
podman run --rm -it --env-file "$VEILLE_ENV_FILE" -v veille-data:/data \
  localhost/veille-arxiv:local flask --app veille_server create-account alice

podman run -d --name veille-arxiv --env-file "$VEILLE_ENV_FILE" \
  -v veille-data:/data -p 127.0.0.1:8765:8765 localhost/veille-arxiv:local
```

Ouvrez **<http://127.0.0.1:8765>** et connectez-vous. Le catalogue démarre vide : envoyez des articles avec le collecteur ou avec un [client MCP](docs/import-mcp.md).

## Comptes et administration

Les utilisateurs connectés peuvent changer leur mot de passe sur `/change_password` en saisissant l’ancien. Ils doivent ensuite se reconnecter ; les autres sessions du même compte sont invalidées. En cas d’oubli, l’administrateur peut utiliser `flask --app veille_server reset-password NOM` dans le conteneur.

Pour activer `/admin`, ouvrez un terminal privé et lancez `podman exec -it veille-arxiv flask --app veille_server set-admin-password`. Le navigateur demande ensuite l’identifiant `admin` et le mot de passe dans sa boîte de dialogue native. Utilisez HTTPS hors loopback ou tunnel WireGuard ; sur un poste partagé, fermez la fenêtre privée en fin d’administration. Le [guide d’administration](docs/administration.md) détaille la délégation et la suppression de comptes.

## Guides

- [Déployer sur un VPN](docs/deploiement.md) — WireGuard, HTTPS et configuration.
- [Importer des articles via MCP](docs/import-mcp.md) — connexion, format et limites.
- [Utiliser le catalogue](docs/utilisation.md) — axes, évaluations et listes privées.
- [Administrer le serveur](docs/administration.md) — comptes, sauvegarde et restauration.

## Tests

Dans un environnement virtuel Python 3.12 :

```bash
python -m pip install -r requirements-server.txt
python -m unittest discover -s tests -t .
node tests/test_filters.js
PYTHON="$(command -v python)" bash scripts/smoke-server.sh
```

Le dernier test utilise Podman et `curl`. Il crée son propre volume, vérifie l’import MCP et la persistance du catalogue, puis nettoie ses ressources. Aucun navigateur, collecteur ni crédit TypeSafe n’est nécessaire.

## Licence

Le code et la documentation du projet sont sous [licence MIT](LICENSE). Les bibliothèques incluses conservent leurs [licences respectives](web/vendor/README.md).
