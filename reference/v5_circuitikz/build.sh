#!/bin/sh
set -eu
cd "$(dirname "$0")"
for f in 01_complete_analog 02_latch_detail 03_hybrid_trim_detail 04_bias_references single_latch_dfe_s5; do
    pdflatex -interaction=nonstopmode -halt-on-error "$f.tex"
done
