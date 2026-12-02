# Importer des articles via MCP

Le projet compagnon `veille_arxiv-collecteur` peut collecter puis envoyer des articles, ou renvoyer un export JSON sans ouvrir de navigateur. Aucun appel à un modèle n’est nécessaire. Un autre client MCP peut aussi appeler l’outil d’import directement.

## Connecter un client

| Paramètre | Valeur |
| --- | --- |
| Transport | Streamable HTTP |
| URL | `http://127.0.0.1:8765/mcp` en local, ou l’origine [du déploiement VPN](deploiement.md) suivie de `/mcp` |
| Authentification | En-tête `Authorization: Bearer <jeton>` sur chaque requête, découverte comprise |
| Outil | `import_articles` |

Le jeton est la valeur de `VEILLE_IMPORT_TOKEN` côté serveur. Il permet uniquement l’import : il ne donne accès ni aux comptes, ni aux listes privées, ni aux évaluations. Le serveur ne propose pas OAuth ; le client doit accepter un en-tête Bearer personnalisé. Certains clients exigent HTTPS même sur un VPN.

Si vous utilisez `veille_arxiv-collecteur`, donnez-lui **l’origine sans `/mcp`** et fournissez le jeton dans la variable d’environnement `VEILLE_IMPORT_TOKEN`.

## Format d’un lot

Arguments de `import_articles` :

```json
{
  "articles": [
    {
      "arxiv_id": "1706.03762",
      "date": "2017-06-12",
      "title": "Exemple d’article",
      "abstract": "Résumé de l’article.",
      "authors": ["A. Exemple"],
      "categories": ["quant-ph"]
    }
  ]
}
```

Les champs `scites` (entier positif ou nul) et `scites_fetched_at` (date et heure ISO 8601 avec fuseau) sont facultatifs. Fournissez les deux pour enregistrer une observation SciRate.

- Un lot contient de 1 à 100 articles et au plus 1 Mio d’arguments JSON compacts en UTF-8. Le corps HTTP complet est limité à 2 Mio.
- Les suffixes de version arXiv (`v1`, `v2`, etc.) sont normalisés. Un même identifiant ne doit pas figurer deux fois dans un lot, même si les versions diffèrent. Si le lot est invalide, aucun de ses articles n’est importé.
- Le résultat structuré est par exemple `{"inserted":1,"existing":0}`. Renvoyer le même lot ne crée pas de doublons. Les métadonnées initiales restent intactes ; seuls les relevés Scites strictement plus récents remplacent les précédents.
