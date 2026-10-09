# Veille SciRate + arXiv

SciRate sélectionne les articles ayant au moins α Scites. L’API arXiv fournit
les métadonnées ; SQLite conserve les articles et les évaluations par personne.
L’interface locale permet de choisir les articles, lancer Jev et consulter les résultats.

## Installation

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-model.txt
```

Les lanceurs choisissent `VEILLE_PYTHON` si défini, puis `.venv-seleniumbase/`,
`.venv/`, ou `python3`. L’environnement `.venv-seleniumbase/` est déjà installé
sur cette machine. Ils fonctionnent depuis tout répertoire ; les chemins relatifs
passés en argument sont résolus depuis le projet.

Copier `.env.example` vers `.env` si ce fichier n’existe pas, puis renseigner
`TYPESAFE_API_KEY` localement. Le fichier est ignoré par Git. Les variables du
shell sont prioritaires. Relancer l’interface après une modification de la clé.
`TYPESAFE_DEFAULT_MODEL` permet de choisir le modèle ; sinon le SDK utilise son défaut.

## Collecter les articles

```bash
./collect.sh --help
./collect.sh
./collect.sh --categories quant-ph cs.CR --range 7 --alpha 3
./collect.sh --manual-only --add 1706.03762
```

Défauts du lanceur : `quant-ph`, α = 3, `range=7`, liste manuelle
`articles_manuels.txt`, base `articles.sqlite3`, export `articles.json`.
Les scripts Bash ne font que sélectionner Python et préremplir les options ;
Python gère les arguments et `--help`. Les options fournies ensuite remplacent
les valeurs préremplies. Utiliser `--range 5`, avec les deux tirets, et non `range 5`.

Pour lancer directement le programme avec ses propres défauts (α = 1, aucune
liste manuelle automatique) :

```bash
.venv-seleniumbase/bin/python scrape_scirate.py --range 5 --alpha 5 --categories quant-ph
.venv-seleniumbase/bin/python veille_ui.py --port 8765
```

- `--range 1` : articles du jour selon SciRate ; `--range 2` : deux jours, etc.
- `--categories quant-ph cs.CR` : alternative aux catégories positionnelles.
- `--add ID_OU_URL...` : ajouts manuels indépendants des filtres SciRate.
- `--manual-file FICHIER` : un ID ou URL par ligne, lignes vides et commentaires `#` ignorés.
- `--db FICHIER` et `--output FICHIER` : choisir la base et l’export JSON.
- `--project PERSONNE.md` : joindre les scores de ce profil à l’export, sans appel au modèle.

Le nombre de Scites et l’instant du relevé (`scites_fetched_at`, UTC) sont
sauvegardés en SQLite et dans le JSON. Une nouvelle collecte actualise ces deux
valeurs pour les articles retrouvés, sans rappeler arXiv pour les articles en cache.
Le tableau affiche par exemple `12 - B-4d` :
12 Scites, relevés quand le papier avait 7 jours, il y a 4 jours (`d` = days).
C correspond à moins de 3 jours au relevé, B de 3 à 9 jours et A à partir de 10 jours.
A masque le délai (`12 - A`). La lettre reste celle de l’âge **au relevé** :
un vieux relevé C ne devient pas A sans actualisation. Ces classes sont une
heuristique, pas une garantie de stabilité. Le survol donne la date et l’heure
exactes. Les anciennes données sans relevé horodaté affichent `—` jusqu’à une
nouvelle collecte. Aucun nombre de Scites n’est inventé pour les ajouts manuels.

La collecte s’arrête dans chaque catégorie dès que les Scites passent sous α.
Les identifiants déjà en base réutilisent les métadonnées ; seuls les nouveaux
articles nécessitent un appel arXiv. Une version arXiv `v1`, `v2`, etc. conserve
le même identifiant. Les métadonnées en cache ne sont pas actualisées à chaque révision.

Le JSON contient la **sélection de cette collecte** ; la base conserve tous les
articles collectés au fil du temps. Le message de fin précise les insertions,
les articles réutilisés et le chemin de la base. Les échecs ne remplacent pas
le précédent JSON ; des écritures SQLite déjà validées peuvent rester enregistrées.

SeleniumBase utilise Brave/Chrome/Chromium et un profil persistant. Si le serveur
Linux n’a pas d’écran X11 disponible, il peut utiliser xvfb. Aucun clic sur une
vérification humaine n’est automatisé. `--help` décrit les options de navigateur,
les délais, les autres moteurs et la connexion CDP.

## Lancer l’interface

```bash
./ui.sh --help
./ui.sh
./ui.sh --port 8767
```

Ouvrir <http://127.0.0.1:8765> ou le port choisi. Arrêt avec Ctrl+C.
`--db` et `--prompts` permettent de choisir d’autres chemins.

Les profils sont des fichiers anglais dans `prompts/`, nommés par personne,
par exemple `louis.md`. Markdown et formules LaTeX sont envoyés comme texte.
Modifier une description crée une nouvelle version ; les anciens résultats
restent consultables. `test.md` est un exemple fictif à adapter.

L’interface est en anglais. Cocher les personnes, filtrer par date, catégorie,
texte ou score, puis sélectionner les articles. La sélection reste conservée
quand les filtres changent, y compris entre pages. **Review evaluation** prépare
la sélection ; **Confirm and send** déclenche les appels. La revue expire après
dix minutes et fige les descriptions. **Recalculate** refait les résultats déjà
complets ; sinon seuls les couples manquants ou incomplets sont évalués.

Un appel contient un article, avec une question Score et une question Noul par
personne. Les résultats sont enregistrés après chaque article terminé. Aucun
compteur de tokens ni coût estimé n’est affiché : les tokens d’entrée réels
renvoyés par l’API sont conservés par appel, pas par personne.

## Lire les scores

Le [Score TypeSafe](https://docs.typesafe.ai/primitives/score) retourne une
position entre 0 et 4 sur cinq niveaux descriptifs, ainsi qu’une distribution
de probabilités `p₀ … p₄`. Les résultats bruts, le modèle, les tokens, la confiance
et le contexte sont consultables dans **Details**.

Le score affiché est calculé sur toute cette distribution :

```text
mean = Σ pᵢ × (25 × i)
spread = √[Σ pᵢ × (25 × i − mean)²]
lower = max(0, mean − spread)
upper = min(100, mean + spread)
```

Les petits écarts de somme dus à l’arrondi des probabilités sont tolérés
(jusqu’à 0,005 par niveau). Le calcul utilise `pᵢ / Σ pᵢ` pour normaliser la
distribution ; les probabilités brutes restent enregistrées sans modification.

Affichage : `mean ± spread`, sur 100. Les valeurs sont calculées en pleine
précision ; l’arrondi ne sert qu’à l’affichage. Il s’agit d’une moyenne et d’un
écart-type de la distribution du modèle, **pas d’un intervalle de confiance
calibré sur la pertinence réelle**. Une distribution bimodale reste visible dans
Details. Sans distribution sauvegardée, l’incertitude reste inconnue.

La [confiance TypeSafe](https://docs.typesafe.ai/confidence) résume cette même
distribution ; elle n’est pas une probabilité que la note soit correcte. On ne
la multiplie donc pas arbitrairement par la note. `context` est une question
indépendante : la probabilité que le titre, l’abstract et le profil soient assez
précis pour évaluer la proximité scientifique. Un faible contexte n’indique pas
un sujet hors domaine.

Tous les articles sont regroupés dans un tableau avec un panneau de filtres :
- Personnes : champ de recherche avec suggestions, ajout par Entrée ou Add, retrait par ×.
- Score minimum/maximum inclusif, sur la moyenne ou `moyenne + incertitude`.
- « Any person » : au moins une personne sélectionnée satisfait la plage de scores.
  « Every person » : toutes doivent avoir une note dans cette plage.
- Scites minimum et lettre A/B/C (ou relevé inconnu).
- Date, catégorie, recherche textuelle et présence d’une note.
- Tri par date, titre, score, nombre de Scites ou lettre (A, B, C, inconnu).

Le tri par score utilise le maximum pour « Any person », le minimum pour
« Every person ». Les données manquantes sont placées en dernier ; un Scite
inconnu ne satisfait pas un minimum de zéro. « No score » signifie qu’aucune
personne sélectionnée n’a de note pour sa version actuelle. Les anciens seuils
par personne ne sont plus utilisés. Confiance et contexte restent dans Details.

## Listes personnelles et affichage

Cocher des articles puis **Save in list** pour créer une liste (par exemple
« Papers to read ») ou ajouter la sélection à une liste existante. Le filtre
**List** affiche ses articles et se combine avec les autres filtres. Cocher des
articles dans cette vue puis **Remove from list** les retire uniquement de cette
liste. Les articles et leurs notes restent en base ; un article peut appartenir
à plusieurs listes. La sélection conserve les articles des autres pages : le
compteur signale ceux masqués par les filtres.

Les listes et leurs membres sont sauvegardés dans `paper_lists` et
`paper_list_items` en SQLite, indépendamment des profils et de leurs versions.

Les titres et abstracts affichent le Markdown et les formules LaTeX délimitées
par `$…$`, `$$…$$`, `\(…\)` ou `\[…\]`. Le rendu est local (Marked,
DOMPurify, KaTeX et polices dans `web/vendor/`) ; aucune connexion à un CDN
n’est nécessaire. Les commandes LaTeX non prises en charge restent lisibles.
Le texte source envoyé au modèle reste inchangé.

## Données et organisation

```text
collect.sh / ui.sh       Lanceurs documentés
scrape_scirate.py        Collecte SciRate et métadonnées arXiv
article_store.py         SQLite, import/export et versions des profils
score_articles.py        Questions et appels au SDK TypeSafe
score_metrics.py         Moyenne, dispersion et bornes
veille_ui.py / web/      Serveur local et interface
prompts/                Descriptions de recherche
scripts/                Choix de l’environnement Python
tests/                 Tests locaux sans API payante
tools/                 Diagnostic SeleniumBase
artifacts/             Anciens rapports et captures de diagnostic
```

`articles.sqlite3` est la base persistante, ignorée par Git. Elle contient :

- `articles` : ID arXiv primaire, date, auteurs, titre, abstract, catégories ;
- `project_versions` : nom de personne et contenu de chaque version ;
- `evaluations` : score normalisé, confiance, contexte et distribution par
  article/version, avec date de calcul et référence de l’appel ;
- `model_requests` : modèle et tokens d’entrée réels par appel sauvegardé ;
- `profile_settings` : anciens seuils conservés, désormais inutilisés.

Les bornes sont recalculées depuis les réponses sauvegardées : changer leur
formule ne nécessite pas de rappeler le modèle. Une relance pour la même version
remplace l’évaluation précédente ; l’historique conserve les versions de description,
pas chaque relance. Les anciennes évaluations restent présentes ; leurs données
manquantes restent `NULL`. Le registre des appels réussis ne remplace pas la
facturation du fournisseur, notamment en cas de réponse perdue ou d’erreur.

Outils complémentaires :

```bash
# Import idempotent d’un ancien export
.venv-seleniumbase/bin/python article_store.py import-json articles.json
# Exporter les évaluations d’un profil
.venv-seleniumbase/bin/python article_store.py export --project prompts/test.md --output notes.json
# Exporter les articles à évaluer ou à compléter
.venv-seleniumbase/bin/python article_store.py pending --project prompts/test.md --output pending.json
# Évaluer des IDs déjà en base ; --force pour relancer
.venv-seleniumbase/bin/python score_articles.py --persons test --ids 1706.03762
```

## Vérifications

```bash
.venv-seleniumbase/bin/python -m unittest discover -s tests -t .
.venv-seleniumbase/bin/python tools/probe_seleniumbase.py
```

Les tests utilisent des bases temporaires et des réponses simulées du SDK, sans
consommation de crédits. Le diagnostic de navigateur effectue un véritable accès
SciRate et écrit dans `artifacts/seleniumbase-test-results/`.
