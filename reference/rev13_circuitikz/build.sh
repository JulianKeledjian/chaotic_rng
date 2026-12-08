#!/usr/bin/env bash
# Build the revision-13 analogue schematics: PDF, SVG and PNG per sheet plus a
# combined PDF. Runs inside the texbuild:local image (see Dockerfile.tex).
#   ./build.sh               # all sheets
#   ./build.sh 02_strongarm_fs   # one sheet
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${TEX_IMAGE:-texbuild:local}"
SHEETS=("$@")
if [[ ${#SHEETS[@]} -eq 0 ]]; then
  mapfile -t SHEETS < <(cd "$HERE" && ls 0*.tex | sed 's/\.tex$//')
  ALL=1
fi
sel=()
[[ "$(cat /sys/fs/selinux/enforce 2>/dev/null || echo 0)" == "1" ]] && sel=(--security-opt label=disable)

docker run --rm "${sel[@]}" -u "$(id -u):$(id -g)" -v "$HERE:/d" -w /d --entrypoint bash "$IMAGE" -c '
  set -e
  mkdir -p pdf svg png .build
  for s in "$@"; do
    pdflatex -interaction=nonstopmode -halt-on-error -output-directory=.build "$s.tex" >.build/$s.stdout \
      || { tail -40 .build/$s.log; exit 1; }
    cp .build/$s.pdf pdf/
    pdf2svg pdf/$s.pdf svg/$s.svg
    pdftocairo -png -singlefile -r 110 pdf/$s.pdf png/$s
    grep -E "Overfull|Warning" .build/$s.log | grep -v "Font shape" || true
  done
' _ "${SHEETS[@]}"

if [[ -n "${ALL:-}" ]]; then
  docker run --rm "${sel[@]}" -u "$(id -u):$(id -g)" -v "$HERE:/d" -w /d --entrypoint bash "$IMAGE" \
    -c 'pdfunite $(ls pdf/0*.pdf) chaotic_rng_analog_rev13.pdf'
fi
echo "built: ${SHEETS[*]}"
# drawing-convention check (1 mm grid, 1 pt / 2.5 pt strokes)
( cd "$HERE" && python3 check_grid.py $(printf 'svg/%s.svg ' "${SHEETS[@]}") ) || echo "grid/stroke check: violations (see above)"
