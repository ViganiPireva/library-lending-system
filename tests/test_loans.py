"""Tests for the /loans endpoints — bodies, not just status codes."""
from datetime import date, timedelta

# Seed entity IDs (autoincrement starts at 1 with fresh in-memory DB).
ALICE_ID = 1           # active member
IAN_ID = 9             # inactive member (has historical returned loan)
BOOK_1984_ID = 1       # "1984", 5 copies, 0 active loans in seed
BOOK_ORYX_ID = 4       # "Oryx and Crake", 2 copies, 1 active loan in seed -> 1 available
BOOK_PALE_BLUE_ID = 10 # "Pale Blue Dot", 2 copies, 1 active loan in seed -> 1 available


def _future(days: int = 14) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# 1, 2 — POST /loans happy path + auth
# ---------------------------------------------------------------------------


def test_create_loan_happy_path_returns_201_with_active_status(client, auth_headers):
    due = _future(14)
    r = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_1984_ID, "due_date": due},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "active"
    assert body["loan_date"] == date.today().isoformat()
    assert body["due_date"] == due
    assert body["return_date"] is None
    assert body["member_id"] == ALICE_ID
    assert body["book_id"] == BOOK_1984_ID


def test_create_loan_without_auth_returns_401(client):
    r = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_1984_ID, "due_date": _future()},
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------------
# 3 — inactive member
# ---------------------------------------------------------------------------


def test_create_loan_for_inactive_member_returns_400_member_inactive(client, auth_headers):
    r = client.post(
        "/api/v1/loans",
        json={"member_id": IAN_ID, "book_id": BOOK_1984_ID, "due_date": _future()},
        headers=auth_headers,
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "member_inactive"


# ---------------------------------------------------------------------------
# 4 — no copies available (set up by borrowing all copies)
# ---------------------------------------------------------------------------


def test_create_loan_when_no_copies_available_returns_409(client, auth_headers):
    # Oryx and Crake: 2 copies, 1 active loan in seed -> 1 available. Borrow it
    # to exhaust availability, then a second attempt must fail.
    r1 = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_ORYX_ID, "due_date": _future()},
        headers=auth_headers,
    )
    assert r1.status_code == 201, r1.text

    r2 = client.post(
        "/api/v1/loans",
        json={"member_id": 2, "book_id": BOOK_ORYX_ID, "due_date": _future()},  # Bob
        headers=auth_headers,
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "no_copies_available"


# ---------------------------------------------------------------------------
# 5 — return an active loan
# ---------------------------------------------------------------------------


def test_return_active_loan_sets_return_date_and_status_returned(client, auth_headers):
    created = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_1984_ID, "due_date": _future()},
        headers=auth_headers,
    ).json()
    loan_id = created["id"]

    r = client.post(f"/api/v1/loans/{loan_id}/return", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["return_date"] == date.today().isoformat()
    assert body["status"] == "returned"


# ---------------------------------------------------------------------------
# 6 — already returned
# ---------------------------------------------------------------------------


def test_return_already_returned_loan_returns_409_already_returned(client, auth_headers):
    created = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_1984_ID, "due_date": _future()},
        headers=auth_headers,
    ).json()
    loan_id = created["id"]
    client.post(f"/api/v1/loans/{loan_id}/return", headers=auth_headers)

    r = client.post(f"/api/v1/loans/{loan_id}/return", headers=auth_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "already_returned"


# ---------------------------------------------------------------------------
# 7 — non-existent loan
# ---------------------------------------------------------------------------


def test_return_nonexistent_loan_returns_404(client, auth_headers):
    r = client.post("/api/v1/loans/99999/return", headers=auth_headers)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# 8, 9 — status filters return only matching loans
# ---------------------------------------------------------------------------


def test_status_overdue_filter_returns_only_unreturned_past_due(client):
    today = date.today()
    r = client.get("/api/v1/loans?status=overdue&page_size=100")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1, "seed should contain overdue loans on real today"
    for item in data["items"]:
        assert item["return_date"] is None, item
        assert date.fromisoformat(item["due_date"]) < today, item


def test_status_active_filter_returns_only_unreturned_not_past_due(client):
    today = date.today()
    r = client.get("/api/v1/loans?status=active&page_size=100")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    for item in data["items"]:
        assert item["return_date"] is None, item
        assert date.fromisoformat(item["due_date"]) >= today, item


# ---------------------------------------------------------------------------
# 10, 11 — member filter and filter composition
# ---------------------------------------------------------------------------


def test_member_id_filter_returns_only_that_members_loans(client):
    r = client.get(f"/api/v1/loans?member_id={ALICE_ID}&page_size=100")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 1
    for item in data["items"]:
        assert item["member_id"] == ALICE_ID, item


def test_member_id_and_status_compose_with_and(client):
    today = date.today()
    r = client.get(
        f"/api/v1/loans?member_id={ALICE_ID}&status=active&page_size=100"
    )
    assert r.status_code == 200
    data = r.json()
    for item in data["items"]:
        assert item["member_id"] == ALICE_ID, item
        assert item["return_date"] is None, item
        assert date.fromisoformat(item["due_date"]) >= today, item


# ---------------------------------------------------------------------------
# 12 — borrowing decreases availability
# ---------------------------------------------------------------------------


def test_borrowing_reduces_available_copies(client, auth_headers):
    # Pale Blue Dot: 2 copies, 1 active loan in seed -> appears in available_only.
    before = client.get(
        "/api/v1/books/search?available_only=true&page_size=100"
    ).json()
    before_ids = {it["id"] for it in before["items"]}
    assert BOOK_PALE_BLUE_ID in before_ids, "Pale Blue Dot should start as available"

    # Borrow the last copy.
    r = client.post(
        "/api/v1/loans",
        json={"member_id": ALICE_ID, "book_id": BOOK_PALE_BLUE_ID, "due_date": _future()},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text

    after = client.get(
        "/api/v1/books/search?available_only=true&page_size=100"
    ).json()
    after_ids = {it["id"] for it in after["items"]}
    assert BOOK_PALE_BLUE_ID not in after_ids, "Pale Blue Dot should now be fully booked"
