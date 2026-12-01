# Veille SciRate + arXiv

SciRate sélectionne les articles ayant au moins α Scites. L’API arXiv fournit
les métadonnées ; SQLite conserve les articles et les évaluations par personne.
L’interface locale permet de choisir les articles, lancer Jev et consulter les résultats.

## Installation

```bash
./install.sh
# Sur une machine Linux neuve, installer aussi Chromium et Xvfb :
./install.sh --system-deps
# Moteur Playwright facultatif :
./install.sh --playwright
./install.sh --help
```

Le script installe uv s'il manque, crée `.venv` avec Python 3.12 si nécessaire,
installe les deux fichiers requirements, vérifie les dépendances et prépare un
navigateur. Un environnement `.venv` existant est réutilisé. Sous Linux, Xvfb est
requis par la collecte SeleniumBase ; `--system-deps` installe les paquets via
apt-get, dnf ou pacman (avec sudo si nécessaire). Les paquets système peuvent
nécessiter un accès administrateur. Un navigateur déjà installé est réutilisé,
sinon Chrome for Testing est téléchargé par SeleniumBase. L'option Playwright
installe aussi son propre Chromium. Sur une distribution non basée sur apt,
ses éventuelles bibliothèques système doivent être installées séparément.

Les lanceurs choisissent `VEILLE_PYTHON` si défini, puis `.venv/`, l'ancien
`.venv-seleniumbase/`, ou `python3`. Ils fonctionnent depuis tout répertoire ;
les chemins relatifs passés en argument sont résolus depuis le projet.
Le script crée `.env` depuis `.env.example` uniquement s'il n'existe pas.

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

## Envoyer les articles au serveur privé

Le collecteur conserve son cache et son export local. Définir `VEILLE_IMPORT_TOKEN` dans l’environnement, puis choisir l’un des deux modes :

```bash
./collect.sh --push-url https://veille.exemple-vpn
.venv/bin/python push_articles.py --server https://veille.exemple-vpn --input articles.json
```

Le second mode ne relance pas le navigateur. En cas d’échec l’export n’est pas altéré ; les lots déjà acceptés restent enregistrés et un nouvel envoi ne crée pas de doublons. Chaque lot `POST /api/import/articles` (`Authorization: Bearer …`) contient `{"articles":[…]}`, 100 articles et 1 Mio au maximum. La réponse `{"inserted":1,"existing":0}` compte les IDs arXiv canoniques uniques ; répéter un ID canonique dans le même lot est invalide. Les métadonnées initiales restent intactes et seuls les relevés de Scites strictement plus récents remplacent les précédents. L’import ne lance aucune évaluation.

Le manuel `GET /utcp` publie `import_articles` seul, sans clé intégrée. Avec `utcp==1.2.0` et `utcp-http==1.1.15`, enregistrer le manuel sous `veille`, fournir `veille_VEILLE_IMPORT_TOKEN` côté client, puis appeler `veille.import_articles` avec `{"body":{"articles":[…]}}`. Le plugin HTTP officiel exige HTTPS hors loopback : pour les agents sur le VPN, configurer `VEILLE_PUBLIC_URL` sur l’origine HTTPS du proxy privé. L’envoi direct depuis le collecteur n’utilise pas ce plugin.

## Reprendre une base existante sans la modifier

1. Arrêter la collecte le temps de faire une sauvegarde cohérente. Par exemple, avec le client SQLite : `sqlite3 articles.sqlite3 '.backup sauvegarde-veille.sqlite3'`. Conserver cette copie et le fichier d’origine.
2. Créer les comptes avec la commande locale `create-account` sur une **nouvelle** base serveur, encore vide. Créer un fichier `attributions.json` comme `{"profiles":{"ancien_nom":"alice"},"lists":{"17":"bob"}}`. Pour retrouver les IDs de liste, consulter `SELECT id, name FROM paper_lists` sur la copie.
3. Lancer `python migrate_legacy.py --source sauvegarde-veille.sqlite3 --dest veille-server.sqlite3 --mapping attributions.json`. La source est ouverte en lecture seule et doit être distincte de la destination. Ne pas importer les articles par HTTP avant cette migration : elle refuse une destination déjà remplie.

La migration reprend le catalogue et les Scites, puis les axes et listes attribués. Elle récupère les anciennes notes par axe uniquement lorsque le contexte et les questions identifient l’axe sans ambiguïté. Les notes purement agrégées et les données non attribuées restent dans la sauvegarde, hors du serveur. Le rapport les signale ; aucune inférence n’est déclenchée.

## Lancer l’interface

```bash
./ui.sh --help
./ui.sh
./ui.sh --port 8767
```

Ouvrir <http://127.0.0.1:8765> ou le port choisi. Arrêt avec Ctrl+C.
`--db` permet de choisir une autre base SQLite.

Les profils sont enregistrés dans **SQLite**, avec toutes leurs versions. En haut
le panneau **Research profiles** permet de choisir une personne ou de la créer,
puis de modifier ses domaines et ses questions dans des champs séparés. Les
lettres et numéros sont automatiques. **Save profile** enregistre une version
sans appeler le modèle. **Saved versions** permet de relire les versions précédentes.

Le contenu enregistré est du Markdown, sous cette forme :

```markdown
# A
Description du domaine A, avec ses hypothèses et son contexte.

## 1
Première question ouverte.

## 2
Deuxième question ouverte.

# B
Description du domaine B.

## 1
Première question du domaine B.
```

Les descriptions et questions destinées au modèle sont à écrire en anglais.
Markdown et LaTeX sont acceptés dans les champs. Le programme valide le format.
Créer les profils dans l’interface ou importer un fichier avec `article_store.py register-project --project fichier.md`. L'éditeur propose aussi **Download Markdown**.

L'interface est en anglais. Choisir les personnes, filtrer les papiers puis les
sélectionner. **Review evaluation** prépare les descriptions exactes et
**Confirm and send** déclenche les appels. La revue expire après dix minutes.
**Recalculate** demande une évaluation avec les profils courants. Sans cette
option, les évaluations complètes déjà présentes sont réutilisées, y compris
celles associées à une ancienne version du profil.

Un appel contient un seul titre et abstract, partagés entre toutes les questions
pour les personnes sélectionnées : un Score et un Noul de contexte par domaine.
Les résultats sont enregistrés après chaque article terminé. Les tokens d'entrée
réels sont conservés par appel et affichés après la réponse, sans estimation.

## Lire les scores

Pour chaque domaine, Jev évalue quatre niveaux : absence de lien, domaine partagé,
lien avec au moins une question, résultat répondant directement à au moins une
question. Une réponse directe peut être partielle, une borne, un contre-exemple
ou une impossibilité. La distribution sur ces niveaux est `p₀ … p₃`.

```text
weights = [0, 10, 50, 100]
score_area = Σ pᵢ × weights[i]
score_paper_person = max(score_area)
s1 = p₁ + p₂ + p₃
s2 = p₂ + p₃
s3 = p₃
score_area = 10*s1 + 40*s2 + 50*s3
```

Les probabilités sont normalisées pour le calcul afin de tolérer de petits
écarts d'arrondi (0,005 par niveau). Les probabilités brutes et le score brut
Jev sur 0–3 restent conservés. Le tableau affiche le maximum sur 100 ; **Details**
affiche tous les domaines, les niveaux, les probabilités, la confiance et le contexte.
La dispersion est calculée sur les poids `[0,10,50,100]`. Celle du domaine gagnant
n'est pas une distribution jointe du maximum ni un intervalle de confiance calibré.

Modifier un profil conserve toutes les évaluations. La version courante est
privilégiée si elle possède déjà une note ; sinon la dernière évaluation de la
personne reste affichée avec **Previous profile version vN**. Un clic sur la
version dans Details ouvre le profil exact utilisé. Les versions précédentes
sont aussi accessibles dans l'éditeur. Les filtres portent sur les notes affichées,
y compris les anciennes : changer de profil ne fait pas disparaître les scores.

Une empreinte inclut le profil, la question, les critères, les poids et la règle
d'agrégation. La spécification de calcul et le texte des profils sont conservés
en SQLite. Changer la formulation d'une question ou les poids ne réutilise pas
silencieusement la même identité de version. Aucune édition ne lance d'inférence.

Les filtres permettent de combiner personnes, score minimum/maximum, Scites,
lettre A/B/C, date, catégorie, texte et présence d'une note. **Any person** exige
qu'au moins une personne satisfasse la plage ; **Every person** l'exige de toutes.
Les tris par score utilisent respectivement le maximum et le minimum des personnes.
Les données manquantes sont placées en dernier. Un relevé Scite inconnu ne satisfait
pas un minimum de zéro. Le filtre **Mean + uncertainty** utilise la borne haute
du domaine gagnant pour chaque personne.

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
domain_scoring.py        Échelle par domaine, pondération et version de calcul
research_profiles.py     Validation et format Markdown des profils
score_metrics.py         Lecture des anciennes échelles
veille_ui.py / web/      Serveur local et interface
scripts/                Choix de l’environnement Python
tests/                 Tests locaux sans API payante
tools/                 Diagnostic SeleniumBase
```

`articles.sqlite3` est la base persistante, ignorée par Git. Elle contient :

- `articles` : ID arXiv primaire, date, auteurs, titre, abstract, catégories ;
- `profiles` : personne et version active ;
- `project_versions` : nom de personne, numéro et contenu intégral de chaque version ;
- `scoring_specs` : questions, critères, poids et agrégation versionnés ;
- `evaluations` : maximum, détails par domaine, confiance, contexte et distribution par
  article/version, avec date de calcul et référence de l’appel ;
- `model_requests` : modèle et tokens d’entrée réels par appel sauvegardé ;
- Les anciennes bases peuvent encore contenir `profile_settings`, table historique inutilisée.

Les détails sont conservés avec leur version de calcul. Une relance pour la même version
remplace l’évaluation précédente ; l’historique conserve les versions de description,
pas chaque relance. Les anciennes évaluations restent présentes ; leurs données
manquantes restent `NULL`. Le registre des appels réussis ne remplace pas la
facturation du fournisseur, notamment en cas de réponse perdue ou d’erreur.

Outils complémentaires :

```bash
# Import idempotent d’un ancien export
.venv-seleniumbase/bin/python article_store.py import-json articles.json
# Exporter les évaluations d’un profil
.venv-seleniumbase/bin/python article_store.py export --project mon-profil.md --output notes.json
# Exporter les articles à évaluer ou à compléter
.venv-seleniumbase/bin/python article_store.py pending --project mon-profil.md --output pending.json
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
