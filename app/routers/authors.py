from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import schemas as s
from ..auth import verify_api_key
from ..database import get_db
from ..models import Author, book_authors

router = APIRouter(prefix="/authors", tags=["authors"])


@router.get("", response_model=list[s.AuthorRead])
def list_authors(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * page_size
    stmt = select(Author).order_by(Author.id).offset(offset).limit(page_size)
    return db.execute(stmt).scalars().all()


@router.get("/{author_id}", response_model=s.AuthorRead)
def get_author(author_id: int, db: Session = Depends(get_db)):
    a = db.get(Author, author_id)
    if a is None:
        raise HTTPException(status_code=404, detail=f"Author {author_id} not found")
    return a


@router.post(
    "",
    response_model=s.AuthorRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_author(payload: s.AuthorCreate, db: Session = Depends(get_db)):
    a = Author(full_name=payload.full_name, country=payload.country)
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


@router.patch(
    "/{author_id}",
    response_model=s.AuthorRead,
    dependencies=[Depends(verify_api_key)],
)
def update_author(
    author_id: int, payload: s.AuthorUpdate, db: Session = Depends(get_db)
):
    a = db.get(Author, author_id)
    if a is None:
        raise HTTPException(status_code=404, detail=f"Author {author_id} not found")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(a, k, v)
    db.commit()
    db.refresh(a)
    return a


@router.delete(
    "/{author_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_api_key)],
)
def delete_author(author_id: int, db: Session = Depends(get_db)):
    a = db.get(Author, author_id)
    if a is None:
        raise HTTPException(status_code=404, detail=f"Author {author_id} not found")

    n_books = db.scalar(
        select(func.count())
        .select_from(book_authors)
        .where(book_authors.c.author_id == author_id)
    )
    if n_books:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot delete author {author_id}: linked to {n_books} book(s). "
                "Remove the author from those books first."
            ),
        )

    db.delete(a)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
