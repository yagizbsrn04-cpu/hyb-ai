#!/bin/sh
# Creates .env with fresh secrets. Never overwrites an existing file.
set -eu
cd "$(dirname "$0")/.."
if [ -e .env ]; then echo ".env already exists. Nothing was changed."; exit 0; fi
secret() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
token=$(secret 12)
umask 077
sed -e "s/^HYB_SECRET_KEY=.*/HYB_SECRET_KEY=$(secret 32)/" -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(secret 24)/" \
    -e "s/^HYB_SETUP_TOKEN=.*/HYB_SETUP_TOKEN=$token/" .env.example > .env
echo "Created .env. Your setup token for the first account is: $token"
if command -v docker >/dev/null 2>&1; then docker compose version >/dev/null 2>&1 || echo "Docker Compose is missing. Install the Docker Compose plugin."
else echo "Docker is not installed. See https://docs.docker.com/get-docker/"; fi
