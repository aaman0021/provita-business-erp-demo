# 13 — Deployment Guide (demo site and second computer)

All data is fictional. Two ways to show the system away from the development PC; using **both** is safest
(the laptop needs no internet, the live site is the backup).

## A. Live demo site (Vercel + a hosted PostgreSQL)

The Docker database stays on the PC for development. The live site uses its own database.

1. **Database.** Create a PostgreSQL 17 database at a hosting service (for example Neon, Singapore region) and copy its
   connection string: `postgresql://user:password@host/database`. Keep it private.
2. **Tables, first Administrator and demo data.** Run once from the PC (PowerShell, in the project folder), with your own values:

   ```powershell
   $env:DJANGO_SETTINGS_MODULE="config.settings.live"; $env:DATABASE_URL="<connection string>"
   ```
   ```powershell
   $env:DJANGO_SECRET_KEY="<any random text of 40+ characters>"; $env:DEFAULT_EMPLOYEE_PASSWORD="<password of the demo accounts>"
   ```
   ```powershell
   .venv\Scripts\python.exe manage.py migrate
   ```
   ```powershell
   $env:DJANGO_SUPERUSER_PASSWORD="<admin password>"; .venv\Scripts\python.exe manage.py createsuperuser --noinput --employee_id <employee-id> --full_name "System Administrator"
   ```
   ```powershell
   .venv\Scripts\python.exe manage.py seed_demo --force
   ```
   Then **close that PowerShell window**, so later commands use the local database again.
3. **Website.** In Vercel choose *Add New → Project* and import this GitHub repository. The framework is detected as Django;
   leave the build settings empty. `vercel.json` sets the region (Singapore) and leaves the documents and tests out. Add these
   environment variables:

   | Variable | Value |
   |---|---|
   | `DJANGO_SETTINGS_MODULE` | `config.settings.live` |
   | `DJANGO_SECRET_KEY` | a new random text of 40+ characters |
   | `DATABASE_URL` | the hosted database's connection string; the **pooled** one is best here |
   | `DEFAULT_EMPLOYEE_PASSWORD` | the same password of the demo accounts |

4. Deploy, open the main `….vercel.app` address and log in. Vercel collects and serves the static files itself. If visitors are
   asked for a Vercel login, set *Settings → Deployment Protection* to *Standard Protection* and use the main address.

Vercel does not create tables. When the database structure changes, run `manage.py migrate` from the PC (step 2) before
deploying.

**Know before the demo**
- The free database sleeps when unused, so the first page is slower. Open the site 5 minutes early.
- The site is public. Five wrong passwords lock an account for 15 minutes, so a stranger could lock a known Employee ID.
  Use an Administrator ID that is not in the published code.
- The activity log may record the host's proxy address instead of the visitor's IP address.
- Django's own admin site (`/django-admin/`) is switched off on the live site.
- **Reset:** delete and recreate the hosted database, repeat step 2, and update `DATABASE_URL` in Vercel if it changed.
- **Delete after the defence:** delete the Vercel project, the hosted database and, if required, the GitHub repository.

## B. Second computer (laptop, works without internet)

1. Install Git, [uv](https://docs.astral.sh/uv/) and Docker Desktop, then follow the [README](../README.md) setup steps.
2. To bring the existing demo data instead of running `seed_demo`, make a copy on the old PC:

   ```powershell
   docker exec provita_erp_db pg_dump -U provita -d provita_erp -Fc -f /tmp/erp.dump
   ```
   ```powershell
   docker cp provita_erp_db:/tmp/erp.dump .\backups\erp.dump
   ```
   Copy `erp.dump` and your `.env` to the laptop on a USB drive. On the laptop, after `docker compose up -d db` and
   **before** `migrate` (the database must be empty):

   ```powershell
   docker cp .\backups\erp.dump provita_erp_db:/tmp/erp.dump
   ```
   ```powershell
   docker exec provita_erp_db pg_restore -U provita -d provita_erp --no-owner /tmp/erp.dump
   ```
3. Start the app, log in and check with `manage.py check_stock_integrity`. Do this a few days before the defence.

## Settings

| Settings module | Use |
|---|---|
| `config.settings.dev` | development on the PC (default) |
| `config.settings.demo` | local demonstration with DEBUG off |
| `config.settings.live` | hosted site: HTTPS only, secure cookies, encrypted database connection, secrets from the environment |
| `config.settings.test` | pytest |

`tests/test_live_settings.py` checks the live settings. The password rules are the same everywhere.
