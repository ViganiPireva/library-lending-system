# Reasoning

## 1. Why I chose this database (SQLite vs Postgres)

SQLite for local dev, Postgres for the production-like path. Configurable through `DATABASE_URL`, defaults to `sqlite:///./library.db`. You can clone and run with one `uvicorn` command, or bring up Postgres with `docker compose up --build`. Both paths run the same Alembic migration and the same seed.

SQLite is the right default for an assessment: no infra to set up, and the file is small enough to inspect with any viewer. Postgres is the right production target because it enforces foreign keys without a PRAGMA and has proper row-level locking. The Docker path actually runs against Postgres, so "swap a URL and it works" is something I tested, not something I'm guessing.

## 2. Why I modelled the M:N relationship this way

Books and authors are many-to-many. The link itself has no attributes — no role, no order, no contribution percentage, no timestamp — so I used a plain `book_authors` join table with a composite primary key on `(book_id, author_id)` and `relationship(secondary=book_authors)` on both sides.

The composite PK stops duplicate author-book pairs at the database level. Without it, I'd have to check for duplicates in the request handler before every insert, which is brittle. Two foreign keys with `ondelete=CASCADE` mean deleting a book or an author cleans up the join rows automatically — on Postgres. SQLite needs `PRAGMA foreign_keys=ON` for the cascade to fire, which is why the seed deletes join rows explicitly before deleting books.

No surrogate `id` on the join table because there's nothing to identify a join row by except the pair itself. If we ever need a "translator" role or a credit order, the join stops being pure and becomes an association object — but that's not the case today.

## 3. How the search endpoint avoids N+1

Two eager-load options on the items query: `joinedload(Book.category)` (M:1, OUTER JOIN, no row blow-up) and `selectinload(Book.authors)` (one `SELECT ... WHERE id IN (...)` keyed off the page's book IDs). I ran the query with `echo=True` against `/api/v1/books/search?page=1&page_size=20` and counted three statements total: the COUNT, the books-with-category JOIN, and the authors selectin. Same three regardless of result count.

The COUNT uses `SELECT COUNT(DISTINCT books.id)`. The composite PK on the join means row duplication can't happen today, but DISTINCT keeps the count correct if more many-to-many joins get added later. COUNT carries the same WHERE/JOIN clauses as the items query but no sort and no eager-load options.

Popularity sort LEFT OUTER JOINs a `(book_id, COUNT(*))` subquery over `loans` and orders by `COALESCE(loan_count, 0)`. Books with zero loans still show up. Ties on popularity break on `Book.id` so pagination stays stable.

## 4. Why DELETE on a member with active loans returns 409

409 Conflict is the right status. The request is well-formed and the resource exists, but the current state of the system prevents the deletion. 204 would imply success and leave orphan loans — we'd lose who has which book and when it was due. 400 implies the request is malformed, which it isn't.

Same rule for deleting a book with active loans, an author still linked to books, and a category that still has books in it. The 409 response includes a structured `code` and a message naming how many rows are blocking the delete, so the client knows what to do — return the books first, deactivate the member, or reassign the books somewhere else.

For historical loans (already returned), the model still cascades from `Member`, which loses return history when an old account is deleted. In a real product I'd either null the FK on delete or move the rows to an archival table.

## 5. How I structured the test suite (what I tested and what I skipped)

Pytest, in-memory SQLite engine per test function with `StaticPool` so the single connection is shared across the test. Function-scoped fixtures — each test starts with a freshly seeded database. `conftest.py` sets `API_KEY=test-key-for-pytest` via `os.environ.setdefault` BEFORE importing the app, so tests hit the real auth path and not the dev-mode bypass. The `client` fixture overrides FastAPI's `get_db` to point at the test session.

Three files, 39 tests:

- **`test_loans.py`** (13): borrow happy path, no-auth 401, inactive member 400, no-copies 409 (set up by exhausting the last copy), return happy path, double-return 409, return on missing loan 404, `status=overdue` and `status=active` validated row by row, `member_id` filter, member+status composition, availability decreases after borrowing.
- **`test_search.py`** (16): defaults, partial title match (case-insensitive), category filter, M:N author filter, `available_only` after actively borrowing the last copy of Pale Blue Dot, inclusive year bounds, `q+category+author` composition, popularity sort top-3, title asc sorted, pagination pages disjoint and concatenate to a page-of-10, page-beyond-total returns 200 with empty items and preserved total, `page_size>100` returns 422, `sort_by=random` returns 422. Plus three loan-history tests.
- **`test_auth.py`** (11): POST, PATCH, DELETE without key return 401; wrong key returns 401; correct key returns 201/200/204; GET `/books` and `/health` work without a key; POST `/loans` without key returns 401; the 401 body matches the structured error shape with no traceback.

What I skipped: performance and load tests (out of scope), full CRUD coverage for authors and categories (same paths as books, would have been duplicative), and tests for the lifespan startup logging (low value vs effort, would have needed log capture).

## 6. Scope choices (what I finished, what I cut, why)

Finished: the full data model with the constraints I wanted (composite PK on the join table, CheckConstraint on `total_copies`, different FK ondelete rules per relationship); CRUD for books, members, authors, categories; loan operations (borrow, return, list with filters); search with composable filters and three sort modes; top-borrowers and overdue-loans reports; loan history per book; API-key auth with a dev-mode bypass; pytest suite; Alembic; Docker + Postgres; end-to-end verification.

Cut or out of scope:

- **Per-user authentication.** The brief said "a simple API key check", and per-user auth would mean user accounts, sessions, password hashing, and login endpoints. Out of scope.
- **Pessimistic row locking on the borrow flow.** Two concurrent borrow requests for the last copy could both pass the availability check in separate transactions and oversubscribe the book past `total_copies`. SQLite serialises writes at the DB level, so locally this can't actually break under load. On Postgres under contention it would. Fix is `SELECT ... FOR UPDATE` on the book row inside the borrow transaction.
- **Audit logging for state changes.**
- **Rate limiting.**

## 7. External resources used

- FastAPI documentation (https://fastapi.tiangolo.com/) — path operations, dependency injection, `response_model`, exception handlers, `TestClient`.
- SQLAlchemy 2.0 documentation (https://docs.sqlalchemy.org/en/20/) — 2.0 `Mapped` / `mapped_column` style, `select()` API, `selectinload` vs `joinedload`, correlated scalar subqueries.
- Alembic documentation (https://alembic.sqlalchemy.org/) — `env.py` config and autogenerate.
- Pydantic v2 documentation — `ConfigDict`, `from_attributes`, `@computed_field`, field validators.
- pytest documentation — fixtures, scopes, `tmp_path`.
- Docker and Docker Compose docs — `depends_on: service_healthy`, `pg_isready` healthchecks.
- Postgres docs — `psycopg` v3 dialect URL.
- Claude (Anthropic) — used as a pair-programming aid. I drafted the prompts, reviewed every change, and ran every command myself. The brief permits AI usage and asks for it to be disclosed, so I'm noting it.
