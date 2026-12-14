#!/bin/bash
# PDF of the MAGI-2 vs Kling 4.0 three-evaluator report: statistics, figures, tables, then xelatex + bibtex.
# paper_data.json comes from server_collect.py on the evaluation machine (pair ids and scores only).
set -e
cd "$(dirname "$0")"
PY=${PY:-python3}
$PY analysis.py . >/dev/null && $PY make_figures.py . >/dev/null && $PY make_tables.py . >/dev/null
if command -v drawio >/dev/null; then drawio -x -f pdf --crop -o figures/fig2_pipeline.pdf figures/fig2_pipeline.drawio >/dev/null 2>&1; fi
xelatex -interaction=nonstopmode main.tex >/dev/null || true
bibtex main >/dev/null || true
xelatex -interaction=nonstopmode main.tex >/dev/null || true
xelatex -interaction=nonstopmode main.tex >/dev/null
grep -E "^!|Missing character|undefined" main.log | sort -u | head -20 || true
echo "$(pwd)/main.pdf"
