# Utiliser le catalogue

Le catalogue d’articles est partagé. Vos axes, vos notes, vos listes et vos préférences d’affichage sont privés.

## Filtrer et organiser ses lectures

Utilisez les filtres pour réduire le catalogue, puis cochez les articles qui vous intéressent. Cliquez sur **Save in list** pour les ajouter à une liste privée. Le filtre **List** affiche le contenu d’une liste ; **Remove from list** en retire les articles sans les supprimer du catalogue.

Un *Scite* est un vote sur SciRate. La lettre affichée à côté du compteur indique l’âge de l’article au moment du relevé : **C** (0–2 jours), **B** (3–9 jours), **A** (10 jours ou plus). Un tiret indique qu’aucun relevé horodaté n’est disponible.

## Évaluer les articles par axe

Les évaluations sont facultatives. L’administrateur doit [configurer TypeSafe](deploiement.md#configuration) pour les activer ; elles utilisent les crédits de la clé serveur.

1. Dans **Research axes**, créez un axe avec un nom, un contexte et au moins une question. Le contexte et les questions acceptent Markdown et LaTeX.
2. Dans **Active axes**, cochez les axes à afficher. Le tableau montre une note par axe actif ; un tiret indique une note manquante. Pour trier par note, sélectionnez un axe de tri.
3. Cochez les articles à évaluer, puis cliquez sur **Review evaluation**. Vérifiez la sélection, puis cliquez sur **Confirm and send**. Le modèle reçoit le titre, le résumé et les axes confirmés.
4. Par défaut, les notes complètes déjà disponibles sont réutilisées. Une note issue d’une ancienne version de l’axe est signalée. Pour relancer une évaluation, cochez **Recalculate** avant de confirmer.

Chaque axe a sa note sur 100 : il n’y a pas de note globale qui combine les axes. Masquer un axe conserve ses notes.
