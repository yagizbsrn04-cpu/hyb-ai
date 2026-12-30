# Installation

There are two parts. The **server** holds your data and does the work. The **client** is any browser, or the optional desktop app, which needs a server to connect to.

## Server with Docker

Requirements: Docker with Compose 2.24 or newer, 4 GB of free memory, 5 GB of disk space.

```sh
git clone <repository-url> hyb-ai
cd hyb-ai
./scripts/setup.sh
docker compose up -d --build
docker compose ps            # app, worker and db should be running
```

1. Open <http://localhost:8000>.
2. Create the first account. It becomes the administrator. The setup token was printed by `setup.sh` and is in `.env`.
3. In the **Model Hub**, add a provider, press **Test connection**, and add a model.

On Windows, run the commands in WSL 2.

**Local models with Ollama:** start Ollama on the same computer so that containers can reach it (`OLLAMA_HOST=0.0.0.0`; block the port in your firewall), then add the provider "Ollama" with the address `http://host.docker.internal:11434/v1`. Agents need a model that supports tools.

**Running code** is off by default in Docker. Read [Sandbox](security.md#sandbox), then start with `docker compose -f docker-compose.yml -f docker-compose.sandbox.yml up -d`.

## Server without Docker

For Ubuntu 24.04 or Debian 12 and newer, with Python 3.12+, Node 22 and PostgreSQL 16:

```sh
sudo apt install postgresql postgresql-16-pgvector ffmpeg tesseract-ocr tesseract-ocr-tur espeak-ng bubblewrap
sudo -u postgres psql -c "create role hyb login password 'choose-one'" -c "create database hyb owner hyb"
sudo -u postgres psql hyb -c "create extension vector"

python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock      # made for Python 3.13 on Linux
.venv/bin/pip install --no-deps -e backend
(cd web && npm ci && npx next build)

cd backend
export HYB_ENV=production HYB_SECRET_KEY="$(openssl rand -hex 32)"      # save this value
export HYB_DATABASE_URL=postgresql+asyncpg://hyb:choose-one@localhost:5432/hyb
export HYB_DATA_DIR=/var/lib/hyb HYB_WEB_DIR="$PWD/../web/out" HYB_EMBEDDED_WORKER=true
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn hyb.main:app --host 127.0.0.1 --port 8000
```

`HYB_EMBEDDED_WORKER=true` runs the worker inside the web process. For heavier use, leave it out and start `python -m hyb.worker` separately. Run the server as an ordinary user, not as root.

## HTTPS

Put a reverse proxy in front and set `HYB_COOKIE_SECURE=true` and `HYB_TRUSTED_PROXY=true` in `.env`. With [Caddy](https://caddyserver.com):

```
hyb.example.com {
    reverse_proxy 127.0.0.1:8000 {
        flush_interval -1
    }
}
```

## Desktop app

The app is a window for a HYB AI server. It contains neither the server nor a model.

- **Linux:** install the `.deb` or `.rpm` from the release page.
- **Windows:** run `HYB-AI-Kurulum.exe`. It is not signed, so Windows shows a warning. This app finds the server on your computer by itself. If the server is off, it starts Docker Desktop and HYB AI and waits for them. To switch servers, press Alt and choose **HYB AI > Change server**.
- **macOS:** installers come from the "Desktop" CI workflow. They are not signed, so the system shows a warning.

At first start, enter the server address and press **Test connection**, then **Connect**. Addresses outside your network must use `https://`. To switch later, use the menu **HYB AI > Change server**.

To build it yourself, see [Development](development.md#windows-app).

## Upgrade

```sh
./scripts/backup.sh
git pull
docker compose up -d --build      # applies database migrations at start
```

Migrations go forward only in practice. To go back, check out the old version and restore the backup.

## Backup and restore

`./scripts/backup.sh` saves the database and files to `backups/`. `./scripts/restore.sh backups/<time>` puts them back after you confirm. Keep `.env` in a separate safe place.

## Uninstall

`docker compose down` stops HYB AI and keeps your data. `docker compose down --volumes` also **deletes all data permanently**. Then remove the folder. Remove the desktop app like any other program; its only setting is in `~/.config/ai.hyb.desktop` on Linux.
