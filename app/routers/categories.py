from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..auth import verify_api_key
from ..database import get_db
from ..models import Book, Category

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[s.CategoryRead])
def list_categories(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = select(Category).order_by(Category.id).offset(offset).limit(page_size)
    return db.execute(stmt).scalars().all()


@router.get("/{category_id}", response_model=s.CategoryRead)
def get_category(category_id: int, db: Session = Depends(get_db)):
    c = db.get(Category, category_id)
    if c is None:
        raise HTTPException(status_code=404, detail=f"Category {category_id} not found")
    return c


@router.post(
    "",
    response_model=s.CategoryRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_category(payload: s.CategoryCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Category).where(Category.name == payload.name)):
        raise HTTPException(
            status_code=409, detail=f"Category '{payload.name}' already exists"
        )
    c = Category(name=payload.name)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.patch(
    "/{category_id}",
    response_model=s.CategoryRead,
    dependencies=[Depends(verify_api_key)],
)
def update_category(
    category_id: int, payload: s.CategoryUpdate, db: Session = Depends(get_db)
):
    c = db.get(Category, category_id)
    if c is None:
        raise HTTPException(status_code=404, detail=f"Category {category_id} not found")

    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] != c.name:
        if db.scalar(select(Category).where(Category.name == data["name"])):
            raise HTTPException(
                status_code=409, detail=f"Category name '{data['name']}' already in use"
            )

    for k, v in data.items():
        setattr(c, k, v)
    db.commit()
    db.refresh(c)
    return c


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_api_key)],
)
def delete_category(category_id: int, db: Session = Depends(get_db)):
    c = db.get(Category, category_id)
    if c is None:
        raise HTTPException(status_code=404, detail=f"Category {category_id} not found")

    n_books = db.scalar(
        select(func.count()).select_from(Book).where(Book.category_id == category_id)
    )
    if n_books:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete category {category_id}: {n_books} book(s) still use it. "
                "Reassign or delete those books first."
            ),
        )

    db.delete(c)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
