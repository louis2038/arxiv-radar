# Première comparaison : Louis, 2 novembre 2026

Les cinq requêtes ont abouti sur `jev-1.14.0`, pour 52 132 tokens d'entrée
rapportés par l'API. Les données de production n'ont pas été modifiées.

## Résultats sur 100

| Article | Ancienne note | Ancienne question relancée | Ancienne question, profil restructuré | Pertinence directe | Méthodes |
|---|---:|---:|---:|---:|---:|
| Grothendieck Game — 2610.06755 | 92,75 | 93,75 | 92,00 | 93,67 | 72,67 |
| Quasilinear Resources — 2609.38060 | 83,25 | 83,75 | 82,75 | 89,67 | 75,00 |
| Classical Leash — 2610.31775 | 79,00 | 78,50 | 74,00 | 73,67 | 79,67 |
| Operational Characterization — 2610.03694 | 72,75 | 73,50 | 68,25 | 65,67 | 60,33 |
| Right Entanglement — 2610.06512 | 70,00 | 69,00 | 67,25 | 75,67 | 66,67 |

## Ce que montre cet essai

La relance de l'ancienne question avec l'ancien profil reste proche des scores
sauvegardés : écart absolu de 0,5 à 1 point. Dans cet essai, les différences
observées avec les nouvelles questions dépassent donc souvent cette variation.
Cela n'établit pas une borne générale sur la variabilité du modèle.

Le profil restructuré, évalué avec l'ancienne question, abaisse toutes les notes
de 1 à 5,25 points par rapport au contrôle relancé. La reformulation du profil
a donc elle-même un effet : tout changement ne doit pas être attribué aux axes.

Les nouvelles échelles séparent des usages : Grothendieck Game reste premier
en pertinence directe, mais Classical Leash devient premier pour les méthodes.
Right Entanglement passe devant Classical Leash sur l'axe direct. L'abstract
de Right Entanglement annonce un mécanisme algébrique de self-testing et des
contraintes sélectionnant une structure d'intrication, ce qui rend ce classement
plausible au regard des questions du profil. Cette lecture est une interprétation
humaine des abstracts, pas une explication textuelle produite par Jev.

Operational Characterization reçoit les deux notes les plus basses du groupe.
Son abstract traite d'une certification de la théorie quantique via des
corrélations et la téléportation itérée ; le transfert aux tâches précises du
profil est moins explicite dans les informations fournies.

## Incertitude et information manquante

| Article | Confiance directe | Contexte direct | Confiance méthodes | Contexte méthodes |
|---|---:|---:|---:|---:|
| Grothendieck Game | 0,82 | 0,76 | 0,76 | 0,51 |
| Quasilinear Resources | 0,70 | 0,87 | 0,73 | 0,63 |
| Classical Leash | 0,41 | 0,77 | 0,50 | 0,56 |
| Operational Characterization | 0,61 | 0,68 | 0,71 | 0,42 |
| Right Entanglement | 0,54 | 0,83 | 0,83 | 0,72 |

Quatre contextes méthodologiques sur cinq sont sous 0,7, seuil de lecture
illustratif et non calibré pour cette nouvelle question. Les scores méthodes
indiquent des pistes ; ils ne suffisent pas à confirmer l'applicabilité sans lire
les hypothèses et les méthodes dans le texte complet. La confiance du Score
et la suffisance du contexte sont deux sorties distinctes : elles peuvent diverger.

## Limites et suite proposée

Cet échantillon a été choisi sur les meilleures anciennes notes : il ne mesure
ni les faux positifs de la veille, ni les articles utiles manqués. Un seul passage
par article ne mesure pas non plus la stabilité des nouvelles notes. Le profil
cite explicitement Quasilinear Resources ; ce papier n'est donc pas un exemple
indépendant du contenu du profil.

La prochaine comparaison utile serait un petit lot mixte annoté par Louis :
articles directement pertinents, outils utiles dans un autre domaine, papiers
voisins mais inutiles, et papiers clairement hors sujet. Il faudrait recueillir
les jugements humains avant d'ajuster les questions sur ce lot. Ce test ne suffit
pas à affirmer que le nouveau prompt est plus précis, mais montre l'intérêt
pratique de garder deux axes et deux indicateurs de contexte.
