from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..database import get_db
from ..models import Book, Loan, Member

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/top-borrowers", response_model=list[s.TopBorrowerItem])
def top_borrowers(
    limit: int = Query(5, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Top N members by total loan count (returned + active).

    Strategy: INNER JOIN members → loans, GROUP BY member.id, count loan rows,
    order DESC, LIMIT N. INNER JOIN naturally excludes members with zero loans.
    Tie-break by member.id for deterministic ordering.
    """
    total_loans = func.count(Loan.id).label("total_loans")
    stmt = (
        select(Member, total_loans)
        .join(Loan, Loan.member_id == Member.id)
        .group_by(Member.id)
        .order_by(total_loans.desc(), Member.id.asc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    return [
        s.TopBorrowerItem(
            member=s.MemberRead.model_validate(member),
            total_loans=count,
        )
        for member, count in rows
    ]


@router.get("/overdue-loans", response_model=list[s.OverdueLoanItem])
def overdue_loans(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """All currently overdue loans (return_date IS NULL AND due_date < today).

    Strategy: explicit INNER JOINs from loans to members and books so the
    response can include member.full_name and book.title without lazy loading.
    Ordered by due_date asc, then loan.id for stability. ``days_overdue`` is
    computed in Python after the query.
    """
    today = date.today()
    offset = (page - 1) * page_size
    stmt = (
        select(Loan.id, Loan.due_date, Member.full_name, Book.title)
        .join(Member, Loan.member_id == Member.id)
        .join(Book, Loan.book_id == Book.id)
        .where(Loan.return_date.is_(None), Loan.due_date < today)
        .order_by(Loan.due_date.asc(), Loan.id.asc())
        .offset(offset)
        .limit(page_size)
    )
    rows = db.execute(stmt).all()
    return [
        s.OverdueLoanItem(
            loan_id=loan_id,
            member_name=member_name,
            book_title=book_title,
            due_date=due_date,
            days_overdue=(today - due_date).days,
        )
        for loan_id, due_date, member_name, book_title in rows
    ]
