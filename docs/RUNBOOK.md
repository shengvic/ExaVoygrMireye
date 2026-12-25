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

Run the owner's tool inside the `api` container (in Coolify: the service's Terminal tab). It needs a `key_id`, never the key itself.

| Command | What it does |
|---|---|
| `python -m app.admin stats` | Keys, usage by month, sales |
| `python -m app.admin grant key_... 5000` | Add purchased credits by hand, for a bank transfer or a lost key |
| `python -m app.admin monthly key_... 50000` | Change a key's free monthly credits |
| `python -m app.admin revoke key_...` | Stop a key working |

## Take payments

1. Open an account with Lemon Squeezy or Paddle and create one product per pack.
2. Give each pack's checkout link a custom field named `key_id`. Lemon Squeezy: `https://STORE.lemonsqueezy.com/buy/VARIANT?checkout[custom][key_id]={key_id}`. Paddle: a hosted checkout link that passes `custom_data.key_id`.
3. Add a webhook to `https://YOUR-DOMAIN/webhooks/billing`. Lemon Squeezy events: `order_created`, `order_refunded`. Paddle events: `transaction.completed`, `adjustment.created`, `adjustment.updated`.
4. Set `TOADO_BILLING` (`lemonsqueezy` or `paddle`), `TOADO_BILLING_SECRET` (the webhook signing secret; mark it secret in Coolify) and `TOADO_PACKS`, then redeploy:

```json
[{"id":"starter","credits":10000,"price_usd":19,"product":"VARIANT_OR_PRICE_ID","checkout_url":"https://.../buy/...?checkout[custom][key_id]={key_id}"}]
```

5. Buy a pack in the provider's test mode. `/dashboard` should show the credits within a minute. If not, the `api` log has a line `billing paid ... -> unknown_product` or `unknown_key` that says why.

Set `TOADO_LEGAL_NAME` and `TOADO_CONTACT` so the terms and privacy pages stop saying "Draft".

## Verify websites ahead of time

`python -m app.verify --limit 2000` in the `api` container checks sites that have no recent result, so customers get instant answers. It is polite (one request per site plus robots.txt) but still outbound traffic: start small and read the summary line.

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
| `TOADO_BILLING`, `TOADO_BILLING_SECRET`, `TOADO_PACKS` | unset | Payment provider, webhook secret and packs. Billing is off until all three are set |
| `TOADO_LEGAL_NAME`, `TOADO_CONTACT` | unset | Operator name and contact shown on the terms and privacy pages |
| `TRUSTED_PROXIES` | 127.0.0.1 | Addresses allowed to set the client address |
