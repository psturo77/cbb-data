#!/usr/bin/env bash
# The "CBB daily data" build (moved here from the workflow on Dec 5 2026 so its output can go to a log file instead of the
# public Action log - model numbers must not appear there). Same commands as before.
# usage: daily_build.sh HOOPR_MBB_DIR DASH_DIR LOG_DIR      (run from the repo root, model files already opened by vault.sh)
set -e
H="$1"; D="$2"; LG="$3"; mkdir -p "$D" "$LG"
BK="$LG/backup"; mkdir -p "$BK"; cp paper.csv forecast_log.csv "$BK/" 2>/dev/null || true   # model files are no longer tracked in git, so keep copies to roll back to
G0=$(wc -l < games.csv); L0=$(wc -l < lines.csv); T0=$(python3 -c "import json;print(json.load(open('meta.json')).get('data_through',''))")
python3 pipeline/espn_schedule.py "$H" 14 28 2>"$LG/espn_schedule.txt" || { cat "$LG/espn_schedule.txt" >&2; exit 1; }; cat "$LG/espn_schedule.txt" >&2
python3 pipeline/lines.py "$H" . || git checkout -- lines.csv
python3 pipeline/bpi.py "$H" . || true
python3 pipeline/hasla.py . || true
python3 pipeline/process.py "$H" .
python3 pipeline/check.py . "$G0" "$L0" "$T0"
python3 pipeline/dashboard.py "$H" . "$D"
python3 pipeline/upcoming.py "$H" "$D/board_espn.json" || echo "upcoming.py failed - paper trading skipped"
if [ -f "$D/board_espn.json" ]; then python3 pipeline/paper.py "$H" . "$D" || { echo "paper.py failed - paper.csv rolled back"; cp "$BK/paper.csv" . 2>/dev/null || true; }; fi
python3 pipeline/forecast.py "$H" . "$D" || { echo "forecast.py failed - forecast scorecard not updated"; cp "$BK/forecast_log.csv" . 2>/dev/null || true; git checkout -- bpi_games.csv 2>/dev/null || true; rm -f "$D/board_forecast.json"; }
python3 pipeline/export_model.py "$D" steam/teammap.json . 3
cp pipeline/boardmath.py steam/boardmath.py
# the board's own files, so the Claude daily task only has to write them (published to branch board-data)
python3 pipeline/players.py "$H" . "$D/board_players.json" 2>"$LG/players.txt" || rm -f "$D/board_players.json"; cat "$LG/players.txt" >&2
python3 pipeline/props_proj.py "$H" "$D/board_props.json" 2>"$LG/props_proj.txt" || rm -f "$D/board_props.json"; cat "$LG/props_proj.txt" >&2
python3 pipeline/grade_inputs.py "$H" "$D/mbb"
python3 pipeline/board_summary.py . "$D" "$LG" "$L0"
echo "daily build ok"
