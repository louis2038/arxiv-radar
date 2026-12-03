#!/usr/bin/env bash
set -euo pipefail

# Utiliser les sources voisines, quel que soit le répertoire de lancement.
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
revision=$(git rev-parse --verify HEAD)
image="localhost/arxiv-radar:${revision}"

podman build -t "$image" .
printf 'Image=%s\n' "$image"
