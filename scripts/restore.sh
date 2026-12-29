#!/bin/sh
# Replaces the current database and files with a backup: ./scripts/restore.sh backups/<time>
set -eu
cd "$(dirname "$0")/.."
dir=${1:?Usage: scripts/restore.sh backups/<time>}
test -s "$dir/database.dump" && test -e "$dir/files.tar"
printf 'This replaces all current data with %s. Type "restore" to continue: ' "$dir"
read -r answer
[ "$answer" = restore ] || { echo "Nothing was changed."; exit 1; }
docker compose up -d --wait db app
docker compose stop worker
docker compose exec -T app sh -c 'find /data -mindepth 1 -delete && tar -C /data -xf -' < "$dir/files.tar"
docker compose stop app
docker compose exec -T db pg_restore -U hyb -d hyb --clean --if-exists --single-transaction < "$dir/database.dump"
docker compose up -d --wait
echo "Restored $dir."
