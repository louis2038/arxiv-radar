# Essai Louis : deux axes de pertinence

Test réalisé le 2 novembre 2026, sans modification de l'interface ou de la base de production.

## Protocole

Les cinq articles les mieux notés pour la version actuelle de `prompts/louis.md`
ont été sélectionnés dans SQLite en lecture seule. Leur ancienne note, leur abstract
et le profil original sont figés dans `manifest.json`.

Le profil `louis.md` de ce dossier conserve le contenu original, renomme ses
sections, numérote les questions et ajoute une section de tâches méthodologiques
dérivée de ces mêmes questions. Il n'ajoute pas de nouvelle orientation scientifique.

Une requête par article, avec six questions :

1. Ancienne échelle et ancien profil : contrôle de la variation entre inférences.
2. Ancienne échelle et profil restructuré : contrôle de l'effet du profil.
3. Pertinence directe, sur quatre niveaux.
4. Utilité méthodologique, sur quatre niveaux.
5. Suffisance du contexte pour la pertinence directe.
6. Suffisance du contexte pour l'utilité méthodologique.

Modèle fixé : `jev-1.14.0`, identique à celui des cinq notes historiques.
Les attentes brutes de l'API sont ramenées sur 100 : multiplication par 25 pour
l'ancienne échelle, par 100/3 pour les deux nouvelles. Il ne s'agit pas de
probabilités d'utilité réelle ni de mesures directement équivalentes.

## Fichiers

- `manifest.json` : protocole, questions exactes, profils et sélection figés ; empreinte de l'expérience.
- `<arxiv_id>.json` : réponse brute de chaque appel avec sa date et l'empreinte de l'expérience.
- `comparison.json` : scores, confiances, contextes et distributions dérivées.
- `comparison.md` : tableaux comparatifs et abstracts.
- `analysis.fr.md` : interprétation du premier test.

Les réponses sont écrites avant le calcul des statistiques. Une reprise réutilise
les fichiers existants sans réémettre les appels déjà réussis. Aucun retry API
automatique n'est activé. Les tokens réels sont conservés par requête.

## Reproduire

Depuis la racine du dépôt, préparer un nouvel essai sans appeler l'API :

```bash
.venv-seleniumbase/bin/python tools/compare_prompts.py prepare \
  --candidate experiments/louis-multiscore-v1/louis.md \
  --output experiments/louis-multiscore-v2 --limit 5 --model jev-1.14.0
```

Lancer l'inférence (consomme l'API), ou reprendre un essai partiel :

```bash
.venv-seleniumbase/bin/python tools/compare_prompts.py run \
  --output experiments/louis-multiscore-v2
```

Régénérer le rapport de cet essai sans appel API :

```bash
.venv-seleniumbase/bin/python tools/compare_prompts.py report \
  --output experiments/louis-multiscore-v1
```

Modifier le fichier candidat après préparation ne change pas le profil figé
dans le manifeste. Utiliser un nouveau dossier pour un nouveau profil ou de
nouvelles questions.
