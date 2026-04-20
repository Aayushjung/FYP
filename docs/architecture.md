# Guide for Nepal Architecture

## Source of truth

- Templates: `web/templates/web/`
- Static CSS: `static/css/`
- Routes: `web/urls.py`
- View exports kept for Django compatibility: `web/views.py`

## Request flow

1. `guide_for_nepal/urls.py` sends all app routes to `web/urls.py`.
2. `web/urls.py` imports handlers through `web/views.py`.
3. `web/views.py` re-exports the real handlers from `web/controllers/`.
4. Each controller module owns one part of the app.

## Controller layout

- `web/controllers/public.py`
  Public-facing pages like landing, destination listing, destination detail, accommodations, and AI planner endpoints.
- `web/controllers/auth.py`
  Signup and login entry points.
- `web/controllers/travel.py`
  Logged-in traveler tools like dashboard, budget, route, weather, history, and contact.
- `web/controllers/admin.py`
  Admin dashboard and data-management pages.
- `web/controllers/access.py`
  Shared access rules, admin redirects, and login redirect safety.
- `web/controllers/context.py`
  Shared dashboard/admin metric builders and approval metadata helpers.
- `web/controllers/query_helpers.py`
  Approved destination/stay/transport lookup helpers.
- `web/controllers/budgeting.py`
  Budget math, season multipliers, permit logic, and evidence/source assembly.

## Clean repo boundaries

- Keep app code inside `guide_for_nepal/`, `web/`, `static/`, and `docs/`.
- Avoid reintroducing root-level duplicate `templates/` or `css/` folders.
- Keep one live implementation for each template and stylesheet to avoid confusion.
