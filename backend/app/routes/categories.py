"""Public category listing and category-scoped product endpoints."""

from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Category
from app.routes.products import query_filtered_products
from app.schemas.catalog import CategoryResponse, PaginatedProductsResponse
from app.services.catalog_service import build_category_tree

router = APIRouter(tags=["Categories"])


def _find_category_node(nodes: list[CategoryResponse], target_id: int) -> Optional[CategoryResponse]:
    for node in nodes:
        if node.id == target_id:
            return node
        found = _find_category_node(node.subcategories, target_id)
        if found:
            return found
    return None


@router.get("/api/categories", response_model=list[CategoryResponse])
def list_categories(db: Session = Depends(get_db)):
    """Return active categories with nested subcategories and product counts."""
    return build_category_tree(db, include_inactive=False)


@router.get("/api/categories/slug/{slug}", response_model=CategoryResponse)
def get_category_by_slug(slug: str, db: Session = Depends(get_db)):
    """Return an active category and its subcategories by slug."""
    cat = db.scalar(select(Category).where(Category.slug == slug, Category.is_active.is_(True)))
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    tree = build_category_tree(db, include_inactive=False)
    node = _find_category_node(tree, cat.id)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return node


@router.get("/api/categories/{category_id}", response_model=CategoryResponse)
def get_category(category_id: int, db: Session = Depends(get_db)):
    """Return an active category and its subcategories by ID."""
    tree = build_category_tree(db, include_inactive=False)
    node = _find_category_node(tree, category_id)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return node


@router.get("/api/categories/{category_id}/products", response_model=PaginatedProductsResponse)
def list_category_products(
    category_id: int,
    min_price: Optional[Decimal] = Query(default=None, ge=0),
    max_price: Optional[Decimal] = Query(default=None, ge=0),
    search: Optional[str] = None,
    sort: Literal["newest", "price_asc", "price_desc", "popular", "rating"] = "newest",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=60),
    db: Session = Depends(get_db),
):
    """List active products belonging to a category or any of its subcategories."""
    cat = db.scalar(select(Category).where(Category.id == category_id, Category.is_active.is_(True)))
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return query_filtered_products(
        db,
        category_id=category_id,
        min_price=min_price,
        max_price=max_price,
        search=search,
        sort=sort,
        page=page,
        page_size=page_size,
    )
