# Reasoning

## 1. Why SQLite for this assessment?

Honestly because it's the fastest way to get a working system without spending the budget on infrastructure. No container, no `docker-compose up`, no Postgres password to manage. Just `pip install -r requirements.txt` and the file gets created when the app starts. The whole point of using SQLAlchemy is that the SQL layer is abstracted, so swapping to Postgres later is a matter of setting `DATABASE_URL=postgresql+psycopg://...` (and tightening a couple of CHECK / NOT NULL behaviours where SQLite is permissive).

For production with real concurrent writes this is not the right call. Postgres handles row-level locking properly, enforces foreign keys without a PRAGMA, and has stricter type checking. For this assessment I picked SQLite because the goal is to demonstrate the data model and the API, not to spend hours on infra.

## 2. Why a composite-PK association table for `book_authors` instead of an Association Object

The relationship between books and authors is just "this book has these authors". There is no extra data to record on the link itself: no order, no role, no contribution percentage, no per-link timestamp. So an Association Object would add a class for no payoff, and most queries would still want the books or the authors, not the link rows.

A plain `Table` with composite PK on `(book_id, author_id)` does exactly the job: two foreign keys, the composite PK prevents duplicate links, and SQLAlchemy treats the M:N seamlessly via `secondary=book_authors` on both sides of the relationship. If at some point the product needs "first author vs co-author", "translator role", or "credit position", that is the exact moment I would promote it to an Association Object.

## 3. How the search endpoint avoids N+1

Two specific eager-load options are applied to the items query:

- `joinedload(Book.category)` adds an outer join to the `categories` table in the same SELECT, so each book row carries its category inline. Category is a many-to-one relationship, so it does not multiply rows.
- `selectinload(Book.authors)` issues one extra query of the form `SELECT authors WHERE id IN (...)` keyed off the page's book ids. One query no matter how many books are on the page. This is the right tool for a collection relationship, because `joinedload` on a collection would multiply rows and require `DISTINCT` to undo.

`total` comes from a parallel `SELECT COUNT(DISTINCT books.id)` query that carries the same WHERE clauses and JOINs as the items query, but no sort and no eager-load options. It does not load any ORM objects, so it does not interfere with the items serialization.

I verified the query count by enabling SQLAlchemy's engine logging while hitting `/api/v1/books/search?page=1&page_size=20`. Exactly three SELECTs fire: the count, the books-with-category join, and the batched authors selectin. The authors query fires once regardless of page size, which is the property I wanted.

## 4. Why DELETE on a member with active loans returns 409 instead of cascading

Loans are an audit trail. A loan records "this member borrowed this book on this date, due on this date, returned on this date or not yet". Loans are not owned by the member in the lifecycle sense.

If I cascade-deleted active loans when a member is deleted, I would silently lose:

- the fact that a copy of the book is currently out
- who has it
- when it was due back

That is bad data hygiene. The 409 forces the caller to confront the problem: get the books returned, or transfer the loans, then retry the delete. The error message says exactly how many active loans are outstanding so the caller knows what they are dealing with.

(For historical, already-returned loans the cascade does still fire, which is a tradeoff. Schema-wise it keeps the model simple, but it means we lose return history when an old account is deleted. In a real product I would either null the member FK on delete, or move the rows to an archival table.)

## 5. Why a single shared API key for auth

The brief asks for write endpoints (POST/PATCH/DELETE) to require a header check; reads stay open. The simplest thing that satisfies the spec is an `X-API-Key` header compared against `API_KEY` from the environment, wired in as a FastAPI route dependency on the write routes. The 401 body reuses the existing structured-error handler in `app/main.py`, so the shape stays consistent with every other error path.

What this is NOT: per-user authentication, scopes, expiry, or revocation. A real deployment would use OAuth2 with short-lived bearer tokens (or a JWT verified against a JWKS endpoint), tie each request to a caller identity, and have an audit trail of who created/updated which loan. Those are the right next steps; for an assessment that explicitly says "simple API key check", introducing a JWT library plus a key-management story would have been over-engineering.

One operational detail worth calling out: when `API_KEY` is unset the dependency early-returns and the request goes through. This is the documented dev-mode path so the smoke scripts (and any local poke-the-API session) work without configuration. The startup logger emits a `WARNING` in that mode and an `INFO` when auth is on, so the active mode is visible in the server's first lines of output. Production should always set `API_KEY` (the README and `.env.example` say so).

## 6. One thing I would do differently with more time

The biggest gap is no pytest suite. I have four smoke-test scripts under `scripts/` that exercise every endpoint (CRUD, loans, search, reports) with explicit assertions and pass-counts, but they are sequential scripts with shared global state. With more time I would port them to `pytest` + `httpx`, give each test its own database (in-memory SQLite per test or transactional rollback), and split the assertion patterns into reusable helpers.

Second gap: pessimistic locking on `POST /loans` to serialize concurrent requests for the last available copy of a book. SQLite serializes writes at the database level so this is latent, but on Postgres two concurrent borrows could both pass the availability check (each in its own transaction) and oversubscribe a book past `total_copies`. Fix: `SELECT ... FOR UPDATE` on the book row inside the loan-creation transaction so the second request blocks until the first commits, then re-evaluates availability.

Third: a `docker-compose.yml` with Postgres so dev parity matches prod. The `DATABASE_URL` swap is already in place but I have not actually exercised it end to end on Postgres.

Bonus: a tiny request-logging middleware (method, path, status, duration) and `slowapi` rate limiting on `/books/search` and the reports endpoints, since those are the obvious candidates for abuse.

## 7. External resources used

- FastAPI documentation (https://fastapi.tiangolo.com/) for path operations, dependency injection, `response_model`, exception handlers, and `TestClient`.
- SQLAlchemy 2.x documentation (https://docs.sqlalchemy.org/en/20/) for `Mapped` / `mapped_column` 2.0 style, the `select()` API, the `selectinload` vs `joinedload` decision, and scalar / correlated subqueries (used for the `available_only` filter).
- Pydantic v2 documentation (https://docs.pydantic.dev/latest/) for `ConfigDict`, `from_attributes=True`, `@computed_field`, and field validators.
- Python `datetime` standard library docs for the date arithmetic in the overdue-loans report.
- Claude (Anthropic's AI assistant) used as a pair-programming aid throughout. I drove the design decisions and reviewed every change, but Claude helped scaffold the boilerplate (models, schemas, router skeletons), suggested the `selectinload` / `joinedload` split for the search endpoint, and wrote first drafts of the smoke-test scripts which I then ran, debugged, and corrected when assertions were wrong. The brief explicitly asked for honesty about AI usage, so noting it here.
