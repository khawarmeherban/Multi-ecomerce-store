"""Shared Pydantic response wrappers."""

from pydantic import BaseModel


class MessageResponse(BaseModel):
    """Standard status/detail message."""

    message: str


class PaginationMeta(BaseModel):
    """Pagination metadata for list endpoints."""

    page: int
    page_size: int
    total_items: int
    total_pages: int
