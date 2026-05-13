from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..auth import verify_api_key
from ..database import get_db
from ..models import Book, Loan, Member

router = APIRouter(prefix="/loans", tags=["loans"])

LoanStatus = Literal["active", "returned", "overdue"]


@router.post(
    "",
    response_model=s.LoanRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_loan(payload: s.LoanCreate, db: Session = Depends(get_db)):
    member = db.get(Member, payload.member_id)
    if member is None:
        raise HTTPException(status_code=404, detail=f"Member {payload.member_id} not found")
    if not member.is_active:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "member_inactive",
                "message": (
                    f"Member {payload.member_id} is inactive and cannot borrow books."
                ),
            },
        )

    book = db.get(Book, payload.book_id)
    if book is None:
        raise HTTPException(status_code=404, detail=f"Book {payload.book_id} not found")

    active_count = db.scalar(
        select(func.count())
        .select_from(Loan)
        .where(Loan.book_id == payload.book_id, Loan.return_date.is_(None))
    ) or 0
    if active_count >= book.total_copies:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "no_copies_available",
                "message": (
                    f"No copies of book {payload.book_id} available "
                    f"({active_count}/{book.total_copies} on loan)."
                ),
            },
        )

    loan = Loan(
        member_id=payload.member_id,
        book_id=payload.book_id,
        loan_date=date.today(),
        due_date=payload.due_date,
        return_date=None,
    )
    db.add(loan)
    db.commit()
    db.refresh(loan)
    return loan


@router.post(
    "/{loan_id}/return",
    response_model=s.LoanRead,
    dependencies=[Depends(verify_api_key)],
)
def return_loan(loan_id: int, db: Session = Depends(get_db)):
    loan = db.get(Loan, loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail=f"Loan {loan_id} not found")
    if loan.return_date is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "already_returned",
                "message": (
                    f"Loan {loan_id} was already returned on "
                    f"{loan.return_date.isoformat()}."
                ),
            },
        )

    loan.return_date = date.today()
    db.commit()
    db.refresh(loan)
    return loan


@router.get("", response_model=s.LoanSearchResponse)
def list_loans(
    member_id: Optional[int] = Query(None),
    book_id: Optional[int] = Query(None),
    status_filter: Optional[LoanStatus] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    today = date.today()
    conditions = []
    if member_id is not None:
        conditions.append(Loan.member_id == member_id)
    if book_id is not None:
        conditions.append(Loan.book_id == book_id)
    if status_filter == "active":
        conditions.append(Loan.return_date.is_(None))
        conditions.append(Loan.due_date >= today)
    elif status_filter == "overdue":
        conditions.append(Loan.return_date.is_(None))
        conditions.append(Loan.due_date < today)
    elif status_filter == "returned":
        conditions.append(Loan.return_date.is_not(None))

    count_stmt = select(func.count()).select_from(Loan)
    items_stmt = select(Loan)
    for cond in conditions:
        count_stmt = count_stmt.where(cond)
        items_stmt = items_stmt.where(cond)

    total = db.scalar(count_stmt) or 0
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0

    if total == 0 or page > total_pages:
        items: list[Loan] = []
    else:
        offset = (page - 1) * page_size
        items_stmt = items_stmt.order_by(Loan.id).offset(offset).limit(page_size)
        items = list(db.execute(items_stmt).scalars().all())

    return s.LoanSearchResponse(
        items=[s.LoanRead.model_validate(ln) for ln in items],
        page=page,
        page_size=page_size,
        total=total,
        total_pages=total_pages,
    )
