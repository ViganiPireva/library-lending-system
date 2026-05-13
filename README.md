# Library Lending System

A FastAPI library lending backend that exposes JSON endpoints for managing books, members, authors, and categories, lending books out as loans, and reporting on borrowing activity. It includes a search endpoint with composable filters (free-text title match, category, author, year range, availability), three sort modes (title, published year, popularity), and pagination. Reports cover top borrowers and currently overdue loans. The data layer uses SQLAlchemy 2.x with SQLite by default and can be pointed at Postgres by setting the `DATABASE_URL` environment variable.

## Setup

Two supported setups. Pick one.

### Local with SQLite

Requires Python 3.11+. Create and activate a venv first if you prefer (`python -m venv .venv && source .venv/bin/activate` — `.venv\Scripts\activate` on Windows PowerShell).

```
pip install -r requirements.txt
alembic upgrade head
python -m scripts.seed
export API_KEY=your-secret    # optional in dev; if unset, write-endpoint auth is disabled
uvicorn app.main:app --reload
```

The server starts at http://localhost:8000. Interactive docs live at http://localhost:8000/docs.

### Production-like with Docker + Postgres

Requires Docker Desktop (or any Docker Engine with Compose v2). One command brings up Postgres, runs Alembic migrations, seeds, and starts the API:

```
docker compose up --build
```

Override the API key from the host shell:

```
API_KEY=your-secret docker compose up --build
```

If `API_KEY` is not set in the host shell, `docker-compose.yml` falls back to `changeme-in-production` for the running container. The API is exposed at http://localhost:8000.

Verify with:

```
curl http://localhost:8000/api/v1/health
```

Tear down (and wipe the Postgres volume) with `docker compose down -v`.

### Running tests

```
pytest -v
```

The pytest suite uses an in-memory SQLite engine and sets `API_KEY` for the pytest process via `conftest.py`, so no shell-level env var is required.

## Endpoints

All endpoints are mounted under `/api/v1`. Full interactive docs (Swagger UI) are available at http://localhost:8000/docs once the server is running.

- `GET /api/v1/health` returns `{"status": "ok", "library": "open"}`
- Books: `GET /api/v1/books`, `POST /api/v1/books`, `GET /api/v1/books/{id}`, `PATCH /api/v1/books/{id}`, `DELETE /api/v1/books/{id}`, `GET /api/v1/books/search`, `GET /api/v1/books/{id}/loan-history`
- Members: `GET /api/v1/members`, `POST /api/v1/members`, `GET /api/v1/members/{id}`, `PATCH /api/v1/members/{id}`, `DELETE /api/v1/members/{id}`
- Authors: `GET /api/v1/authors`, `POST /api/v1/authors`, `GET /api/v1/authors/{id}`, `PATCH /api/v1/authors/{id}`, `DELETE /api/v1/authors/{id}`
- Categories: `GET /api/v1/categories`, `POST /api/v1/categories`, `GET /api/v1/categories/{id}`, `PATCH /api/v1/categories/{id}`, `DELETE /api/v1/categories/{id}`
- Loans: `GET /api/v1/loans` (filters: `member_id`, `book_id`, `status`), `POST /api/v1/loans`, `POST /api/v1/loans/{id}/return`
- Reports: `GET /api/v1/reports/top-borrowers?limit=N`, `GET /api/v1/reports/overdue-loans`

## Notes

lighthouse

Known limitations (things I would fix with more time):

- The four smoke scripts under `scripts/` (`smoke_test.py`, `smoke_loans.py`, `smoke_search.py`, `smoke_reports.py`) still exist alongside `pytest`. The pytest suite is the source of truth for correctness; the smoke scripts are kept because they exercise a live `uvicorn` instead of `TestClient`, which catches a different class of issue (process startup, real HTTP framing).
- API key auth is a single shared `X-API-Key` header, not per-user. No rate limiting. A production deployment would use OAuth2/JWT or short-lived tokens with per-caller identity.
- Search uses `lower(title) LIKE` for portability across SQLite and Postgres. For a larger catalog a real full-text index (Postgres `tsvector`) or an external search engine would be more appropriate.
- Flipping a member to `is_active = false` does not force-return their outstanding loans. The "inactive member cannot borrow" rule is enforced only at loan creation.
- The seed pins `TODAY = date(2026, 5, 11)` so loan states (active vs overdue) stay stable across runs. If the server clock is far past that date, some seeded "active" loans will already read as "overdue" through the API. Behaviour is correct, just worth noting.
- Member deletion cascades historical (returned) loans because the schema cascades `Loan` from `Member`. In a real product I would null the FK or move them to an archival table to preserve the audit trail.
