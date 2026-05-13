"""Tests for /books/search and /books/{id}/loan-history."""
from datetime import date, timedelta

# Seed reference IDs (autoincrement from 1).
CAT_SCIENCE = 3
CAT_TECHNOLOGY = 5
AUTHOR_HAWKING = 5    # 3 books: Brief History, Universe in a Nutshell, Grand Design
AUTHOR_MARTIN = 8     # 2 books: Clean Code, Clean Architecture
BOOK_1984_ID = 1
BOOK_PALE_BLUE_ID = 10
BOOK_INNOVATORS_ID = 21  # fully booked in seed


def _future(days: int = 14) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------
# 1 — defaults
# ---------------------------------------------------------------------------


def test_search_with_no_filters_returns_paginated_books_with_embedded_relations(client):
    r = client.get("/api/v1/books/search")
    assert r.status_code == 200
    data = r.json()
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert data["total"] == 21  # seed inserts 21 books
    assert isinstance(data["items"], list) and len(data["items"]) > 0
    first = data["items"][0]
    assert "category" in first
    assert isinstance(first.get("authors", []), list) and len(first["authors"]) >= 1
    assert "full_name" in first["authors"][0]


# ---------------------------------------------------------------------------
# 2 — case-insensitive partial title match
# ---------------------------------------------------------------------------


def test_q_does_case_insensitive_partial_title_match(client):
    r = client.get("/api/v1/books/search?q=CLEAN")
    data = r.json()
    titles = {it["title"] for it in data["items"]}
    assert titles == {"Clean Code", "Clean Architecture"}, titles


# ---------------------------------------------------------------------------
# 3 — category_id
# ---------------------------------------------------------------------------


def test_category_id_returns_only_books_in_that_category(client):
    r = client.get(f"/api/v1/books/search?category_id={CAT_SCIENCE}&page_size=100")
    data = r.json()
    assert data["total"] == 5  # Science has 5 books in seed
    for item in data["items"]:
        assert item["category"]["id"] == CAT_SCIENCE, item


# ---------------------------------------------------------------------------
# 4 — author_id (M:N join)
# ---------------------------------------------------------------------------


def test_author_id_returns_books_linked_through_M_to_N(client):
    r = client.get(f"/api/v1/books/search?author_id={AUTHOR_HAWKING}&page_size=100")
    data = r.json()
    titles = {it["title"] for it in data["items"]}
    assert titles == {
        "A Brief History of Time",
        "The Universe in a Nutshell",
        "The Grand Design",
    }, titles
    for item in data["items"]:
        author_ids = {a["id"] for a in item["authors"]}
        assert AUTHOR_HAWKING in author_ids, item


# ---------------------------------------------------------------------------
# 5 — available_only excludes fully-borrowed
# ---------------------------------------------------------------------------


def test_available_only_excludes_fully_borrowed_book(client, auth_headers):
    # Pale Blue Dot starts available. Borrow the last copy to fully book it.
    before = client.get("/api/v1/books/search?available_only=true&page_size=100").json()
    assert BOOK_PALE_BLUE_ID in {it["id"] for it in before["items"]}

    client.post(
        "/api/v1/loans",
        json={"member_id": 1, "book_id": BOOK_PALE_BLUE_ID, "due_date": _future()},
        headers=auth_headers,
    ).raise_for_status()

    after = client.get("/api/v1/books/search?available_only=true&page_size=100").json()
    assert BOOK_PALE_BLUE_ID not in {it["id"] for it in after["items"]}
    # And The Innovators (fully booked in seed) is never present.
    assert BOOK_INNOVATORS_ID not in {it["id"] for it in after["items"]}


# ---------------------------------------------------------------------------
# 6 — published_after / published_before are inclusive
# ---------------------------------------------------------------------------


def test_published_after_and_before_filter_inclusively_by_year(client):
    r = client.get("/api/v1/books/search?published_after=2010&page_size=100").json()
    assert r["total"] == 9
    for item in r["items"]:
        assert item["published_year"] >= 2010, item

    r = client.get("/api/v1/books/search?published_before=1990&page_size=100").json()
    assert r["total"] == 6
    for item in r["items"]:
        assert item["published_year"] <= 1990, item

    # Inclusive boundary: 2010 (The Grand Design) should be in the after=2010 set.
    after = client.get("/api/v1/books/search?published_after=2010&page_size=100").json()
    assert "The Grand Design" in {it["title"] for it in after["items"]}


# ---------------------------------------------------------------------------
# 7 — filter composition with AND
# ---------------------------------------------------------------------------


def test_q_category_author_compose_with_and(client):
    # "clean" + Technology + Robert C. Martin -> Clean Code, Clean Architecture
    r = client.get(
        "/api/v1/books/search"
        f"?q=clean&category_id={CAT_TECHNOLOGY}&author_id={AUTHOR_MARTIN}&page_size=100"
    ).json()
    titles = {it["title"] for it in r["items"]}
    assert titles == {"Clean Code", "Clean Architecture"}, titles


# ---------------------------------------------------------------------------
# 8 — sort_by=popularity desc
# ---------------------------------------------------------------------------


def test_sort_by_popularity_desc_orders_by_all_time_loan_count(client):
    r = client.get(
        "/api/v1/books/search?sort_by=popularity&sort_order=desc&page_size=3"
    ).json()
    # From seed:
    #   1984 (id=1, 3 loans), Sapiens (id=6, 3 loans), Animal Farm (id=2, 2 loans)
    # Ties on popularity break by Book.id ASC.
    top3 = [it["title"] for it in r["items"]]
    assert top3 == ["1984", "Sapiens", "Animal Farm"], top3


# ---------------------------------------------------------------------------
# 9 — sort_by=title asc
# ---------------------------------------------------------------------------


def test_sort_by_title_asc_returns_alphabetical_order(client):
    r = client.get(
        "/api/v1/books/search?sort_by=title&sort_order=asc&page_size=100"
    ).json()
    titles = [it["title"] for it in r["items"]]
    assert titles == sorted(titles), titles


# ---------------------------------------------------------------------------
# 10 — pagination is consistent across pages
# ---------------------------------------------------------------------------


def test_pagination_pages_do_not_overlap(client):
    p1 = client.get("/api/v1/books/search?page=1&page_size=5").json()
    p2 = client.get("/api/v1/books/search?page=2&page_size=5").json()
    assert len(p1["items"]) == 5
    assert len(p2["items"]) == 5
    ids1 = [it["id"] for it in p1["items"]]
    ids2 = [it["id"] for it in p2["items"]]
    assert set(ids1).isdisjoint(set(ids2)), (ids1, ids2)
    # p2 starts at the 6th unique item under the same sort.
    all_first_10 = client.get(
        "/api/v1/books/search?page=1&page_size=10"
    ).json()["items"]
    assert [it["id"] for it in all_first_10] == ids1 + ids2


# ---------------------------------------------------------------------------
# 11 — page beyond total_pages
# ---------------------------------------------------------------------------


def test_page_beyond_total_pages_returns_200_with_empty_items(client):
    r = client.get("/api/v1/books/search?page=999&page_size=20")
    assert r.status_code == 200
    data = r.json()
    assert data["items"] == []
    assert data["total"] == 21  # total preserved
    assert data["page"] == 999


# ---------------------------------------------------------------------------
# 12, 13 — input validation
# ---------------------------------------------------------------------------


def test_page_size_over_100_returns_422(client):
    r = client.get("/api/v1/books/search?page_size=200")
    assert r.status_code == 422


def test_invalid_sort_by_returns_422(client):
    r = client.get("/api/v1/books/search?sort_by=random")
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# 14, 15, 16 — loan history
# ---------------------------------------------------------------------------


def test_loan_history_returns_paginated_loans_ordered_by_date_desc(client):
    r = client.get(f"/api/v1/books/{BOOK_1984_ID}/loan-history")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] >= 3
    # All loan_date values come back as ISO strings; verify DESC ordering.
    loan_dates = [date.fromisoformat(it["loan_date"]) for it in data["items"]]
    assert loan_dates == sorted(loan_dates, reverse=True), loan_dates
    # member_name is joined inline, not lazy-loaded.
    for item in data["items"]:
        assert isinstance(item["member_name"], str) and item["member_name"], item
        assert "status" in item
        assert item["status"] in {"active", "returned", "overdue"}


def test_loan_history_for_unknown_book_returns_404(client):
    r = client.get("/api/v1/books/99999/loan-history")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_loan_history_page_beyond_returns_empty_items_with_total(client):
    r = client.get(f"/api/v1/books/{BOOK_1984_ID}/loan-history?page=999&page_size=20")
    assert r.status_code == 200
    data = r.json()
    assert data["items"] == []
    # Re-fetch page 1 to know the real total.
    real_total = client.get(
        f"/api/v1/books/{BOOK_1984_ID}/loan-history"
    ).json()["total"]
    assert data["total"] == real_total
