#!/usr/bin/env bash
# Idempotent: create the skill venv, install deps, fetch WordNet data.
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
[ -x "$DIR/.venv/bin/pip" ] || python3 -m venv --clear "$DIR/.venv"  # missing or broken
"$DIR/.venv/bin/pip" install -q --disable-pip-version-check -r "$DIR/requirements.txt"
"$DIR/.venv/bin/python" -c "import nltk; nltk.download('wordnet', download_dir='$DIR/.nltk_data', quiet=True)"
command -v ffmpeg >/dev/null || echo "warning: ffmpeg not found (needed for audio): brew install ffmpeg"
echo "anki-cards ready"
