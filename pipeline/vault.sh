#!/usr/bin/env bash
# Encrypted storage for model outputs (Dec 5 2026). The repo is public, and once KenPom data feeds the model every model
# output counts as KenPom-derived data, which its API terms say can't sit on a public site or database. So model outputs
# are only ever committed as one AES-256 archive (data.enc), opened with the DATA_KEY secret. Raw odds, ESPN lines,
# schedules, availability reports and the code stay in plain text.
#
# usage (DATA_KEY must be set):
#   vault.sh seal  SRC_DIR OUT_FILE      tar + encrypt everything in SRC_DIR
#   vault.sh open  IN_FILE DEST_DIR      decrypt + untar into DEST_DIR
#   vault.sh fetch BRANCH  DEST_DIR      fetch a branch of origin and unpack it into DEST_DIR: opens data.enc if the branch has
#                                        one, otherwise copies the branch's plain files (branches published before Dec 5)
#   vault.sh main-open                   open private/main.enc into the repo root (no-op if it isn't there)
#   vault.sh main-seal                   seal the model files in the repo root into private/main.enc
set -euo pipefail
[ -n "${DATA_KEY:-}" ] || { echo "vault: DATA_KEY is not set - refusing to read or publish model outputs" >&2; exit 2; }
ENC=(openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -salt -pass env:DATA_KEY)
# model outputs kept on main (everything else on main is raw data or code)
MAIN_FILES="teams.csv model.csv meta.json paper.csv pregame_inputs.csv forecast_replay.csv forecast_log.csv rec_first_seen.csv steam/model.json"

seal() { tar -C "$1" -czf - . | "${ENC[@]}" -out "$2"; }
open_() { mkdir -p "$2"; "${ENC[@]}" -d -in "$1" | tar -xzf - -C "$2"; }

case "${1:-}" in
  seal) seal "$2" "$3" ;;
  open) open_ "$2" "$3" ;;
  fetch)
    b="$2"; dest="$3"; tmp=$(mktemp -d)
    git fetch -q --depth 1 origin "+refs/heads/$b:refs/remotes/origin/$b"
    git archive "refs/remotes/origin/$b" | tar -x -C "$tmp"
    mkdir -p "$dest"
    if [ -f "$tmp/data.enc" ]; then open_ "$tmp/data.enc" "$dest"; else cp -r "$tmp/." "$dest/"; fi
    rm -rf "$tmp" ;;
  main-open)
    if [ -f private/main.enc ]; then open_ private/main.enc .; echo "vault: model files opened"; else echo "vault: no private/main.enc - using plain files"; fi ;;
  main-seal)
    tmp=$(mktemp -d); n=0
    for f in $MAIN_FILES; do [ -f "$f" ] && { mkdir -p "$tmp/$(dirname "$f")"; cp "$f" "$tmp/$f"; n=$((n + 1)); }; done
    mkdir -p private; seal "$tmp" private/main.enc; rm -rf "$tmp"; echo "vault: sealed $n model files" ;;
  *) echo "usage: vault.sh seal|open|fetch|main-open|main-seal ..." >&2; exit 1 ;;
esac
