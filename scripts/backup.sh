#!/bin/sh
# Saves the database and all files to backups/<time>/. The .env file is left out on purpose: keep it somewhere else.
set -eu
cd "$(dirname "$0")/.."
umask 077
dir="backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$dir"
docker compose exec -T db pg_dump -U hyb -Fc hyb > "$dir/database.dump"
docker compose exec -T app tar -C /data -cf - . > "$dir/files.tar"
test -s "$dir/database.dump"
echo "Saved to $dir. Store HYB_SECRET_KEY separately: without it, saved API keys cannot be read."
