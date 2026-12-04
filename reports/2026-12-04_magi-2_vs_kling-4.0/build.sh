#!/bin/bash
# PDF of the MAGI-2 vs Kling 4.0 (Claude judge) short report: statistics, figures, tables, then xelatex.
# claude_verdicts.json comes from server_finish.py on the evaluation machine (item verdicts only, no reasons).
set -e
cd "$(dirname "$0")"
PY=${PY:-python3}
$PY analysis.py . >/dev/null && $PY make_report.py . >/dev/null
xelatex -interaction=nonstopmode main.tex >/dev/null || true
xelatex -interaction=nonstopmode main.tex >/dev/null
grep -E "^!|Missing character|undefined" main.log | sort -u | head -20 || true
echo "$(pwd)/main.pdf"
