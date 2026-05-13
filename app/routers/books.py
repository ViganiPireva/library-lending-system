from datetime import date
from math import ceil
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import schemas as s
from ..auth import verify_api_key
from ..database import get_db
from ..models import Author, Book, Category, Loan, Member, book_authors

router = APIRouter(prefix="/books", tags=["books"])


def _book_select():
    """Base select with eager loading of category + authors (avoids N+1)."""
    return select(Book).options(
        joinedload(Book.category),
        selectinload(Book.authors),
    )


def _load_book(db: Session, book_id: int) -> Book | None:
    stmt = _book_select().where(Book.id == book_id)
    return db.execute(stmt).scalar_one_or_none()


def _resolve_authors(db: Session, ids: list[int]) -> list[Author]:
    authors = db.execute(select(Author).where(Author.id.in_(ids))).scalars().all()
    found = {a.id for a in authors}
    missing = [aid for aid in ids if aid not in found]
    if missing:
        raise HTTPException(
            status_code=400, detail=f"Author(s) not found: {missing}"
        )
    return authors


@router.get("", response_model=list[s.BookRead])
def list_books(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = _book_select().order_by(Book.id).offset(offset).limit(page_size)
    return db.execute(stmt).scalars().all()


def _apply_book_filters(
    stmt,
    *,
    q: Optional[str],
    category_id: Optional[int],
    author_id: Optional[int],
    available_only: bool,
    published_after: Optional[int],
    published_before: Optional[int],
):
    """Apply identical WHERE/JOIN filters to either the items or count statement."""
    if q:
        # Portable case-insensitive partial match: works on SQLite and Postgres.
        stmt = stmt.where(func.lower(Book.title).like(f"%{q.lower()}%"))
    if category_id is not None:
        stmt = stmt.where(Book.category_id == category_id)
    if published_after is not None:
        stmt = stmt.where(Book.published_year >= published_after)
    if published_before is not None:
        stmt = stmt.where(Book.published_year <= published_before)
    if author_id is not None:
        # INNER JOIN through book_authors. The composite PK (book_id, author_id)
        # guarantees at most one row per (book, author), so the join never
        # duplicates books even before DISTINCT/GROUP BY is applied.
        stmt = stmt.join(
            book_authors, book_authors.c.book_id == Book.id
        ).where(book_authors.c.author_id == author_id)
    if available_only:
        # Correlated subquery: active-loan count per book; available iff
        # total_copies > active_loan_count.
        active_loans_subq = (
            select(func.count())
            .select_from(Loan)
            .where(Loan.book_id == Book.id, Loan.return_date.is_(None))
            .correlate(Book)
            .scalar_subquery()
        )
        stmt = stmt.where(Book.total_copies > active_loans_subq)
    return stmt


@router.get("/search", response_model=s.BookSearchResponse)
def search_books(
    q: Optional[str] = Query(None, description="Partial, case-insensitive title match"),
    category_id: Optional[int] = Query(None),
    author_id: Optional[int] = Query(None),
    available_only: bool = Query(False),
    published_after: Optional[int] = Query(None),
    published_before: Optional[int] = Query(None),
    sort_by: Literal["title", "published_year", "popularity"] = Query("title"),
    sort_order: Literal["asc", "desc"] = Query("asc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Search books with composable filters and pagination.

    Query strategy:
      * All filters (q, category_id, author_id, available_only, year bounds) are
        composed with AND. `author_id` is applied as an INNER JOIN on
        ``book_authors``; ``available_only`` uses a correlated scalar subquery
        counting active loans per book.
      * `total` is computed by a parallel COUNT(DISTINCT books.id) query
        carrying the exact same JOINs/WHEREs as the items query (no sort, no
        eager-load options). DISTINCT is defensive: with the composite-PK join
        rule above, the count is already unique, but DISTINCT keeps the count
        correct if more M:N joins are ever added.
      * `popularity` sort LEFT OUTER JOINs a ``(book_id, COUNT(*))`` subquery
        over the loans table (all-time loans: returned + active). COALESCE-to-0
        keeps books with zero loans in the result set.
      * Eager loading uses ``joinedload(Book.category)`` (M:1, no row blow-up)
        and ``selectinload(Book.authors)`` (separate query, also avoids row
        blow-up). The items list serializes with 2 SELECTs total
        (books-with-category, then authors).
      * If ``page > total_pages`` we return 200 with empty items and the real
        total/total_pages — never 404.
    """
    filter_kwargs = dict(
        q=q,
        category_id=category_id,
        author_id=author_id,
        available_only=available_only,
        published_after=published_after,
        published_before=published_before,
    )

    count_stmt = _apply_book_filters(
        select(func.count(func.distinct(Book.id))).select_from(Book), **filter_kwargs
    )
    total = db.scalar(count_stmt) or 0
    total_pages = ceil(total / page_size) if total > 0 else 0

    if total == 0 or page > total_pages:
        return s.BookSearchResponse(
            items=[],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    items_stmt = _apply_book_filters(
        select(Book).options(
            joinedload(Book.category),
            selectinload(Book.authors),
        ),
        **filter_kwargs,
    )

    direction = desc if sort_order == "desc" else asc
    if sort_by == "popularity":
        pop_subq = (
            select(
                Loan.book_id.label("book_id"),
                func.count().label("loan_count"),
            )
            .group_by(Loan.book_id)
            .subquery()
        )
        popularity = func.coalesce(pop_subq.c.loan_count, 0)
        items_stmt = (
            items_stmt.outerjoin(pop_subq, pop_subq.c.book_id == Book.id)
            .order_by(direction(popularity), Book.id)
        )
    elif sort_by == "published_year":
        items_stmt = items_stmt.order_by(direction(Book.published_year), Book.id)
    else:  # title
        items_stmt = items_stmt.order_by(direction(Book.title), Book.id)

    offset = (page - 1) * page_size
    items_stmt = items_stmt.offset(offset).limit(page_size)
    books = list(db.execute(items_stmt).scalars().all())

    return s.BookSearchResponse(
        items=[s.BookRead.model_validate(b) for b in books],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )


@router.get("/{book_id}", response_model=s.BookRead)
def get_book(book_id: int, db: Session = Depends(get_db)):
    book = _load_book(db, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail=f"Book {book_id} not found")
    return book


@router.post(
    "",
    response_model=s.BookRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_book(payload: s.BookCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Book).where(Book.isbn == payload.isbn)):
        raise HTTPException(
            status_code=409, detail=f"Book with ISBN '{payload.isbn}' already exists"
        )
    if payload.category_id is not None and db.get(Category, payload.category_id) is None:
        raise HTTPException(
            status_code=400, detail=f"Category {payload.category_id} does not exist"
        )

    authors = _resolve_authors(db, payload.author_ids)

    book = Book(
        title=payload.title,
        isbn=payload.isbn,
        category_id=payload.category_id,
        total_copies=payload.total_copies,
        published_year=payload.published_year,
    )
    book.authors = authors
    db.add(book)
    db.commit()

    return _load_book(db, book.id)


@router.patch(
    "/{book_id}",
    response_model=s.BookRead,
    dependencies=[Depends(verify_api_key)],
)
def update_book(book_id: int, payload: s.BookUpdate, db: Session = Depends(get_db)):
    book = _load_book(db, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail=f"Book {book_id} not found")

    data = payload.model_dump(exclude_unset=True)

    if "isbn" in data and data["isbn"] != book.isbn:
        if db.scalar(select(Book).where(Book.isbn == data["isbn"])):
            raise HTTPException(
                status_code=409, detail=f"ISBN '{data['isbn']}' already in use"
            )

    if "category_id" in data and data["category_id"] is not None:
        if db.get(Category, data["category_id"]) is None:
            raise HTTPException(
                status_code=400,
                detail=f"Category {data['category_id']} does not exist",
            )

    if "author_ids" in data:
        book.authors = _resolve_authors(db, data.pop("author_ids"))

    for k, v in data.items():
        setattr(book, k, v)

    db.commit()
    return _load_book(db, book.id)


@router.delete(
    "/{book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_api_key)],
)
def delete_book(book_id: int, db: Session = Depends(get_db)):
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail=f"Book {book_id} not found")

    active = db.scalar(
        select(func.count())
        .select_from(Loan)
        .where(Loan.book_id == book_id, Loan.return_date.is_(None))
    )
    if active:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete book {book_id}: {active} active loan(s) outstanding. "
                "Wait for the books to be returned before deleting."
            ),
        )

    db.delete(book)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{book_id}/loan-history", response_model=s.BookLoanHistoryResponse)
def book_loan_history(
    book_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """All loans (active and returned) for a single book, paginated and ordered
    most-recent-first. Joins members to embed `member_name` without lazy loads.
    """
    if db.get(Book, book_id) is None:
        raise HTTPException(status_code=404, detail=f"Book {book_id} not found")

    total = db.scalar(
        select(func.count()).select_from(Loan).where(Loan.book_id == book_id)
    ) or 0
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0

    if total == 0 or page > total_pages:
        return s.BookLoanHistoryResponse(
            items=[],
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        )

    items_stmt = (
        select(
            Loan.id,
            Loan.member_id,
            Member.full_name.label("member_name"),
            Loan.loan_date,
            Loan.due_date,
            Loan.return_date,
        )
        .join(Member, Member.id == Loan.member_id)
        .where(Loan.book_id == book_id)
        .order_by(desc(Loan.loan_date), desc(Loan.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    today = date.today()
    items: list[s.BookLoanHistoryItem] = []
    for row in db.execute(items_stmt).all():
        if row.return_date is not None:
            row_status = "returned"
        elif row.due_date < today:
            row_status = "overdue"
        else:
            row_status = "active"
        items.append(
            s.BookLoanHistoryItem(
                loan_id=row.id,
                member_id=row.member_id,
                member_name=row.member_name,
                loan_date=row.loan_date,
                due_date=row.due_date,
                return_date=row.return_date,
                status=row_status,
            )
        )

    return s.BookLoanHistoryResponse(
        items=items,
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )
