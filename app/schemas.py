from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    computed_field,
    field_validator,
)


# ---------------------------------------------------------------------------
# Member
# ---------------------------------------------------------------------------


class MemberBase(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    is_active: bool = True


class MemberCreate(MemberBase):
    pass


class MemberUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    email: Optional[EmailStr] = None
    is_active: Optional[bool] = None


class MemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: EmailStr
    join_date: date
    is_active: bool


# ---------------------------------------------------------------------------
# Author
# ---------------------------------------------------------------------------


class AuthorBase(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=255)
    country: Optional[str] = Field(default=None, max_length=100)


class AuthorCreate(AuthorBase):
    pass


class AuthorUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    country: Optional[str] = Field(default=None, max_length=100)


class AuthorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    country: Optional[str] = None


# ---------------------------------------------------------------------------
# Category
# ---------------------------------------------------------------------------


class CategoryBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


# ---------------------------------------------------------------------------
# Book
# ---------------------------------------------------------------------------


class BookBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    isbn: str = Field(..., min_length=1, max_length=20)
    category_id: Optional[int] = None
    total_copies: int = Field(..., ge=0)
    published_year: int = Field(..., ge=1000, le=2100)


class BookCreate(BookBase):
    author_ids: list[int] = Field(..., min_length=1)

    @field_validator("author_ids")
    @classmethod
    def author_ids_unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("author_ids must be unique")
        return v


class BookUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    isbn: Optional[str] = Field(default=None, min_length=1, max_length=20)
    category_id: Optional[int] = None
    total_copies: Optional[int] = Field(default=None, ge=0)
    published_year: Optional[int] = Field(default=None, ge=1000, le=2100)
    author_ids: Optional[list[int]] = Field(default=None, min_length=1)

    @field_validator("author_ids")
    @classmethod
    def author_ids_unique(cls, v: Optional[list[int]]) -> Optional[list[int]]:
        if v is not None and len(set(v)) != len(v):
            raise ValueError("author_ids must be unique")
        return v


class BookRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    isbn: str
    category: Optional[CategoryRead] = None
    authors: list[AuthorRead] = []
    total_copies: int
    published_year: int


# ---------------------------------------------------------------------------
# Loan
# ---------------------------------------------------------------------------


class LoanBase(BaseModel):
    member_id: int
    book_id: int
    due_date: date


class LoanCreate(LoanBase):
    @field_validator("due_date")
    @classmethod
    def due_date_must_be_future(cls, v: date) -> date:
        if v <= date.today():
            raise ValueError("due_date must be in the future")
        return v


class LoanUpdate(BaseModel):
    due_date: Optional[date] = None
    return_date: Optional[date] = None


class LoanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    member_id: int
    book_id: int
    loan_date: date
    due_date: date
    return_date: Optional[date] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> str:
        if self.return_date is not None:
            return "returned"
        if self.due_date < date.today():
            return "overdue"
        return "active"


# ---------------------------------------------------------------------------
# Search / pagination
# ---------------------------------------------------------------------------


class BookSearchResponse(BaseModel):
    items: list[BookRead]
    page: int
    page_size: int
    total: int
    total_pages: int


class LoanSearchResponse(BaseModel):
    items: list[LoanRead]
    page: int
    page_size: int
    total: int
    total_pages: int


class BookLoanHistoryItem(BaseModel):
    loan_id: int
    member_id: int
    member_name: str
    loan_date: date
    due_date: date
    return_date: Optional[date] = None
    status: str  # "active" | "returned" | "overdue"


class BookLoanHistoryResponse(BaseModel):
    items: list[BookLoanHistoryItem]
    page: int
    page_size: int
    total: int
    total_pages: int


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


class TopBorrowerItem(BaseModel):
    member: MemberRead
    total_loans: int


class OverdueLoanItem(BaseModel):
    loan_id: int
    member_name: str
    book_title: str
    due_date: date
    days_overdue: int
