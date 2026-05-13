# Library Lending System

A FastAPI library lending backend that exposes JSON endpoints for managing books, members, authors, and categories, lending books out as loans, and reporting on borrowing activity. It includes a search endpoint with composable filters (free-text title match, category, author, year range, availability), three sort modes (title, published year, popularity), and pagination. Reports cover top borrowers and currently overdue loans. The data layer uses SQLAlchemy 2.x with SQLite by default and can be pointed at Postgres by setting the `DATABASE_URL` environment variable.

## Setup

Requires Python 3.11 or newer.

Create a virtual environment and install dependencies:

```
python -m venv .venv
```

On Windows (PowerShell):

```
.venv\Scripts\activate
```

On macOS or Linux:

```
source .venv/bin/activate
```

Install requirements:

```
pip install -r requirements.txt
```

Apply the database migrations (creates all tables on a fresh database):

```
alembic upgrade head
```

Seed the database (wipes existing data and populates realistic sample data):

```
python -m scripts.seed
```

Configure the API key (optional but required for production). Copy `.env.example` to `.env` and set a real value, or export it directly:

```
export API_KEY=changeme-in-production
```

If `API_KEY` is unset the server starts in dev mode and write endpoints (POST/PATCH/DELETE) are unauthenticated — fine for local work, never for prod.

Run the test suite (auth is exercised by default — conftest.py sets `API_KEY` for the pytest process only, so this does not require the env var to be set in your shell):

```
pytest -v
```

Run the API server:

```
uvicorn app.main:app --reload
```

The server starts at http://localhost:8000.

The exact command to start the server is:

```
uvicorn app.main:app --reload
```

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
