"""Wipe and repopulate the database with realistic sample data.

Idempotent: every run deletes all rows in FK-safe order and reinserts the same
data, so the final logical state is identical across runs. The schema itself
is managed by Alembic — run `alembic upgrade head` before seeding a fresh DB.

Usage:
    python -m scripts.seed
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

# Allow `python scripts/seed.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, func, select

from app.database import SessionLocal
from app.models import Author, Book, Category, Loan, Member, book_authors


TODAY = date(2026, 5, 11)  # fixed reference so loan states are stable across runs


# ---------------------------------------------------------------------------
# Source data
# ---------------------------------------------------------------------------

CATEGORIES = ["Fiction", "Non-Fiction", "Science", "History", "Technology"]

AUTHORS = [
    ("George Orwell", "United Kingdom"),
    ("Margaret Atwood", "Canada"),
    ("Yuval Noah Harari", "Israel"),
    ("Carl Sagan", "United States"),
    ("Stephen Hawking", "United Kingdom"),
    ("Leonard Mlodinow", "United States"),
    ("Doris Kearns Goodwin", "United States"),
    ("Robert C. Martin", "United States"),
    ("Andrew Hunt", "United States"),
    ("David Thomas", "United States"),
    ("Brian Kernighan", "Canada"),
    ("Dennis Ritchie", "United States"),
    ("Walter Isaacson", "United States"),
]

# (title, isbn, category, year, [author_names])
BOOKS = [
    ("1984", "9780451524935", "Fiction", 1949, ["George Orwell"]),
    ("Animal Farm", "9780451526342", "Fiction", 1945, ["George Orwell"]),
    ("The Handmaid's Tale", "9780385490818", "Fiction", 1985, ["Margaret Atwood"]),
    ("Oryx and Crake", "9780385721677", "Fiction", 2003, ["Margaret Atwood"]),
    ("The Testaments", "9780385543781", "Fiction", 2019, ["Margaret Atwood"]),
    ("Sapiens", "9780062316097", "Non-Fiction", 2011, ["Yuval Noah Harari"]),
    ("Homo Deus", "9780062464316", "Non-Fiction", 2016, ["Yuval Noah Harari"]),
    ("21 Lessons for the 21st Century", "9780525512172", "Non-Fiction", 2018, ["Yuval Noah Harari"]),
    ("Cosmos", "9780345539434", "Science", 1980, ["Carl Sagan"]),
    ("Pale Blue Dot", "9780345376596", "Science", 1994, ["Carl Sagan"]),
    ("A Brief History of Time", "9780553380163", "Science", 1988, ["Stephen Hawking"]),
    ("The Universe in a Nutshell", "9780553802023", "Science", 2001, ["Stephen Hawking"]),
    (
        "The Grand Design",
        "9780553805376",
        "Science",
        2010,
        ["Stephen Hawking", "Leonard Mlodinow"],
    ),
    ("Team of Rivals", "9780743270755", "History", 2005, ["Doris Kearns Goodwin"]),
    (
        "Leadership in Turbulent Times",
        "9781476795928",
        "History",
        2018,
        ["Doris Kearns Goodwin"],
    ),
    ("The Bully Pulpit", "9781416547860", "History", 2013, ["Doris Kearns Goodwin"]),
    ("Clean Code", "9780132350884", "Technology", 2008, ["Robert C. Martin"]),
    ("Clean Architecture", "9780134494166", "Technology", 2017, ["Robert C. Martin"]),
    (
        "The Pragmatic Programmer",
        "9780201616224",
        "Technology",
        1999,
        ["Andrew Hunt", "David Thomas"],
    ),
    (
        "The C Programming Language",
        "9780131103627",
        "Technology",
        1988,
        ["Brian Kernighan", "Dennis Ritchie"],
    ),
    ("The Innovators", "9781476708706", "Technology", 2014, ["Walter Isaacson"]),
]

# total_copies per title — kept here so the structured data stays readable above.
TOTAL_COPIES = {
    "1984": 5,
    "Animal Farm": 4,
    "The Handmaid's Tale": 3,
    "Oryx and Crake": 2,
    "The Testaments": 2,
    "Sapiens": 6,
    "Homo Deus": 4,
    "21 Lessons for the 21st Century": 3,
    "Cosmos": 3,
    "Pale Blue Dot": 2,
    "A Brief History of Time": 5,
    "The Universe in a Nutshell": 2,
    "The Grand Design": 2,
    "Team of Rivals": 3,
    "Leadership in Turbulent Times": 2,
    "The Bully Pulpit": 2,
    "Clean Code": 4,
    "Clean Architecture": 3,
    "The Pragmatic Programmer": 4,
    "The C Programming Language": 3,
    "The Innovators": 2,
}

# (full_name, email, join_date_offset_days_before_today, is_active)
MEMBERS = [
    ("Alice Johnson", "alice.johnson@example.com", 720, True),
    ("Bob Smith", "bob.smith@example.com", 650, True),
    ("Charlie Brown", "charlie.brown@example.com", 540, True),
    ("Diana Prince", "diana.prince@example.com", 500, True),
    ("Ethan Hunt", "ethan.hunt@example.com", 430, True),
    ("Fiona Apple", "fiona.apple@example.com", 380, True),
    ("George Costanza", "george.costanza@example.com", 300, True),
    ("Hannah Montana", "hannah.montana@example.com", 270, True),
    ("Ian Malcolm", "ian.malcolm@example.com", 900, False),
    ("Julia Roberts", "julia.roberts@example.com", 200, True),
    ("Kevin Hart", "kevin.hart@example.com", 800, False),
    ("Laura Palmer", "laura.palmer@example.com", 150, True),
]

# Loan plan — chosen so:
#   - Alice (7) and Bob (6) are the clear top borrowers
#   - others have a tail of 1-4 loans
#   - mix of returned / active / overdue across members
#   - inactive Ian has a historical returned loan (allowed)
# Each entry: (member_name, book_title, loan_offset_days_ago, due_offset_days_from_loan, returned_offset_days_ago_or_None)
LOANS = [
    # Alice — 7 loans (4 returned, 2 active, 1 overdue)
    ("Alice Johnson", "1984", 180, 14, 170),
    ("Alice Johnson", "Sapiens", 150, 21, 135),
    ("Alice Johnson", "Cosmos", 120, 14, 110),
    ("Alice Johnson", "Clean Code", 90, 21, 75),
    ("Alice Johnson", "Animal Farm", 5, 14, None),       # active
    ("Alice Johnson", "Homo Deus", 3, 21, None),         # active
    ("Alice Johnson", "Pale Blue Dot", 40, 21, None),    # overdue (due 19d ago)

    # Bob — 6 loans (3 returned, 1 active, 2 overdue)
    ("Bob Smith", "A Brief History of Time", 200, 14, 190),
    ("Bob Smith", "Team of Rivals", 160, 21, 145),
    ("Bob Smith", "The Pragmatic Programmer", 100, 14, 90),
    ("Bob Smith", "The C Programming Language", 7, 21, None),   # active
    ("Bob Smith", "Clean Architecture", 50, 14, None),          # overdue
    ("Bob Smith", "The Innovators", 35, 21, None),              # overdue (due 14d ago)

    # Charlie — 4 loans
    ("Charlie Brown", "1984", 130, 14, 120),
    ("Charlie Brown", "The Handmaid's Tale", 80, 21, 65),
    ("Charlie Brown", "The Universe in a Nutshell", 4, 14, None),    # active
    ("Charlie Brown", "The Bully Pulpit", 45, 21, None),             # overdue

    # Diana — 3 loans (2 returned, 1 active)
    ("Diana Prince", "Sapiens", 220, 21, 200),
    ("Diana Prince", "Team of Rivals", 95, 14, 80),
    ("Diana Prince", "Oryx and Crake", 6, 21, None),             # active

    # Ethan — 3 loans (1 returned, 1 active, 1 overdue)
    ("Ethan Hunt", "Cosmos", 110, 14, 100),
    ("Ethan Hunt", "Clean Code", 2, 21, None),                   # active
    ("Ethan Hunt", "Leadership in Turbulent Times", 30, 14, None),  # overdue

    # Fiona — 2 loans (1 returned, 1 active)
    ("Fiona Apple", "The Testaments", 70, 21, 55),
    ("Fiona Apple", "21 Lessons for the 21st Century", 8, 14, None),  # active

    # George — 2 loans (1 returned, 1 overdue)
    ("George Costanza", "Animal Farm", 140, 14, 130),
    ("George Costanza", "The Grand Design", 25, 14, None),          # overdue (due 11d ago)

    # Hannah — 2 loans (both returned)
    ("Hannah Montana", "Sapiens", 60, 21, 45),
    ("Hannah Montana", "Homo Deus", 30, 21, 12),

    # Julia — 1 loan (active)
    ("Julia Roberts", "The Innovators", 1, 21, None),

    # Laura — 1 loan (returned)
    ("Laura Palmer", "1984", 50, 14, 38),

    # Ian (inactive) — 1 historical returned loan
    ("Ian Malcolm", "A Brief History of Time", 400, 21, 385),
]


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_database(db) -> None:
    """Insert sample data into an existing Session.

    The caller is responsible for committing. Assumes empty tables on entry —
    use `seed()` from the CLI for the wipe-and-reseed flow; tests pass in a
    freshly created in-memory engine.
    """
    # Categories
    categories_by_name: dict[str, Category] = {}
    for name in CATEGORIES:
        cat = Category(name=name)
        db.add(cat)
        categories_by_name[name] = cat
    db.flush()

    # Authors
    authors_by_name: dict[str, Author] = {}
    for full_name, country in AUTHORS:
        a = Author(full_name=full_name, country=country)
        db.add(a)
        authors_by_name[full_name] = a
    db.flush()

    # Members
    members_by_name: dict[str, Member] = {}
    for full_name, email, join_offset, is_active in MEMBERS:
        m = Member(
            full_name=full_name,
            email=email,
            join_date=TODAY - timedelta(days=join_offset),
            is_active=is_active,
        )
        db.add(m)
        members_by_name[full_name] = m
    db.flush()

    # Books (with author M:N relationship)
    books_by_title: dict[str, Book] = {}
    for title, isbn, category_name, year, author_names in BOOKS:
        b = Book(
            title=title,
            isbn=isbn,
            category_id=categories_by_name[category_name].id,
            total_copies=TOTAL_COPIES[title],
            published_year=year,
        )
        b.authors = [authors_by_name[n] for n in author_names]
        db.add(b)
        books_by_title[title] = b
    db.flush()

    # Loans
    for member_name, book_title, loan_offset, due_offset, return_offset in LOANS:
        loan_date = TODAY - timedelta(days=loan_offset)
        due_date = loan_date + timedelta(days=due_offset)
        return_date = (
            TODAY - timedelta(days=return_offset) if return_offset is not None else None
        )
        ln = Loan(
            member_id=members_by_name[member_name].id,
            book_id=books_by_title[book_title].id,
            loan_date=loan_date,
            due_date=due_date,
            return_date=return_date,
        )
        db.add(ln)
    db.flush()


def seed() -> None:
    print("Wiping existing data...")
    with SessionLocal() as db:
        # FK-safe truncation order. SQLite doesn't enforce FK ondelete cascades
        # unless PRAGMA foreign_keys=ON, so we delete dependents explicitly
        # rather than relying on CASCADE from the books/authors deletes.
        db.execute(delete(Loan))
        db.execute(delete(book_authors))
        db.execute(delete(Book))
        db.execute(delete(Author))
        db.execute(delete(Member))
        db.execute(delete(Category))
        db.commit()

        seed_database(db)
        db.commit()

        # Summary
        counts = {
            "categories": db.scalar(select(func.count()).select_from(Category)),
            "authors": db.scalar(select(func.count()).select_from(Author)),
            "members": db.scalar(select(func.count()).select_from(Member)),
            "books": db.scalar(select(func.count()).select_from(Book)),
            "loans": db.scalar(select(func.count()).select_from(Loan)),
        }
        active_loans = db.scalar(
            select(func.count()).select_from(Loan).where(Loan.return_date.is_(None))
        )
        overdue_loans = db.scalar(
            select(func.count())
            .select_from(Loan)
            .where(Loan.return_date.is_(None), Loan.due_date < TODAY)
        )
        returned_loans = counts["loans"] - active_loans
        currently_active = active_loans - overdue_loans

        print("\nSeed complete. Row counts:")
        for k, v in counts.items():
            print(f"  {k:<11} {v}")
        print(f"\nLoan breakdown (reference date {TODAY.isoformat()}):")
        print(f"  returned   {returned_loans}")
        print(f"  active     {currently_active}")
        print(f"  overdue    {overdue_loans}")


if __name__ == "__main__":
    seed()
