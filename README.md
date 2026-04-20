# Guide for Nepal (Django)

This repo runs as a Django app.

## Active file structure

- Django project config: `guide_for_nepal/`
- App code and route handlers: `web/`
- Feature-organized view modules: `web/controllers/`
- Templates used by Django: `web/templates/web/`
- Static CSS used by Django: `static/css/`

## Architecture map

- `web/controllers/public.py`: landing page, destinations, accommodation browsing, and AI planner page/API.
- `web/controllers/auth.py`: signup and login flow handling.
- `web/controllers/travel.py`: dashboard, budget planner, route planner, weather, history, and contact flow.
- `web/controllers/admin.py`: admin portal pages and approval workflows.
- `web/controllers/query_helpers.py`: destination selection and approved-record lookup helpers.
- `web/controllers/budgeting.py`: budget estimate calculations and evidence/source assembly.
- `web/controllers/context.py`: dashboard/admin metrics and recent activity helpers.
- `web/controllers/access.py`: access control decorators and role-based redirects.
- `web/views.py`: thin compatibility export layer so URL wiring stays simple.

## Requirements

- Python 3.11+
- `uv` installed (on Windows: `pip install uv` is the simplest option)

## Setup

```powershell
uv venv
uv sync
```

## Option A: Run with SQLite (easiest)

1. In `.env`, set `USE_MYSQL=0` (or remove `USE_MYSQL` and MySQL variables).
2. Run:

```powershell
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## Option B: Run with MySQL

1. Start MySQL server service first.

Example on Windows (service name may differ):

```powershell
Get-Service *mysql*
net start MySQL80
```

2. Create database and user:

```sql
CREATE DATABASE guide_for_nepal CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'guide_user'@'localhost' IDENTIFIED BY 'change-this-password';
GRANT ALL PRIVILEGES ON guide_for_nepal.* TO 'guide_user'@'localhost';
FLUSH PRIVILEGES;
```

3. Set `.env`:

```powershell
USE_MYSQL=1
MYSQL_DATABASE=guide_for_nepal
MYSQL_USER=guide_user
MYSQL_PASSWORD=change-this-password
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
```

4. Run Django:

```powershell
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

## Common frontend issue checklist

- CSS not loading on routes like `/dashboard/`: fixed by setting `STATIC_URL = "/static/"`.
- Template changes not showing: edit files inside `web/templates/web/`.
- CSS changes not showing: edit `static/css/main.css`, then hard refresh the browser (`Ctrl + F5`).
