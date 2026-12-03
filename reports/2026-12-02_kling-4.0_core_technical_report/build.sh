#!/bin/bash
# PDF of the Kling 4.0 core technical report: data, statistics, figures and tables, then xelatex + bibtex.
# data/ (from server_collect.py and server_tasks.py on the evaluation machine) is not in git; paper_data.json is.
set -e
cd "$(dirname "$0")"
PY=${PY:-python3}
[ -f data/paper_raw.json.gz ] && [ -f data/kling_tasks.json ] && $PY collect.py .
$PY analysis.py . >/dev/null && $PY make_figures.py . >/dev/null && $PY make_tables.py . >/dev/null
if command -v drawio >/dev/null; then drawio -x -f pdf --crop -o figures/fig2_pipeline.pdf figures/fig2_pipeline.drawio >/dev/null; fi
xelatex -interaction=nonstopmode main.tex >/dev/null || true
bibtex main >/dev/null
xelatex -interaction=nonstopmode main.tex >/dev/null || true
xelatex -interaction=nonstopmode main.tex >/dev/null
grep -E "^!|Missing character|undefined" main.log | sort -u | head -20 || true
echo "$(pwd)/main.pdf"
