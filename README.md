# NovaMart — Multi-Category eCommerce Store

A full-stack, multi-category eCommerce web application built with **HTML5 + Tailwind CSS + Vanilla JavaScript** on the frontend, **Python FastAPI + SQLAlchemy 2.0 + Alembic** on the backend, and **PostgreSQL** as the relational database.

---

## Project Architecture

```text
Multi-Category eCommerce Store/
├── frontend/
│   ├── index.html, shop.html, categories.html, product.html
│   ├── cart.html, checkout.html, wishlist.html
│   ├── login.html, register.html, profile.html, orders.html, order-detail.html
│   ├── about.html, contact.html, privacy-policy.html, terms.html, return-policy.html
│   ├── admin/
│   │   ├── dashboard.html, products.html, categories.html, orders.html
│   │   ├── customers.html, coupons.html, reviews.html, sellers.html
│   │   └── delivery.html, finance.html
│   ├── seller/              # Seller dashboard, products, orders, finance, and staff
│   ├── delivery/            # Delivery agent dashboard
│   ├── support/             # Support ticket dashboard
│   ├── assets/css/styles.css
│   ├── js/ (api.js, components.js, home.js, shop.js, categories.js, product.js,
│   │        cart.js, checkout.js, wishlist.js, auth.js, orders.js, admin.js,
│   │        admin-marketplace.js, seller.js, delivery.js, support.js)
│   ├── Dockerfile
│   └── nginx.conf
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI entry point, CORS, request logging, health checks
│   │   ├── config.py        # Pydantic Settings (.env + production safety checks)
│   │   ├── database.py      # SQLAlchemy 2.0 engine, SessionLocal, Base, TimestampMixin
│   │   ├── models/          # Relational ORM models
│   │   ├── schemas/         # Pydantic v2 validation schemas
│   │   ├── routes/          # Buyer, admin, seller, delivery, support, and finance APIs
│   │   ├── services/        # Business logic, RBAC, and atomic transactions
│   │   ├── middleware/      # JWT auth, RBAC guards, rate limiting, request logging
│   │   └── utils/           # Password hashing, JWT helpers, idempotent seed script
│   ├── alembic/             # Database migrations
│   ├── tests/               # Pytest automated test suite
│   ├── requirements.txt
│   ├── .env.production.example
│   ├── Dockerfile
│   └── entrypoint.sh
├── database/
│   ├── schema.sql           # PostgreSQL DDL and triggers
│   └── seed.sql             # Initial roles, categories, shipping methods, coupons
├── .env.example             # Local environment template (copy; never commit .env)
├── docker-compose.yml       # Full PostgreSQL + FastAPI + Nginx stack
├── .gitignore
└── README.md
```

## Role Hierarchy and Request Flow

NovaMart uses **role-based access control (RBAC)** across both the storefront and the marketplace operations portals. These are capability groups, not a single chain of job titles: a `seller` is not an `admin`, and a `buyer` does not inherit staff permissions. `super_admin` is the only universal role; the buyer/customer names are compatible aliases.

```text
super_admin  ── all catalogued permissions
├── admin    ── platform operations, catalog, seller approvals, all orders/inventory,
│               analytics, reviews, coupons, delivery assignment, and finance controls
├── buyer / customer ── storefront cart, wishlist, checkout, own orders, returns
├── seller   ── own approved store, products, inventory, seller orders, staff, own finance
├── seller_staff ── delegated seller-store operations, scoped to an active membership
├── support_agent ── support tickets plus the explicit user/order/seller read permissions
└── delivery_staff ── assigned deliveries, shipment updates, and COD collection/handover
```

`buyer` and legacy `customer` accounts receive the same buyer permission set. A user can have a primary role plus additional assignments in `user_roles`; effective permissions are combined from those assignments. Seller and seller-staff API requests are additionally resolved to a seller account, and sensitive seller actions can require that seller to be approved.

### How a request is authorized

1. **Sign in:** `frontend/js/auth.js` sends credentials to `/api/auth/login`. The backend verifies the password hash and returns a bearer token plus the account profile/primary role. The frontend routes each role to its portal; only safe same-origin buyer destinations are preserved as a `next` redirect.
2. **Attach identity:** `frontend/js/api.js` adds the bearer token to authenticated API calls. Guest cart calls also include a generated session ID so the server can persist a cart before sign-in.
3. **Resolve the principal:** `backend/app/middleware/auth.py` validates the token, takes its subject as the user ID, reloads the active user and assigned roles from PostgreSQL, and rejects invalid, expired, missing, or deactivated accounts. Authorization uses the database assignments, not a role value supplied by the browser.
4. **Check capability:** route dependencies use role guards (`require_admin`, `require_roles`, `require_customer`, `require_seller`) or granular permission guards (`require_permissions`). Permissions are stored in `roles`, `permissions`, `role_permissions`, and `user_roles`; `backend/app/services/rbac_service.py` seeds and resolves their mappings.
5. **Scope the data:** service/route code applies ownership constraints (for example, a seller's own store or a buyer's own orders) before reading or mutating records. Role-based menus and hidden purchase controls improve the UX, but are **not** the security boundary; backend route guards remain authoritative.

### Portal responsibilities

- **Storefront / buyer:** product discovery, cart, checkout, wishlist, account, returns, and order tracking. Staff roles do not get buyer-only controls or buyer-only routes.
- **Admin:** platform-wide catalog, categories, inventory, orders, customers, sellers, reviews, coupons, delivery, reporting, and finance operations.
- **Seller:** seller-owned store, product submissions, inventory, seller orders, staff, and own finance.
- **Delivery:** shipments assigned to the authenticated delivery account, delivery status, and cash handover tasks.
- **Support:** support tickets and their permitted customer/order/seller context.

The HTML pages provide each portal's shell; `components.js`, `admin.js`, `admin-marketplace.js`, `seller.js`, `delivery.js`, and `support.js` render role-aware navigation and page actions. Their scripts check the session/role before loading protected data or running management actions. Static HTML visibility is only a usability measure: the API independently enforces authority on every protected endpoint.

## How the Whole Application Works

The application is split into four cooperating layers. Each layer has a distinct responsibility; business rules and security checks should not be implemented only in the browser.

```text
Browser page (HTML + page controller)
        │  NovaAPI.apiFetch: session ID, bearer token, timeout, friendly errors
        ▼
FastAPI route ── Pydantic schema validation ── auth/permission dependencies
        ▼
Service layer: business rules, ownership scope, calculations, transactions
        ▼
SQLAlchemy models and request-scoped session
        ▼
PostgreSQL tables
```

### Browser and frontend

- Each HTML file is a page/shell for one part of the site: the public storefront, buyer account flow, or an operations portal. It loads the shared stylesheet and the JavaScript controller for that page.
- `frontend/js/api.js` is the shared boundary for browser-to-API calls. It selects the API base URL, attaches the saved bearer token and guest session ID, applies request timeouts, maps failures to customer-safe messages, and monitors the real `/health` endpoint.
- `frontend/js/components.js` builds the common storefront header/footer and reusable product cards. Page controllers such as `home.js`, `shop.js`, `product.js`, `cart.js`, and `checkout.js` populate their own page from API responses.
- `frontend/js/auth.js` handles sign-in, registration, profile details, and role-based redirects. `admin.js`, `seller.js`, `delivery.js`, and `support.js` initialize their respective portal shells and load portal data.
- The browser may cache the current display role for navigation, but that cached profile is not trusted by the API. A page refresh restores the local session hint, then protected data requests are checked by the backend.

### Backend and database

- `backend/app/main.py` creates the FastAPI application, installs shared middleware, exposes health checks, and registers the API routers.
- `backend/app/routes/` defines HTTP endpoints and composes request parsing, schema validation, database sessions, and authorization dependencies. `backend/app/schemas/` defines validated input/output shapes; it keeps malformed requests from flowing into business logic.
- `backend/app/middleware/auth.py` resolves the current account and enforces role/permission checks. `backend/app/services/rbac_service.py` defines the permission catalog and role mappings.
- `backend/app/services/` contains domain behavior shared by routes, including catalog, cart, order, inventory, and RBAC operations. Services calculate authoritative totals and apply ownership and state-transition rules; routes should not trust prices or permissions supplied by the browser.
- `backend/app/models/` maps Python objects and relationships to PostgreSQL tables. `backend/app/database.py` creates the SQLAlchemy engine and supplies a short-lived database session to each request.
- `backend/alembic/versions/` stores ordered schema migrations. `alembic upgrade head` advances an existing database; `backend/app/utils/seed.py` creates development roles, permissions, and sample records without replacing existing data.

### Main user journeys

1. **Catalog browsing:** a page controller requests categories and products from `/api/categories` and `/api/products`. The API applies search, category, availability, and sort filters against database records; the frontend renders loading, empty, or retry states.
2. **Cart and wishlist:** buyer actions call the cart/wishlist APIs. A guest cart uses the `X-Session-ID` value stored by the browser; after sign-in, authenticated requests also carry a bearer token. The backend applies buyer authorization and persists changes rather than treating browser display state as the source of truth.
3. **Checkout and order fulfillment:** the browser submits customer/address/shipping choices and an idempotency key. The server validates the buyer and cart, recalculates prices and totals, checks stock under database row locks, reserves inventory, splits a multi-seller order into seller orders, creates shipment/COD/payment records, writes audit/notification records, and commits the transaction. An order success message is shown only after the API returns a created order.
4. **Operations portals:** admins manage platform-wide resources; sellers and seller staff operate only on their associated store; delivery staff act on assigned shipments; support agents manage permitted tickets and related records. Backend route guards and ownership checks apply even if someone manually opens a URL or crafts an API request.
5. **Connection recovery and feedback:** the shared client checks `/health` (including database connectivity), supplements that check with browser online/offline events, and retries with backoff. Shared toasts communicate the result of actual operations; they are not substitutes for API confirmation.

### Deployment request path

With Docker Compose, PostgreSQL is the persistent database, FastAPI runs as the backend service, and Nginx serves the static frontend. Nginx proxies `/api/`, `/uploads/`, and `/health` to FastAPI; the browser can therefore use one origin for the storefront and API. In local development, the static frontend server and FastAPI run separately, so the configured API URL and CORS origins must match the selected ports. Environment files configure secrets and database access and must stay local or in a secret manager, not in frontend code.

### How to read the comments

Comments and docstrings are placed at module boundaries and around security, role-resolution, retries, and transaction invariants where the reason for a decision is useful. They intentionally do not narrate every line. This section describes the end-to-end architecture; the project tree above is the quick file map, and the role section explains the access-control model in more detail.

---

## Run NovaMart on Windows

Choose **one** run method below. Do not run Docker and the local backend at the same time: both use port `8000`. The Docker storefront is served on port `80`; the local storefront is served on port `5500`.

### Option A — Docker Desktop (recommended)

This starts PostgreSQL, runs the database migration and seed script, starts FastAPI, and serves the storefront through Nginx.

1. Install and start Docker Desktop. Wait until it reports that the engine is running, then open PowerShell in the repository root:

   ```powershell
   docker info
   ```

2. Create local environment files from the checked-in example. The root `.env` configures Compose/PostgreSQL; `backend/.env` is required by the Compose service. The command keeps any existing files rather than overwriting them:

   ```powershell
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   if (-not (Test-Path backend\.env)) { Copy-Item .env.example backend\.env }
   ```

   Open both files and set the same non-empty `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` values. These are local development settings; use unique strong secrets outside local development. Do not commit either `.env` file.

3. Build and start the services:

   ```powershell
   docker compose up -d --build
   docker compose ps
   ```

   Wait until `novamart_postgres` and `novamart_backend` report healthy. The backend container runs `alembic upgrade head` and seeds the sample catalog automatically on startup.

4. Open the storefront and verify the backend:

   - Storefront: <http://localhost/>
   - Admin dashboard: <http://localhost/admin/dashboard.html>
   - API health: <http://localhost/health>
   - API docs: <http://localhost:8000/docs>

   Docker's Nginx serves the frontend and proxies `/api/`, `/uploads/`, and `/health` to FastAPI. Use the storefront at port `80` so browser API requests use this same-origin proxy.

5. To stop the services while retaining the PostgreSQL data volume:

   ```powershell
   docker compose down
   ```

   `docker compose down -v` also deletes the database volume and its data; only use it when you intend to reset the local database.

### Option B — Local FastAPI + PostgreSQL + static frontend

Use this method when you want to run the API and frontend as separate development servers. It requires Python 3.13 and a locally installed/running PostgreSQL server.

1. In PowerShell at the repository root, create the backend environment file and virtual environment:

   ```powershell
   if (-not (Test-Path backend\.env)) { Copy-Item .env.example backend\.env }
   py -3.13 -m venv backend\.venv
   .\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```

   Edit `backend\.env`: set `POSTGRES_PASSWORD` to the password for your local PostgreSQL `postgres` user, update the password in `DATABASE_URL` to match, and set a private development `JWT_SECRET_KEY`. Keep `POSTGRES_HOST=localhost`.

2. Ensure PostgreSQL is running. Create the database once (skip this if it already exists):

   ```powershell
   & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -d postgres -c "CREATE DATABASE ecommerce_store;"
   ```

   If PostgreSQL is installed in a different location or version, use its `psql.exe` path. When prompted, enter the PostgreSQL password used in `backend\.env`.

3. Apply the schema migration and load the development catalog/accounts:

   ```powershell
   Set-Location backend
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\python.exe -m app.utils.seed
   Set-Location ..
   ```

   The seed operation is safe to rerun and does not replace existing records.

4. Start the backend in **PowerShell window 1**:

   ```powershell
   Set-Location backend
   .\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Start the frontend in **PowerShell window 2**:

   ```powershell
   Set-Location frontend
   python -m http.server 5500 --bind 127.0.0.1
   ```

6. Open the site and check the API:

   - Storefront: <http://127.0.0.1:5500/index.html>
   - Admin dashboard: <http://127.0.0.1:5500/admin/dashboard.html>
   - API docs: <http://127.0.0.1:8000/docs>
   - API health (should report `"status":"healthy"` and `"database":"connected"`): <http://127.0.0.1:8000/health>

   The frontend uses the local API at `http://127.0.0.1:8000`. If you change either port, update the API URL/CORS configuration accordingly.

### Development accounts and coupons

The seed script creates these local development accounts:

- **Admin:** `admin@novamart.com` / `Admin@12345`
- **Customer:** `customer@novamart.com` / `Customer@12345`
- **Coupons:** `WELCOME10` (10% off, minimum $25), `SAVE20` ($20 off, minimum $150)

Change or remove these demo credentials before any non-local deployment.

### Common startup problems

- **Docker says it cannot connect to the Docker API:** start Docker Desktop, wait for the engine, then verify with `docker info`.
- **Compose says `backend/.env` is missing:** run the environment-file copy commands in Option A from the repository root.
- **The page says it cannot reach the API:** confirm the selected run method is active. For Docker, open `http://localhost/`; for local development, keep both servers running and open port `5500`.
- **Database authentication fails locally:** ensure PostgreSQL is running and `POSTGRES_PASSWORD` matches the password embedded in `DATABASE_URL` in `backend/.env`.
- **A port is already in use:** stop the other local/Docker instance or change its port mapping; do not point the frontend at a stopped backend.

---

## Running Automated Tests

```powershell
backend\.venv\Scripts\pytest.exe backend\tests -v
```

To run API tests against a dedicated PostgreSQL test database instead of the default in-memory SQLite test harness:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:your_password@localhost:5432/ecommerce_test"
backend\.venv\Scripts\pytest.exe backend\tests -v
```

---

## Production Deployment

For production, do not use the example/demo passwords or the development `JWT_SECRET_KEY`. Configure `backend/.env` from `backend/.env.production.example` with a unique 32+ character JWT secret, strong database credentials, `APP_ENV=production`, `DEBUG=false`, production CORS origins, and any required Cloudinary credentials. Also set matching `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` values in the repository-root `.env` used by Docker Compose. Review the Compose port exposure and deployment network/security requirements before making services public.

The Docker backend runs Alembic migrations during startup. Seed sample accounts only when appropriate for the target environment; do not expose demo credentials in production.
