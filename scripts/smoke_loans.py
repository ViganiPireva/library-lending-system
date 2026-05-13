"""Smoke test for the loans router."""
import sys
from datetime import date, timedelta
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


today = date.today()
print(f"date.today() = {today.isoformat()}")
future = (today + timedelta(days=14)).isoformat()
past = (today - timedelta(days=14)).isoformat()

# Set up a fresh active member and an inactive member.
r = c.post("/api/v1/members", json={"full_name": "Loan Tester", "email": "lt@example.com"})
active_mid = r.json()["id"]

r = c.post(
    "/api/v1/members",
    json={"full_name": "Inactive Tester", "email": "it@example.com", "is_active": False},
)
inactive_mid = r.json()["id"]

# ---------- POST /loans ----------

# Happy path on 1984 (id=1, total_copies=5, only returned loans in seed)
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 1, "due_date": future},
)
check("create loan 201", r.status_code == 201, r.text)
body = r.json()
check("loan_date set to today", body["loan_date"] == today.isoformat())
check("return_date NULL", body["return_date"] is None)
check("status = active (due in future)", body["status"] == "active")
new_loan_id = body["id"]

# Inactive member → 400 with code member_inactive
r = c.post(
    "/api/v1/loans",
    json={"member_id": inactive_mid, "book_id": 1, "due_date": future},
)
check(
    "inactive member 400 + member_inactive",
    r.status_code == 400 and r.json()["error"]["code"] == "member_inactive",
    r.json(),
)

# Missing member → 404
r = c.post(
    "/api/v1/loans",
    json={"member_id": 99999, "book_id": 1, "due_date": future},
)
check("missing member 404", r.status_code == 404 and r.json()["error"]["code"] == "not_found")

# Missing book → 404
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 99999, "due_date": future},
)
check("missing book 404", r.status_code == 404 and r.json()["error"]["code"] == "not_found")

# Past due_date → 422 (schema validator)
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 1, "due_date": past},
)
check("past due_date 422", r.status_code == 422)

# Exhaust capacity on book 12 (Universe in a Nutshell, total_copies=2, 1 active in seed).
# Borrow once → now 2/2 active. Borrow again → 409 no_copies_available.
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 12, "due_date": future},
)
check("borrow filling capacity 201", r.status_code == 201)
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 12, "due_date": future},
)
check(
    "no copies available 409 + code",
    r.status_code == 409 and r.json()["error"]["code"] == "no_copies_available",
    r.json(),
)

# ---------- POST /loans/{id}/return ----------

r = c.post(f"/api/v1/loans/{new_loan_id}/return")
body = r.json()
check("return 200", r.status_code == 200)
check("return_date set to today", body["return_date"] == today.isoformat())
check("status = returned after return", body["status"] == "returned")

r = c.post(f"/api/v1/loans/{new_loan_id}/return")
check(
    "double-return 409 + already_returned",
    r.status_code == 409 and r.json()["error"]["code"] == "already_returned",
)

r = c.post("/api/v1/loans/99999/return")
check("return missing loan 404", r.status_code == 404)

# After returning that loan, capacity on book 1 frees up. Try borrow again succeeds → confirms availability check is live.
r = c.post(
    "/api/v1/loans",
    json={"member_id": active_mid, "book_id": 1, "due_date": future},
)
check("rebound borrow on returned book 201", r.status_code == 201)

# ---------- GET /loans ----------

r = c.get("/api/v1/loans?page_size=100")
data = r.json()
check("list returns wrapper", set(data) == {"items", "page", "page_size", "total", "total_pages"})
total_all = data["total"]
check("total > 0", total_all > 0)
check("total_pages = ceil(total/page_size)", data["total_pages"] == (total_all + 99) // 100)

# Filter by member_id (our test member)
r = c.get(f"/api/v1/loans?member_id={active_mid}&page_size=100")
data = r.json()
member_loans = data["items"]
check(
    "filter member_id only returns that member",
    all(item["member_id"] == active_mid for item in member_loans),
)

# Filter by status
for st in ("active", "returned", "overdue"):
    r = c.get(f"/api/v1/loans?status={st}&page_size=100")
    data = r.json()
    check(
        f"status={st} returns only {st}",
        all(item["status"] == st for item in data["items"]),
        [it["status"] for it in data["items"]][:5],
    )

# Compose filters: Alice (member 1) + status=overdue → 1 in seed (Pale Blue Dot)
r = c.get("/api/v1/loans?member_id=1&status=overdue&page_size=100")
data = r.json()
check(
    "compose member_id+status",
    data["total"] == 1 and all(it["status"] == "overdue" and it["member_id"] == 1 for it in data["items"]),
    data,
)

# Compose with book_id
r = c.get("/api/v1/loans?book_id=12&page_size=100")
data = r.json()
check("filter book_id", all(it["book_id"] == 12 for it in data["items"]))

# page > total_pages → empty items, NOT 404
r = c.get("/api/v1/loans?page=100&page_size=20")
data = r.json()
check(
    "page beyond total_pages returns empty items, 200",
    r.status_code == 200 and data["items"] == [] and data["page"] == 100,
    data,
)

# Empty result set still well-shaped (use absurd member_id)
r = c.get("/api/v1/loans?member_id=999999")
data = r.json()
check(
    "no matches => total 0, total_pages 0, items []",
    data["total"] == 0 and data["total_pages"] == 0 and data["items"] == [],
    data,
)

# Invalid status → 422
r = c.get("/api/v1/loans?status=foobar")
check("invalid status 422", r.status_code == 422)

# page_size cap
r = c.get("/api/v1/loans?page_size=200")
check("page_size>100 422", r.status_code == 422)

print()
print("FAILS:", fails)
sys.exit(0 if fails == 0 else 1)
