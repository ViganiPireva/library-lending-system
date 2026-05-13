"""Smoke test for GET /api/v1/books/search."""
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


# ---------- Sanity shape ----------
r = c.get("/api/v1/books/search")
check("search 200", r.status_code == 200)
data = r.json()
check(
    "wrapper shape",
    set(data) == {"items", "page", "page_size", "total", "total_pages"},
)
check("default total=21", data["total"] == 21)
check("default page_size=20", data["page_size"] == 20)
check("default total_pages = ceil(21/20) = 2", data["total_pages"] == 2)
check("default items embed category+authors",
      isinstance(data["items"][0]["category"], dict)
      and isinstance(data["items"][0]["authors"], list))

# ---------- q (partial, case-insensitive) ----------
r = c.get("/api/v1/books/search?q=cosmos").json()
check("q=cosmos -> 1 hit", r["total"] == 1 and r["items"][0]["title"] == "Cosmos")
r = c.get("/api/v1/books/search?q=COSMOS").json()
check("case-insensitive", r["total"] == 1)
r = c.get("/api/v1/books/search?q=the").json()
# Titles containing "the": The Handmaid's Tale, The Testaments, The Universe in a Nutshell,
# The Grand Design, The Bully Pulpit, The Pragmatic Programmer, The C Programming Language,
# The Innovators, A Brief History of Time, Leadership in Turbulent Times,
# 21 Lessons for the 21st Century
check("q=the -> many hits", r["total"] >= 8, r["total"])

# ---------- category_id ----------
r = c.get("/api/v1/books/search?category_id=3&page_size=100").json()  # Science
check("category Science -> 5 books", r["total"] == 5)
check("all are Science",
      all(it["category"]["id"] == 3 for it in r["items"]))

# ---------- author_id (M:N join) ----------
r = c.get("/api/v1/books/search?author_id=1&page_size=100").json()  # Orwell
check("author Orwell -> 2 books", r["total"] == 2)
check("Orwell among each book's authors",
      all(any(a["id"] == 1 for a in it["authors"]) for it in r["items"]))

# author 5 = Hawking — appears on Brief History, Universe in a Nutshell, Grand Design (3)
r = c.get("/api/v1/books/search?author_id=5&page_size=100").json()
check("author Hawking -> 3 books (incl. multi-author)", r["total"] == 3)
# author 6 = Mlodinow — co-author of Grand Design only
r = c.get("/api/v1/books/search?author_id=6&page_size=100").json()
check("author Mlodinow -> 1 book", r["total"] == 1 and r["items"][0]["title"] == "The Grand Design")

# ---------- available_only ----------
# The seed makes The Innovators fully booked (2/2). Other smoke scripts may
# fully-book additional titles during a sequential run, so don't hardcode the
# remaining count — instead verify the property: available is a strict subset
# of all books and excludes Innovators.
all_r = c.get("/api/v1/books/search?available_only=false&page_size=100").json()
avail_r = c.get("/api/v1/books/search?available_only=true&page_size=100").json()
all_titles = {it["title"] for it in all_r["items"]}
avail_titles = {it["title"] for it in avail_r["items"]}
check("available_only=false -> all 21", all_r["total"] == 21)
check("available_only is a subset of all books", avail_titles < all_titles,
      (len(avail_titles), len(all_titles)))
check("available_only total matches items length",
      avail_r["total"] == len(avail_titles))
check("Innovators (fully-booked in seed) excluded by available_only",
      "The Innovators" not in avail_titles)

# ---------- published_after / published_before ----------
r = c.get("/api/v1/books/search?published_after=2010&page_size=100").json()
# Books >=2010: Sapiens(2011), Homo Deus(2016), 21 Lessons(2018), Grand Design(2010),
# Leadership(2018), Bully Pulpit(2013), Clean Architecture(2017), The Innovators(2014),
# The Testaments(2019). That's 9.
check("published_after=2010 -> 9 books", r["total"] == 9, r["total"])
r = c.get("/api/v1/books/search?published_before=1990&page_size=100").json()
# Books <=1990: 1984(1949), Animal Farm(1945), Handmaid's Tale(1985), Cosmos(1980),
# Brief History(1988), C Programming Language(1988) = 6
check("published_before=1990 -> 6 books", r["total"] == 6, r["total"])
r = c.get("/api/v1/books/search?published_after=2000&published_before=2010&page_size=100").json()
# Year in [2000, 2010]: Oryx(2003), Universe in a Nutshell(2001), Grand Design(2010),
# Team of Rivals(2005), Clean Code(2008) = 5
check("year bounds compose", r["total"] == 5, r["total"])

# ---------- sort_by ----------
r = c.get("/api/v1/books/search?sort_by=title&sort_order=asc&page_size=100").json()
titles_asc = [it["title"] for it in r["items"]]
check("title asc sorted", titles_asc == sorted(titles_asc))

r = c.get("/api/v1/books/search?sort_by=title&sort_order=desc&page_size=100").json()
titles_desc = [it["title"] for it in r["items"]]
check("title desc sorted", titles_desc == sorted(titles_desc, reverse=True))

r = c.get("/api/v1/books/search?sort_by=published_year&sort_order=asc&page_size=100").json()
years = [it["published_year"] for it in r["items"]]
check("year asc sorted", years == sorted(years))

# Popularity sort: 1984 and Sapiens have 3 loans each (most all-time).
r = c.get("/api/v1/books/search?sort_by=popularity&sort_order=desc&page_size=5").json()
top_titles = {it["title"] for it in r["items"][:2]}
check("popularity desc top 2 = {1984, Sapiens}",
      top_titles == {"1984", "Sapiens"}, top_titles)

# Popularity asc: books with 1 loan or 0 (none have 0 actually).
r = c.get("/api/v1/books/search?sort_by=popularity&sort_order=asc&page_size=5").json()
check("popularity asc returns 5", len(r["items"]) == 5)

# ---------- Filters compose ----------
# Technology category + author Robert C. Martin (id=8) -> Clean Code & Clean Architecture
r = c.get("/api/v1/books/search?category_id=5&author_id=8&page_size=100").json()
check("compose category+author", r["total"] == 2)
check("compose result correct",
      {it["title"] for it in r["items"]} == {"Clean Code", "Clean Architecture"})

# author=Hawking + available_only — verify filters compose by checking the
# combined result equals the intersection of each filter applied alone.
hawking_all = c.get("/api/v1/books/search?author_id=5&page_size=100").json()
hawking_avail = c.get("/api/v1/books/search?author_id=5&available_only=true&page_size=100").json()
hawking_titles = {it["title"] for it in hawking_all["items"]}
combined_titles = {it["title"] for it in hawking_avail["items"]}
check("compose author+available_only",
      combined_titles == (hawking_titles & avail_titles),
      (sorted(combined_titles), sorted(hawking_titles & avail_titles)))

# Tight composition: q=clean, category=Technology, published_after=2010
r = c.get("/api/v1/books/search?q=clean&category_id=5&published_after=2010").json()
check("compose q+category+year", r["total"] == 1 and r["items"][0]["title"] == "Clean Architecture")

# ---------- Pagination ----------
r1 = c.get("/api/v1/books/search?page=1&page_size=5&sort_by=title&sort_order=asc").json()
r2 = c.get("/api/v1/books/search?page=2&page_size=5&sort_by=title&sort_order=asc").json()
check("page 1 has 5 items", len(r1["items"]) == 5)
check("page 2 has 5 items", len(r2["items"]) == 5)
check("pages disjoint",
      set(it["id"] for it in r1["items"]).isdisjoint(it["id"] for it in r2["items"]))
check("total_pages = ceil(21/5) = 5", r1["total_pages"] == 5)

# page > total_pages -> empty items, NOT 404
r = c.get("/api/v1/books/search?page=999&page_size=5")
check("page > total_pages 200", r.status_code == 200)
data = r.json()
check("page > total_pages items=[]", data["items"] == [])
check("page > total_pages preserves total", data["total"] == 21 and data["total_pages"] == 5)

# Filter that matches nothing
r = c.get("/api/v1/books/search?q=ZZZZNOMATCH").json()
check("no matches -> total 0, items []",
      r["total"] == 0 and r["total_pages"] == 0 and r["items"] == [])

# ---------- Invalid params ----------
r = c.get("/api/v1/books/search?sort_by=garbage")
check("bad sort_by 422", r.status_code == 422)
r = c.get("/api/v1/books/search?sort_order=sideways")
check("bad sort_order 422", r.status_code == 422)
r = c.get("/api/v1/books/search?page_size=200")
check("page_size>100 422", r.status_code == 422)

print()
print("FAILS:", fails)
sys.exit(0 if fails == 0 else 1)
