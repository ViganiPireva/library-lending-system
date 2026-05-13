"""Smoke test for health + members/authors/categories/books CRUD via TestClient."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
fails = 0


def check(label, cond, extra=None):
    global fails
    if cond:
        print("PASS", label)
    else:
        fails += 1
        print("FAIL", label, extra or "")


# ---------- HEALTH ----------
r = c.get("/api/v1/health")
check("health 200", r.status_code == 200)
check("health exact body", r.json() == {"status": "ok", "library": "open"}, r.json())
r = c.get("/health")
check("health requires /api/v1 prefix", r.status_code == 404)

# ---------- CATEGORIES ----------
r = c.get("/api/v1/categories?page=1&page_size=3")
check("categories list 200", r.status_code == 200 and len(r.json()) <= 3)

r = c.get("/api/v1/categories/1")
check("category get 200", r.status_code == 200 and r.json()["id"] == 1)

r = c.get("/api/v1/categories/9999")
check(
    "category get 404 structured",
    r.status_code == 404 and r.json()["error"]["code"] == "not_found",
)

r = c.post("/api/v1/categories", json={"name": "Fiction"})
check("category dup name 409", r.status_code == 409 and r.json()["error"]["code"] == "conflict")

r = c.post("/api/v1/categories", json={"name": "Philosophy"})
check("category create 201", r.status_code == 201 and r.json()["name"] == "Philosophy")
new_cat_id = r.json()["id"]

r = c.patch(f"/api/v1/categories/{new_cat_id}", json={"name": "Philosophy & Ethics"})
check("category patch 200", r.status_code == 200 and r.json()["name"] == "Philosophy & Ethics")

r = c.delete(f"/api/v1/categories/{new_cat_id}")
check("category delete 204", r.status_code == 204)

r = c.delete("/api/v1/categories/1")
check(
    "category delete with books 409",
    r.status_code == 409 and r.json()["error"]["code"] == "conflict",
)

# ---------- AUTHORS ----------
r = c.get("/api/v1/authors?page_size=5")
check("authors list 200", r.status_code == 200 and len(r.json()) == 5)

r = c.get("/api/v1/authors/9999")
check("author get 404", r.status_code == 404)

r = c.post("/api/v1/authors", json={"full_name": "Ada Lovelace", "country": "United Kingdom"})
check("author create 201", r.status_code == 201)
new_author_id = r.json()["id"]

r = c.patch(f"/api/v1/authors/{new_author_id}", json={"country": "England"})
check("author patch 200", r.status_code == 200 and r.json()["country"] == "England")

r = c.delete(f"/api/v1/authors/{new_author_id}")
check("author delete 204", r.status_code == 204)

r = c.delete("/api/v1/authors/1")
check("author delete with books 409", r.status_code == 409)

# ---------- MEMBERS ----------
r = c.get("/api/v1/members?page=2&page_size=5")
check("members list page=2", r.status_code == 200 and len(r.json()) == 5)

r = c.post("/api/v1/members", json={"full_name": "Test User", "email": "test@example.com"})
check("member create 201 default is_active", r.status_code == 201 and r.json()["is_active"] is True)
new_mem_id = r.json()["id"]
check("member create sets join_date", "join_date" in r.json())

r = c.post("/api/v1/members", json={"full_name": "Dup", "email": "test@example.com"})
check("member dup email 409", r.status_code == 409)

r = c.post("/api/v1/members", json={"full_name": "Bad", "email": "not-an-email"})
check("member bad email 422", r.status_code == 422)

r = c.patch(f"/api/v1/members/{new_mem_id}", json={"is_active": False})
check("member patch is_active", r.status_code == 200 and r.json()["is_active"] is False)

r = c.delete(f"/api/v1/members/{new_mem_id}")
check("member delete (no loans) 204", r.status_code == 204)

r = c.delete("/api/v1/members/1")
check(
    "member delete with active loans 409",
    r.status_code == 409 and r.json()["error"]["code"] == "conflict",
    r.json(),
)
print("  member-409 message:", r.json()["error"]["message"])

# ---------- BOOKS ----------
r = c.get("/api/v1/books?page=1&page_size=3")
body = r.json()
check("books list 200", r.status_code == 200)
check("books embed category dict", isinstance(body[0]["category"], dict))
check("books embed authors list", isinstance(body[0]["authors"], list))

r = c.get("/api/v1/books/13")
check("book embed 2 authors (Grand Design)", len(r.json()["authors"]) == 2)

r = c.get("/api/v1/books/9999")
check("book get 404", r.status_code == 404)

r = c.post(
    "/api/v1/books",
    json={
        "title": "Test Title",
        "isbn": "9999999999999",
        "category_id": 1,
        "total_copies": 2,
        "published_year": 2024,
        "author_ids": [1, 2],
    },
)
check("book create 201", r.status_code == 201)
new_book = r.json()
new_book_id = new_book["id"]
check("book create embeds 2 authors", len(new_book["authors"]) == 2)
check("book create embeds category", new_book["category"]["id"] == 1)

r = c.post(
    "/api/v1/books",
    json={
        "title": "X",
        "isbn": "9999999999999",
        "category_id": 1,
        "total_copies": 1,
        "published_year": 2024,
        "author_ids": [1],
    },
)
check("book dup isbn 409", r.status_code == 409)

r = c.post(
    "/api/v1/books",
    json={
        "title": "X",
        "isbn": "8888888888888",
        "category_id": 1,
        "total_copies": 1,
        "published_year": 2024,
        "author_ids": [9999],
    },
)
check("book bad author 400", r.status_code == 400)

r = c.post(
    "/api/v1/books",
    json={
        "title": "X",
        "isbn": "7777777777777",
        "category_id": 9999,
        "total_copies": 1,
        "published_year": 2024,
        "author_ids": [1],
    },
)
check("book bad category 400", r.status_code == 400)

r = c.post(
    "/api/v1/books",
    json={
        "title": "X",
        "isbn": "6666666666666",
        "category_id": 1,
        "total_copies": -1,
        "published_year": 2024,
        "author_ids": [1],
    },
)
check("book negative copies 422", r.status_code == 422)

r = c.patch(f"/api/v1/books/{new_book_id}", json={"author_ids": [3]})
check(
    "book patch authors replaces M:N",
    r.status_code == 200 and [a["id"] for a in r.json()["authors"]] == [3],
)

r = c.patch(f"/api/v1/books/{new_book_id}", json={"total_copies": 9})
check(
    "book patch partial keeps other fields",
    r.status_code == 200
    and r.json()["total_copies"] == 9
    and r.json()["authors"][0]["id"] == 3,
)

r = c.delete(f"/api/v1/books/{new_book_id}")
check("book delete 204", r.status_code == 204)

# Book 2 (Animal Farm) has an active loan from Alice in the seed.
r = c.delete("/api/v1/books/2")
check("book delete with active loans 409", r.status_code == 409)
print("  book-409 message:", r.json()["error"]["message"])

r = c.get("/api/v1/books?page_size=500")
check("page_size > 100 rejected (422)", r.status_code == 422)

print()
print("FAILS:", fails)
sys.exit(0 if fails == 0 else 1)
