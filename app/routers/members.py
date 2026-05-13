from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..auth import verify_api_key
from ..database import get_db
from ..models import Loan, Member

router = APIRouter(prefix="/members", tags=["members"])


@router.get("", response_model=list[s.MemberRead])
def list_members(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = select(Member).order_by(Member.id).offset(offset).limit(page_size)
    return db.execute(stmt).scalars().all()


@router.get("/{member_id}", response_model=s.MemberRead)
def get_member(member_id: int, db: Session = Depends(get_db)):
    m = db.get(Member, member_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"Member {member_id} not found")
    return m


@router.post(
    "",
    response_model=s.MemberRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_member(payload: s.MemberCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Member).where(Member.email == payload.email)):
        raise HTTPException(
            status_code=409, detail=f"Member with email '{payload.email}' already exists"
        )
    m = Member(
        full_name=payload.full_name,
        email=payload.email,
        join_date=date.today(),
        is_active=payload.is_active,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


@router.patch(
    "/{member_id}",
    response_model=s.MemberRead,
    dependencies=[Depends(verify_api_key)],
)
def update_member(
    member_id: int, payload: s.MemberUpdate, db: Session = Depends(get_db)
):
    m = db.get(Member, member_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"Member {member_id} not found")

    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"] != m.email:
        if db.scalar(select(Member).where(Member.email == data["email"])):
            raise HTTPException(
                status_code=409, detail=f"Email '{data['email']}' already in use"
            )

    for k, v in data.items():
        setattr(m, k, v)
    db.commit()
    db.refresh(m)
    return m


@router.delete(
    "/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_api_key)],
)
def delete_member(member_id: int, db: Session = Depends(get_db)):
    m = db.get(Member, member_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"Member {member_id} not found")

    active = db.scalar(
        select(func.count())
        .select_from(Loan)
        .where(Loan.member_id == member_id, Loan.return_date.is_(None))
    )
    if active:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete member {member_id}: {active} active loan(s) outstanding. "
                "Return all books before deleting."
            ),
        )

    db.delete(m)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
