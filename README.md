# Guide for Nepal (Django)

This repo previously contained only static HTML/CSS. It now runs as a Django app and serves the pages in `main/` via Django templates.

## Requirements

- Python 3.11+
- `uv` installed (on Windows: `pip install uv` is the simplest option)

## Setup

```powershell
uv venv
uv sync
```

## Run

```powershell
uv run python manage.py migrate
uv run python manage.py runserver
```

Open `http://127.0.0.1:8000/`.

## MySQL setup

This project now supports MySQL for the Django backend. Set these environment variables before running migrations:

```powershell
$env:USE_MYSQL="1"
$env:MYSQL_DATABASE="guide_for_nepal"
$env:MYSQL_USER="guide_user"
$env:MYSQL_PASSWORD="change-this-password"
$env:MYSQL_HOST="127.0.0.1"
$env:MYSQL_PORT="3306"
```

Example database creation:

```sql
CREATE DATABASE guide_for_nepal CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'guide_user'@'localhost' IDENTIFIED BY 'change-this-password';
GRANT ALL PRIVILEGES ON guide_for_nepal.* TO 'guide_user'@'localhost';
FLUSH PRIVILEGES;
```

Then run:

```powershell
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```
