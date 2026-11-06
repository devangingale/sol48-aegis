#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${AEGIS_ROOT:-D:/NASA - P11}"
OUT="$ROOT/out"
DEST="$APP_DIR/data/engine"
mkdir -p "$DEST"
link() {
  local src="$1" name="$2" dst="$DEST/$2"
  if [[ ! -e "$src" ]]; then echo "Missing engine output: $src" >&2; exit 1; fi
  rm -rf -- "$dst"
  ln -s -- "$src" "$dst"
  echo "Linked $name -> $src"
}
link "$OUT/sites.json" sites.json
link "$OUT/web/terrain" terrain
link "$OUT/web/zones/jezero" jezero
link "$OUT/web/zones/gale" gale
link "$OUT/web/ml" ml
link "$OUT/expert_likeness.json" expert_likeness.json
link "$OUT/conditions.json" conditions.json
