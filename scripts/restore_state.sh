#!/usr/bin/env bash
# Restore var/atlas.sqlite3 from the state branch (gzip preferred, raw fallback for older commits).
set -euo pipefail
mkdir -p var
if ! git fetch origin state:state; then echo "no state branch yet; a fresh ledger will be created"; exit 0; fi
if git cat-file -e state:var/atlas.sqlite3.gz 2>/dev/null; then
  git show state:var/atlas.sqlite3.gz | gunzip > var/atlas.sqlite3
  echo "restored var/atlas.sqlite3 from state (gzip)"
else
  git show state:var/atlas.sqlite3 > var/atlas.sqlite3
  echo "restored var/atlas.sqlite3 from state (raw)"
fi
git show state:var/params.json > var/params.json 2>/dev/null || rm -f var/params.json
python3 -c "import sqlite3;c=sqlite3.connect('var/atlas.sqlite3');r=c.execute('pragma integrity_check').fetchone()[0];print('integrity',r);assert r=='ok';print('last scan',c.execute('select max(started_ts) from scan_runs').fetchone()[0])"
