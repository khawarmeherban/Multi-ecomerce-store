"""FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, get_settings
from app.database import check_database_connection
from app.middleware.logging_middleware import RequestLoggingMiddleware
from app.routes import (
    admin_catalog,
    admin_operations,
    auth,
    cart,
    categories,
    cod_finance,
    delivery,
    notifications,
    orders,
    products,
    rbac,
    seller_catalog,
    seller_orders,
    sellers,
    support,
    wishlist,
)

settings = get_settings()

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("ecommerce.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Startup and shutdown hooks."""
    upload_path = BASE_DIR / settings.UPLOAD_DIR
    upload_path.mkdir(parents=True, exist_ok=True)
    logger.info("Starting %s in %s mode", settings.APP_NAME, settings.APP_ENV)
    yield
    logger.info("Shutting down %s", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="REST API for the Multi-Category eCommerce Store.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestLoggingMiddleware)

uploads_dir = BASE_DIR / settings.UPLOAD_DIR
uploads_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

# Routes own their API contracts; authorization dependencies protect operations and services own domain rules.
app.include_router(auth.router)
app.include_router(rbac.router)
app.include_router(sellers.router)
app.include_router(seller_catalog.router)
app.include_router(seller_orders.router)
app.include_router(categories.router)
app.include_router(products.router)
app.include_router(cart.router)
app.include_router(wishlist.router)
app.include_router(orders.router)
app.include_router(delivery.router)
app.include_router(cod_finance.router)
app.include_router(support.router)
app.include_router(notifications.router)
app.include_router(admin_catalog.router)
app.include_router(admin_operations.router)


@app.get("/", tags=["System"])
def root():
    """Service metadata endpoint."""
    return {
        "name": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "docs_url": "/docs",
        "health_url": "/health",
    }


@app.get("/health", tags=["System"])
def health_check():
    """Verify API and PostgreSQL database health."""
    try:
        db_ok = check_database_connection()
    except Exception:
        logger.exception("Database health check failed")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unhealthy", "database": "disconnected"},
        )
    return {
        "status": "healthy",
        "database": "connected" if db_ok else "disconnected",
    }
