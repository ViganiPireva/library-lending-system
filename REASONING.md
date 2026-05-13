# Reasoning

## 1. Why I chose this database (SQLite vs Postgres)

SQLite for local development, Postgres for the production-like path. The choice is configurable through `DATABASE_URL`, which defaults to `sqlite:///./library.db`. A reviewer can clone and run with one `uvicorn` command, or bring up the full Postgres stack with `docker compose up --build`. Both paths apply the same Alembic migration and the same seed.

SQLite is the right default for an assessment because there is zero infra to set up and the file is small enough to inspect with any viewer. Postgres is the right production target because it enforces foreign keys without a PRAGMA and has proper row-level locking. The Docker path exercises that target end-to-end so the "swap a URL" claim is not theoretical: `docker compose up --build` actually runs `alembic upgrade head`, seeds, and serves over psycopg v3.

## 2. Why I modelled the M:N relationship this way

Books and authors are many-to-many, and the link itself has no attributes (no role, no order, no contribution percentage, no per-link timestamp). So I used an explicit `book_authors` join table with a composite primary key on `(book_id, author_id)` and the `relationship(secondary=book_authors)` pattern on both sides.

The composite PK does work that the application layer would otherwise have to: it prevents duplicate author-book pairs at the database, not at the request handler. Two foreign keys, both with `ondelete=CASCADE`, mean deleting a book or an author cleans up the join rows automatically (on Postgres; SQLite needs `PRAGMA foreign_keys=ON` for the cascade to fire, which is why the seed deletes the join rows explicitly). No surrogate `id` on the table because there is nothing to identify a join row by other than the pair it represents. If a future requirement adds a "translator" role or a credit order, that is the exact moment to promote the join into an association object.

## 3. How the search endpoint avoids N+1

Two eager-load options on the items query: `joinedload(Book.category)` (M:1, OUTER JOIN, no row blow-up) and `selectinload(Book.authors)` (one `SELECT ... WHERE id IN (...)` keyed off the page's book IDs). I verified the query count with `echo=True` against `/api/v1/books/search?page=1&page_size=20`: three statements fire regardless of result count (the COUNT, the books-with-category JOIN, and the authors selectin).

The COUNT uses `SELECT COUNT(DISTINCT books.id)`. The composite PK on the M:N join prevents row duplication today, but DISTINCT keeps the count correct if more many-to-many joins are added later. The COUNT carries the same WHERE/JOIN clauses as the items query but no sort and no eager-load options.

Popularity sort LEFT OUTER JOINs a `(book_id, COUNT(*))` subquery over `loans` and orders by `COALESCE(loan_count, 0)` so books with zero loans still appear. Ties on popularity break on `Book.id` for stable pagination.

## 4. Why DELETE on a member with active loans returns 409

409 Conflict is the right status: the request is well-formed and the target resource exists, but the current state of the system prevents the deletion. 204 would imply success and leave orphan loans, which is bad data hygiene (we lose who has which book and when it was due). 400 implies the request itself is malformed, which it is not.

The same rule applies to deleting a book with active loans, an author that is still linked to books, and a category that still has books in it. In all four cases the 409 response includes a structured `code` and a message that names exactly how many dependent rows are blocking the delete, so the client knows whether to return the books first, deactivate the member, or reassign the books to a different author or category. For historical (already-returned) loans the model still cascades from `Member`, which loses return history when an old account is deleted; in a real product I would either null the FK on delete or move the rows to an archival table.

## 5. How I structured the test suite (what I tested and what I skipped)

Pytest, with an in-memory SQLite engine per test function (`StaticPool` so the single connection is shared across the test). Function-scoped fixtures so each test starts with a freshly seeded database. `conftest.py` sets `API_KEY=test-key-for-pytest` via `os.environ.setdefault` BEFORE importing the app, so the real auth path is exercised rather than the dev-mode bypass. The `client` fixture overrides FastAPI's `get_db` to talk to the test session.

Three files, 39 tests:
- `test_loans.py` (13 tests): borrow happy path, no-auth 401, inactive member 400, no-copies 409 (set up by exhausting the last copy), return happy path, double-return 409, return on missing loan 404, `status=overdue` and `status=active` filter validations row by row, `member_id` filter, filter composition (member + status), availability decreases after borrowing.
- `test_search.py` (16 tests): defaults, case-insensitive partial title match, category filter, M:N author filter, `available_only` after actively borrowing the last copy of Pale Blue Dot, inclusive year bounds, `q+category+author` composition, popularity sort top-3, title asc sorted, pagination pages disjoint and concatenate to the same page-of-10, page-beyond-total returns 200 with empty items and preserved total, `page_size>100` returns 422, `sort_by=random` returns 422. Plus three loan-history tests.
- `test_auth.py` (11 tests): POST, PATCH, DELETE without key all return 401; wrong key returns 401; correct key returns 201/200/204; GET `/books` and `/health` work without a key; POST `/loans` without key returns 401; the 401 body matches the structured error shape with no traceback leak.

What I skipped: performance and load tests (out of scope), full CRUD coverage for authors and categories (same paths as books, would have been duplicative), and tests for the lifespan startup logging (low value vs. effort, would have needed log capture).

## 6. Scope choices (what I finished, what I cut, why)

Finished: the full data model with the constraints I wanted (composite PK on the join table, CheckConstraint on `total_copies`, distinct FK ondelete rules per relationship); CRUD for books, members, authors, categories; loan operations (borrow, return, list with filters); search with composable filters and three sort modes; top-borrowers and overdue-loans reports; loan history per book; API-key auth with a dev-mode bypass; pytest suite; Alembic; Docker + Postgres; end-to-end verification.

Cut or out of scope:
- Per-user authentication. The brief specified "a simple API key check", and per-user auth would mean user accounts, sessions, password hashing, and login endpoints. Out of scope.
- Pessimistic row locking on the borrow flow. Two concurrent borrow requests for the last copy could both pass the availability check (each in its own transaction) and oversubscribe a book past `total_copies`. SQLite serialises writes at the database level so the issue is latent there; it would surface on Postgres under contention. Fix is `SELECT ... FOR UPDATE` on the book row inside the borrow transaction.
- Audit logging for state changes.
- Rate limiting.

## 7. External resources used

- FastAPI documentation (https://fastapi.tiangolo.com/) for path operations, dependency injection, `response_model`, exception handlers, and `TestClient`.
- SQLAlchemy 2.0 documentation (https://docs.sqlalchemy.org/en/20/) for the 2.0 `Mapped` / `mapped_column` style, the `select()` API, `selectinload` vs `joinedload`, and correlated scalar subqueries.
- Alembic documentation (https://alembic.sqlalchemy.org/) for `env.py` config and autogenerate behaviour.
- Pydantic v2 documentation for `ConfigDict`, `from_attributes`, `@computed_field`, and field validators.
- pytest documentation for fixtures, scopes, and `tmp_path`.
- Docker and Docker Compose official docs for the `depends_on: service_healthy` pattern and `pg_isready` healthchecks.
- Postgres official documentation for the `psycopg` v3 dialect URL.
- Claude (Anthropic) used as a pair-programming aid: I drafted prompts to Claude Code, reviewed every change, and ran every command myself. The brief permits and tracks AI usage, so I am noting it explicitly.
