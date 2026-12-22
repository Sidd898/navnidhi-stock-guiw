#!/usr/bin/env bash
# Installs (if needed) and starts a local PostgreSQL for the Navnidhi RM module.
# Data directory lives inside the project (backend/.pgdata) so it survives restarts.
#   usage:  bash scripts/setup_db.sh          (idempotent)
# Override the connection with NAVNIDHI_DB_URL if you use an external server.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PGDATA="${PGDATA:-$HERE/.pgdata}"
PORT="${PGPORT:-5432}"

if ! ls /usr/lib/postgresql/*/bin/initdb >/dev/null 2>&1; then
  echo "• installing postgresql …"
  sudo -n apt-get update -qq && sudo -n apt-get install -y -qq --no-install-recommends postgresql >/dev/null
fi
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"

if [ ! -f "$PGDATA/PG_VERSION" ]; then
  echo "• initialising cluster in $PGDATA"
  "$PGBIN/initdb" -D "$PGDATA" -U postgres --auth=trust -E UTF8 --locale=C.UTF-8 --wal-segsize=1 >/dev/null
  printf '\n# keep the data folder small\nmin_wal_size = 4MB\nmax_wal_size = 16MB\n' >> "$PGDATA/postgresql.conf"
fi
# Repair a data dir restored from a file snapshot: permissions are reset and empty
# internal folders are not kept, both of which stop PostgreSQL from starting.
chmod 700 "$PGDATA"
for d in pg_commit_ts pg_dynshmem pg_notify pg_replslot pg_serial pg_snapshots pg_stat pg_stat_tmp \
         pg_tblspc pg_twophase pg_logical/snapshots pg_logical/mappings pg_wal/archive_status pg_wal/summaries; do
  mkdir -p "$PGDATA/$d"
done
if ! "$PGBIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  rm -f "$PGDATA/postmaster.pid"
  "$PGBIN/pg_ctl" -D "$PGDATA" -l "$PGDATA/server.log" -w \
     -o "-p $PORT -k /tmp -c listen_addresses=127.0.0.1" start >/dev/null
fi
psql -h 127.0.0.1 -p "$PORT" -U postgres -tAc "select 1 from pg_database where datname='navnidhi'" | grep -q 1 \
  || psql -h 127.0.0.1 -p "$PORT" -U postgres -qc "create database navnidhi"
pip install -q "psycopg[binary]" psycopg-pool 2>/dev/null || true
echo "✓ PostgreSQL ready: postgresql://postgres@127.0.0.1:$PORT/navnidhi"
