"""API key auth — exercised against POST/PATCH/DELETE and verified to NOT apply
to reads or health.

`API_KEY` is set in conftest before app import, so verify_api_key reads a real
expected value and the dev-mode bypass does not fire."""
from datetime import date, timedelta


CAT_TECHNOLOGY = 5
AUTHOR_ORWELL = 1
WRONG_KEY = {"X-API-Key": "definitely-not-the-key"}


def _new_book_payload() -> dict:
    """ISBNs must be unique — use a per-call value derived from id(object)."""
    salt = str(id(object()))
    return {
        "title": "Auth Test Book",
        "isbn": f"AUTH-{salt}",
        "category_id": CAT_TECHNOLOGY,
        "total_copies": 1,
        "published_year": 2024,
        "author_ids": [AUTHOR_ORWELL],
    }


def _future(days: int = 14) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# 1, 2, 3 — POST /books with no key / wrong key / correct key
# ---------------------------------------------------------------------------


def test_post_books_without_api_key_returns_401(client):
    r = client.post("/api/v1/books", json=_new_book_payload())
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_post_books_with_wrong_api_key_returns_401(client):
    r = client.post("/api/v1/books", json=_new_book_payload(), headers=WRONG_KEY)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_post_books_with_correct_api_key_returns_201(client, auth_headers):
    r = client.post("/api/v1/books", json=_new_book_payload(), headers=auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["title"] == "Auth Test Book"
    assert body["category"]["id"] == CAT_TECHNOLOGY


# ---------------------------------------------------------------------------
# 4 — PATCH and DELETE follow the same pattern
# ---------------------------------------------------------------------------


def test_patch_books_without_api_key_returns_401(client):
    r = client.patch("/api/v1/books/1", json={"title": "Renamed"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_patch_books_with_correct_api_key_returns_200(client, auth_headers):
    r = client.patch(
        "/api/v1/books/1", json={"title": "Renamed"}, headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed"


def test_delete_books_without_api_key_returns_401(client):
    # Create a book to delete (some seed books have active loans -> 409 not 401
    # when auth passes; use a fresh book to isolate the auth assertion).
    created = client.post(
        "/api/v1/books", json=_new_book_payload(), headers={"X-API-Key": "test-key-for-pytest"}
    ).json()
    r = client.delete(f"/api/v1/books/{created['id']}")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_delete_books_with_correct_api_key_returns_204(client, auth_headers):
    created = client.post(
        "/api/v1/books", json=_new_book_payload(), headers=auth_headers
    ).json()
    r = client.delete(f"/api/v1/books/{created['id']}", headers=auth_headers)
    assert r.status_code == 204


# ---------------------------------------------------------------------------
# 5, 6 — reads and health stay open
# ---------------------------------------------------------------------------


def test_get_books_works_without_api_key(client):
    r = client.get("/api/v1/books")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_health_endpoint_works_without_api_key(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "library": "open"}


# ---------------------------------------------------------------------------
# 7 — POST /loans without auth
# ---------------------------------------------------------------------------


def test_post_loans_without_api_key_returns_401(client):
    r = client.post(
        "/api/v1/loans",
        json={"member_id": 1, "book_id": 1, "due_date": _future()},
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# 8 — 401 body is the structured error shape, not a stack trace
# ---------------------------------------------------------------------------


def test_401_response_body_is_structured_error(client):
    r = client.post("/api/v1/books", json=_new_book_payload())
    body = r.json()
    assert set(body.keys()) == {"error"}, body
    assert set(body["error"].keys()) >= {"code", "message"}, body["error"]
    assert body["error"]["code"] == "unauthorized"
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    # No internal-detail/stack-trace leak.
    assert "Traceback" not in body["error"]["message"]
