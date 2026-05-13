# Library Lending System

A backend API for a small library lending system. Built with FastAPI and SQLAlchemy, backed by SQLite for local development or Postgres via Docker for the production-like path. Implements full CRUD for books, members, authors, and categories; loan operations (borrow, return, list with filters); a paginated and filterable book search endpoint; and reporting endpoints for top borrowers and overdue loans. All endpoints are documented via FastAPI's OpenAPI integration at `/docs`.

## Setup

### Local with SQLite

Requires Python 3.11 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# or: source .venv/bin/activate  # macOS / Linux
pip install -r requirements.txt
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --reload
```

API on http://localhost:8000, interactive docs at http://localhost:8000/docs.

### Production-like with Docker + Postgres

```bash
docker compose up --build
```

Same endpoints on http://localhost:8000. Stop with `docker compose down`. Wipe the Postgres volume with `docker compose down -v`.

### Running tests

```bash
pytest -v
```

Tests use in-memory SQLite. No shell env var needed; `conftest.py` sets the API key for the test process.

## API key

All POST, PATCH, and DELETE endpoints require an `X-API-Key` header. GET endpoints, `/health`, `/docs`, and the loan-history endpoint are open.

- In Docker: the key defaults to `changeme-in-production` (see `docker-compose.yml`). Override with a `.env` file or a shell env var (`API_KEY=mykey docker compose up --build`).
- In local dev: if `API_KEY` is unset, the app logs a startup WARNING and bypasses auth so local development stays frictionless. If set, it enforces.
- Missing or wrong key returns 401 with `{"error": {"code": "unauthorized", "message": "Invalid or missing API key"}}`.

## Endpoints

Full request and response schemas are at `/docs`.

```
GET    /api/v1/health
GET    /api/v1/books                                list, paginated
GET    /api/v1/books/{id}
POST   /api/v1/books                                (auth)
PATCH  /api/v1/books/{id}                           (auth)
DELETE /api/v1/books/{id}                           (auth)
GET    /api/v1/books/search                         filtered, sorted, paginated
GET    /api/v1/books/{id}/loan-history              paginated, DESC by loan_date
GET    /api/v1/members, /{id}, POST, PATCH, DELETE  (writes need auth)
GET    /api/v1/authors, /{id}, POST, PATCH, DELETE  (writes need auth)
GET    /api/v1/categories, /{id}, POST, PATCH, DELETE  (writes need auth)
POST   /api/v1/loans                                borrow (auth)
POST   /api/v1/loans/{id}/return                    return (auth)
GET    /api/v1/loans                                filters: member_id, book_id, status
GET    /api/v1/reports/top-borrowers?limit=N
GET    /api/v1/reports/overdue-loans
```

## Migrations

Schema is managed by Alembic, not `Base.metadata.create_all`. From a fresh clone:

```bash
alembic upgrade head
```

After changing models:

```bash
alembic revision --autogenerate -m "description"
alembic upgrade head
```

## Notes

lighthouse

The line above is a deployment health-check token required by the brief.

## Limitations and known gaps

- The borrow flow does not use pessimistic row locking, so two concurrent borrow requests for the last copy of a book could both succeed under contention. Fine for a single-librarian system; for production add `SELECT ... FOR UPDATE` on the book row inside the borrow transaction.
- API key is a single shared secret, not per-user. The brief asked for "a simple API key check"; per-user authentication is out of scope.
- No rate limiting or audit logging.
