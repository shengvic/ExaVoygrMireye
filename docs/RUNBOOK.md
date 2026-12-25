# Runbook

## Requirements

One Linux host with Docker, 4 vCPU, 8 GB RAM, 20 GB disk, ports 80 and 443 open, and a domain whose A record points to it.
Building the dataset runs within a 6 GB memory limit and takes about 10 minutes. It can also be done on another machine.

## First deploy

On the server, with Docker and its compose plugin installed and the domain already pointing at it:

```bash
git clone https://github.com/shengvic/ExaVoygrMireye.git toado && cd toado
```

```bash
echo "TOADO_DOMAIN=api.example.com" > deploy/.env
```

```bash
docker compose -f deploy/compose.yml run --rm data
```

```bash
docker compose -f deploy/compose.yml up -d --build
```

Caddy obtains the HTTPS certificate. Then open `https://api.example.com/healthz`, or run every check from any machine with
the repository and `requirements-dev.txt` installed:

```bash
.venv/bin/python -m evals.smoke https://api.example.com
```

To deploy new code, `git pull` and run the `up` command again.

## Deploy on Coolify

Coolify's own proxy handles HTTPS, so use `docker-compose.coolify.yml`, not `deploy/compose.yml` (its Caddy would fight for ports 80 and 443).

1. Point the domain's A record at the server.
2. In a project: **+ New**, **Public Repository**, `https://github.com/shengvic/ExaVoygrMireye.git`, branch `main`.
3. Build strategy **Compose**. Base Directory `/`. Docker Compose Location `/docker-compose.coolify.yml`.
4. Environment variable `TOADO_URL` = `https://your.domain`.
5. Domain for service `api`: `https://your.domain:8080`. The `:8080` is the container port; visitors use the normal address.
6. Deploy. The first deploy takes 10 to 15 minutes because it builds the dataset, and needs about 5 GB of free memory.

**Monthly refresh:** set `REFRESH_DATA` to `yes`, redeploy, then set it back to `no`. If the refresh fails, the current data stays live.
**Back up `app.db`** from the `api` container's terminal with the command under "Back up". Deleting the resource with its volumes deletes keys and usage.

## Refresh the data

The `run --rm data` command above runs `pipeline.refresh`: it finds the two latest Overture releases, extracts them, builds the
places and site layers in `data/next/`, and runs the evals. It only replaces the live files in `data/` if the evals pass. The
previous dataset is kept in `data/previous/`. Overture publishes monthly and removes old releases after about two months, so run
this every month and keep `data/raw`. Restart `api` afterwards. It can also be run without Docker, as in the README.

## Copy data built elsewhere

Copy `places.db`, `places.points.npy`, `site.db`, `site.elev.npy` and `site.cover.npy` to the data directory under temporary names, rename them into place, then
restart. The process maps the file into memory, so never write into the live file.

```bash
docker compose -f deploy/compose.yml restart api
```

## Roll back

- **Code:** check out the previous version and run the deploy command again.
- **Data:** move the five files in `data/previous/` back to `data/` and restart `api`.

## Back up

Only `app.db` (keys, usage, jobs) is irreplaceable. This is safe while the service runs:

```bash
docker compose -f deploy/compose.yml exec api python -c "import sqlite3;sqlite3.connect('/state/app.db').execute(\"VACUUM INTO '/state/backup.db'\")"
```

Then copy `/state/backup.db` off the host and delete it. Restore by stopping `api`, putting the file at `/state/app.db`,
removing `app.db-wal` and `app.db-shm`, and starting again.

## Keys

Revoke a key, or change its monthly credits, using its `key_id`:

```bash
docker compose -f deploy/compose.yml exec api python -c "from app.accounts import Accounts;Accounts('/state/app.db').revoke('key_...')"
```

```bash
docker compose -f deploy/compose.yml exec api python -c "from app.accounts import Accounts;Accounts('/state/app.db').db.execute('UPDATE keys SET monthly=50000 WHERE id=?',('key_...',))"
```

## Watch

- `GET /healthz` checks the dataset and the account database.
- Logs carry request ID, method, path, status and duration. They never contain queries, keys or addresses.
- Alert on any 5xx, on `/healthz` failing for 2 minutes, and on disk above 80%.

| Symptom | Likely cause | Action |
|---|---|---|
| Every playground user gets 429 | Proxy address not trusted, so all visitors share one limit | Set `TRUSTED_PROXIES` |
| 500 after a data release | `places.db` was overwritten in place | Restore, then rename into place and restart |
| Slow requests just after a start on a new disk | Data files are still being read into memory | Wait; it ends once about 2 GB has been read |
| Jobs stay `running` | Worker died; its lease lasts 60 s | Another worker resumes on its own. If not, restart |

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `TOADO_PLACES`, `TOADO_SITE` | `/data/places.db`, `/data/site` | Place dataset, and the path prefix of the site layers |
| `WORKERS` | 4 | Server processes |
| `TOADO_URL` | from request | Public address printed in llms.txt |
| `TOADO_FREE_CREDITS` | 1000 | Monthly credits for new keys |
| `TOADO_RATE`, `TOADO_BURST` | 5, 20 | Requests per second and burst for a key |
| `TRUSTED_PROXIES` | 127.0.0.1 | Addresses allowed to set the client address |
