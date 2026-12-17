# Hosting on the GoDaddy server (same way as the HR portal)

Two copies on one server, each in its own folder, run by Docker:

| | Live | Staging |
|---|---|---|
| Address | accounts.amaavigo.com | accounts-staging.amaavigo.com |
| Branch | `production` | `staging` |
| Folder | ~/accounts | ~/uat/accounts-staging |
| Port (local only) | 8080 | 8081 |
| Daily reminder job | on | off |
| Database (Neon) | main branch | a Neon branch copy |

Each copy = `web` (nginx + the screens, forwards `/api`) + `api` (FastAPI) + `scheduler` (live only).
Host nginx sends the domain to the port. The database is Neon, not on the server.

## One-time setup (server, as the normal user)
1. DNS (Cloudflare): A records `accounts` and `accounts-staging` to the server IP, proxy off.
2. Clone the repo twice: `~/accounts` and `~/uat/accounts-staging`. Server needs read access to GitHub (deploy key), same as HR.
3. In each folder: `cp backend/.env.example backend/.env`, then set
   - `DATABASE_URL` (Neon direct host, `?sslmode=require`; staging gets a Neon branch, never the live one)
   - `JWT_SECRET` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `CORS_ORIGINS=https://accounts.amaavigo.com` (staging: its own address)
   - `AUTH_REQUIRED=true`, `APP_ENV=production`, `IRP_MODE=OFF`, SMTP values if used
4. Copy `deploy/nginx-host.conf` to `/etc/nginx/sites-available/accounts`, enable it, `sudo nginx -t`, reload, then `sudo certbot --nginx -d accounts.amaavigo.com -d accounts-staging.amaavigo.com`.
5. First start by hand in each folder:
   - live: `git checkout production && ENABLE_JOBS=true bash deploy/docker-deploy.sh`
   - staging: `git checkout staging && APP_NAME=accounts-staging HOST_PORT=8081 bash deploy/docker-deploy.sh`
6. Open the site. First login: create the first user the way you did locally (`app.seed` / bootstrap), then Settings, load defaults.

The container runs `python -m app.init_db` on every start, so new columns and tables are added by each deploy.

## Automatic deploys (GitHub Actions)
Create GitHub environments `staging` and `production`, each with secrets
`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`, `DEPLOY_PATH` (that copy's folder).
Push to `staging` or `production`: tests run (backend tests, frontend build), then it deploys. A failing test blocks the deploy.
A failed start rolls back to the previous image.

## Tally connector
On the Windows PC that runs Tally, set `server_url = https://accounts.amaavigo.com` in `connector.ini` and create a new token (`POST /api/integrations/tally/connectors`).

## Useful
- Logs: `docker compose -f docker-compose.server.yml -p accounts logs -f api`
- Uploaded invoices live in the Docker volume `accounts_uploads`. Back it up; Neon is backed up by Neon.
