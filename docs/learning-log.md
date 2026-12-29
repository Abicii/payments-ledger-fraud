# Learning Log

---

## PAY-001 · Repo Bootstrap (`pyproject.toml`, Ruff, Pre-commit & README Stub)

### What We Did
- Created `pyproject.toml` at the repository root with project metadata, an empty core `dependencies = []` list (to start), `dev` optional dependencies (`ruff`, `pre-commit`), and `[tool.ruff]` linting/formatting rules.
- Added `.pre-commit-config.yaml` with git hygiene hooks (trailing whitespace, end-of-file fixer, YAML check, large file check) and Ruff hooks.
- Added `.gitignore` to exclude `.venv/`, `__pycache__/`, `.ruff_cache/`, and local secrets.
- Created a `.venv`, installed `ruff`, and verified `ruff check .` passed with zero errors.
- Updated `README.md` with a structured project stub.

### What We Learned
- `pyproject.toml` is the single configuration file for modern Python projects (replacing scattered `setup.py`, `.flake8`, and `isort` configs).
- Dependencies are separated into **runtime** (`dependencies`) and **developer tools** (`[project.optional-dependencies] dev`), so production builds don't ship linters or test frameworks.
- `ruff` checks code quality and formatting, while `pre-commit` enforces those checks automatically before every `git commit`.

### Explain Like I'm 10
Imagine you're building with LEGOs and you have a rulebook and a picky robot helper.
- **`pyproject.toml`** is the box label and rulebook that says what pieces you need and how neat your build has to be.
- **Ruff** is the super-fast robot helper that checks if you left messy pieces lying around or broke any building rules.
- **Pre-commit** is a security guard standing at the door: before you're allowed to save your work into the shared LEGO box (`git commit`), the guard makes the robot inspect it first. If it's messy, you have to clean it up before saving!

### Software Engineer Explanation
- **PEP 518 / PEP 621 Standardization:** `pyproject.toml` centralizes build-system metadata (`setuptools`), package dependencies, and tool configurations under `[tool.*]` namespaces.
- **Static Analysis & Formatting:** Ruff replaces legacy multi-tool pipelines (`flake8` + `isort` + `black` + `pyupgrade`) with a single Rust-backed AST linter/formatter, enabling sub-second feedback loops in both local development and CI.
- **Shift-Left Quality Gates:** `.pre-commit-config.yaml` registers local Git `pre-commit` hooks so style, import ordering, and syntax issues are caught prior to commit, reducing noisy CI failures and PR review churn.

---

## PAY-002 · Dockerfile for `payments-api`

### What We Did
- Structured the service as a self-contained unit under `services/payments-api/` (`app/main.py`, `pyproject.toml`, `Dockerfile`, `.dockerignore`).
- Built a minimal FastAPI app exposing `GET /health` returning `{"status": "ok"}`.
- Implemented a **multi-stage `Dockerfile`**:
  - `builder` stage (`python:3.11-slim`): creates `/app/.venv` and runs `pip install --no-cache-dir .`.
  - `runner` stage (`python:3.11-slim`): creates a non-root user (`appuser`, UID `10001`), copies `/app/.venv` and `app/`, sets ownership, switches to `USER appuser`, and starts `uvicorn`.
- Added `services/payments-api/.dockerignore` to exclude `.venv/`, `__pycache__/`, `.git/`, and caches from the Docker build context.
- Built `payments-api:latest`, ran the container on port `8000`, verified `GET /health`, and checked `docker images payments-api` (**Image ID:** `347b3529d3d0`, **Disk usage:** `365MB`, **Content size:** `84.1MB`).

### What We Learned
- Docker containers and your local machine are completely isolated filesystems: `pip install` inside a `Dockerfile` never touches your local `.venv`.
- Docker reads `services/payments-api/pyproject.toml` to know which runtime libraries (`fastapi`, `uvicorn`) to install, while ignoring root dev-only tools like Ruff.
- `.dockerignore` must sit at the root of the Docker build context (`services/payments-api/`) so unnecessary files aren't sent to the Docker daemon.
- Running as a non-root user (`appuser`) limits blast radius if the application is ever compromised.

### Explain Like I'm 10
Think of Docker like packing a lunchbox for school:
- **`.dockerignore`** is you saying *"Don't pack my messy backpack, old homework, or toys—only pack the ingredients for lunch!"*
- **Stage 1 (`builder`)** is the kitchen where you chop veggies and cook the meal. It gets messy, with pots and peelings everywhere.
- **Stage 2 (`runner`)** is the clean lunchbox: you ONLY put the finished sandwich inside, leaving all the dirty pots behind in the kitchen so the lunchbox is super light to carry.
- **`USER appuser`** is a safety lock on the lunchbox so nobody can accidentally mess with the rest of the school kitchen.
- **`/health`** is like tapping someone on the shoulder and asking *"You awake?"* and they reply *"Yep, I'm ok!"*

### Software Engineer Explanation
- **Multi-Stage Builds & Layer Caching:** Separating `builder` and `runner` stages decouples build-time dependency resolution (`pip`, wheel compilation) from the production runtime image. Installing into an isolated `/app/.venv` lets Stage 2 perform a single deterministic `COPY --from=builder`, minimizing final image footprint and attack surface. Copying `pyproject.toml` before `app/` preserves Docker layer caching across source-only edits.
- **Build Context Hygiene:** `.dockerignore` prevents local virtual environments, `.git` history, and bytecode caches from bloating the daemon context or invalidating cache layers.
- **Container Security (Principle of Least Privilege):** Explicitly creating a non-privileged system user/group (`UID/GID 10001`, `--shell /sbin/nologin`) and switching via `USER appuser` mitigates container breakout and privilege-escalation risks compared to Docker's default `root` (`UID 0`) execution.
- **Runtime Ergonomics & Observability:** Setting `PYTHONUNBUFFERED=1` ensures stdout/stderr logs flush immediately to container log drivers, `PYTHONDONTWRITEBYTECODE=1` avoids unnecessary `.pyc` writes in an immutable filesystem, and `GET /health` provides a lightweight liveness probe for orchestrators and load balancers.

---

## PAY-003 · Compose with Postgres, Redis and the API

### What We Did
- Created `compose.yaml` at the repository root defining three services (`postgres`, `redis`, and `payments-api`) on a shared Compose network.
- Configured named volumes (`postgres_data` and `redis_data`) so database and Redis state persist outside the container lifecycle.
- Added `healthcheck` probes for all three services (`pg_isready` for Postgres, `redis-cli ping` for Redis, and Python `urllib.request` against `/health` for `payments-api`).
- Configured `payments-api` with `depends_on` (`condition: service_healthy`) for both `postgres` and `redis`.
- Created `.env.example` with local default credentials and updated `README.md` with Docker Compose commands.
- Verified with `docker compose up` that all three services start and report `healthy` *(explicit Postgres restart persistence test skipped)*.

### What We Learned
- Docker Compose automatically creates a private network where containers reach each other by service name (`postgres`, `redis`) rather than `localhost`.
- `depends_on` alone only waits for a container process to start, not for the database inside to finish booting; `condition: service_healthy` prevents race-condition crashes at startup.
- Named volumes decouple stateful data from ephemeral containers so `docker compose down` removes containers without wiping the database (unless `-v` is passed).
- Slim base images (`python:3.11-slim`) don't ship `curl`, so built-in `python -c "import urllib.request; ..."` is a lightweight, zero-dependency way to run HTTP healthchecks.

### Explain Like I'm 10
Imagine you're opening a lemonade stand with three helpers:
- **Postgres** is the notebook where you write down every sale.
- **Redis** is the sticky-note pad for quick reminders.
- **`payments-api`** is the cashier talking to customers.

**Docker Compose** is the manager who opens the whole stand with one whistle (`docker compose up`):
- **Healthchecks & `depends_on`** mean the manager doesn't let the cashier open the window until the notebook and sticky-note pad are actually on the table and ready.
- **Named volumes** mean at the end of the day when you pack up the stand (`docker compose down`), you keep the notebook safe in a drawer instead of throwing it in the trash—so tomorrow morning all your notes are still there!

### Software Engineer Explanation
- **Service Orchestration & DNS:** `compose.yaml` declares a multi-container topology on a shared bridge network with embedded DNS resolution (`postgres:5432`, `redis:6379`), eliminating hardcoded IPs and manual container linking.
- **Startup Ordering & Readiness:** Using `depends_on` with `condition: service_healthy` enforces a readiness barrier—Compose polls `pg_isready` and `redis-cli ping` before starting `payments-api`, avoiding transient connection-refused errors during cold starts.
- **Stateful Persistence:** Declaring top-level named volumes (`postgres_data:/var/lib/postgresql/data`, `redis_data:/data` with `--appendonly yes`) separates container ephemerality from storage lifecycle, preserving state across container recreations.
- **Zero-Dependency Probes:** Probing `/health` via Python's stdlib `urllib.request` avoids bloating the minimal runtime image with `curl` or `wget` solely for healthchecks.

---

## PAY-004 · Configuration from Environment

### What We Did
- Added `pydantic-settings` to `services/payments-api/pyproject.toml`.
- Created `services/payments-api/app/config.py` with a `Settings(BaseSettings)` class defining required connection strings (`database_url`, `redis_url`) without defaults and optional app settings (`app_name`, `environment`, `log_level`) with safe defaults.
- Configured `SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")` so local `.env` files work smoothly while ignoring container-only variables like `POSTGRES_USER`.
- Wired `settings` into `services/payments-api/app/main.py` so configuration is validated immediately on import/startup.
- Expanded `.env.example` with `DATABASE_URL`, `REDIS_URL`, `ENVIRONMENT`, and `LOG_LEVEL` placeholders (keeping real secrets out of Git).
- Verified both paths: `docker compose up -d --build` started `payments-api` as `healthy`, while `docker run --rm ledgerline-payments-api` (without env vars) failed fast with `ValidationError` for `database_url` and `redis_url`.

### What We Learned
- **12-Factor Config:** Separating configuration from code lets the exact same Docker image run in local dev, staging, and production just by changing environment variables.
- **Fail-Fast Validation:** Leaving required fields without defaults in `BaseSettings` guarantees the app refuses to start with incomplete config rather than failing unexpectedly mid-request.
- **`extra="ignore"`:** Essential when `.env` files are shared with other services (like Postgres) that define their own environment variables.

### Explain Like I'm 10
Imagine you're about to drive a car on a road trip:
- **Hardcoding config** is like welding the destination address onto the steering wheel—if you want to go somewhere else, you have to rebuild the car!
- **Environment variables (`.env` / Compose)** are like typing the address into GPS before each trip—same car, different destination.
- **Fail-fast (`Settings`)** is the car's dashboard check before you even leave the driveway: if there's no gas or no destination entered, the car refuses to start and tells you *"Hey, you forgot `DATABASE_URL`!"* instead of breaking down 50 miles later on the highway.

### Software Engineer Explanation
- **Twelve-Factor App (Factor III – Config):** Decouples deployment-specific configuration and credentials from application source code, enabling immutable build artifacts across environments while preventing secret leakage in version control.
- **Schema-Driven Startup Validation:** `pydantic-settings` (`BaseSettings`) binds environment variables and `.env` sources to typed Python attributes with case-insensitive resolution and strict validation at module import time (`settings = Settings()`), enforcing fail-fast semantics.
- **Precedence & Isolation:** OS/container environment variables take precedence over `.env` fallback files, and `extra="ignore"` prevents unrelated infrastructure variables (e.g., `POSTGRES_*`) from triggering `Extra inputs are not permitted` errors.

---

## PAY-005 · FastAPI Skeleton with Health, Request IDs and Structured Logs

### What We Did
- Added `asyncpg` and `redis` to `services/payments-api/pyproject.toml`.
- Created `services/payments-api/app/logging.py` with an async-safe `request_id_ctx` (`ContextVar`), a single-line `JsonFormatter`, and `configure_logging()` wired to root and Uvicorn loggers.
- Created `services/payments-api/app/middleware.py` with `RequestContextMiddleware` to read or generate `X-Request-ID`, bind it to `request_id_ctx`, log request completion (`method`, `path`, `status_code`, `duration_ms`), and return `X-Request-ID` in response headers.
- Updated `services/payments-api/app/main.py` to configure JSON logging, register the middleware, keep `GET /health` as a lightweight liveness probe, and add `GET /ready` to verify Postgres (`SELECT 1`) and Redis (`PING`) connectivity (returning `200` or `503`).
- Added `# type: ignore[call-arg]` to `Settings()` in `services/payments-api/app/config.py` to resolve Pylance's static missing-argument warning.

### What We Learned
- **Liveness vs. Readiness:** `/health` only confirms the API process is alive; `/ready` verifies downstream dependencies (Postgres, Redis) so load balancers stop routing traffic without needlessly restarting the container.
- **Request Correlation:** `contextvars.ContextVar` safely isolates each request's `X-Request-ID` across concurrent `async` tasks without passing `request_id` into every function.
- **Structured Logging:** Emitting single-line JSON logs lets log aggregators filter and group every log line belonging to a single `request_id`.

### Explain Like I'm 10
Imagine a busy pizza shop:
- **`/health`** is poking your head in the door and asking *"Hey, are you guys open?"* and the cashier says *"Yep!"*
- **`/ready`** is asking *"Can you actually bake a pizza right now?"*—the cashier checks if the oven (Postgres) is hot and the dough fridge (Redis) is working before saying *"Ready!"*
- **`X-Request-ID`** is the **order ticket number** (`#42`) clipped to every pizza box. Whenever anyone in the kitchen yells out an update, they start with `#42`, so you never mix up whose pizza is whose!
- **JSON logs** are like writing every kitchen note on a neat printed form (`{"order": "#42", "status": "oven hot"}`) instead of scribbling random sentences on napkins.

### Software Engineer Explanation
- **Probes & Graceful Degradation:** Decoupling `GET /health` (process liveness) from `GET /ready` (dependency readiness via `asyncpg` and `redis.asyncio` with short timeouts and `503` fallback) prevents cascading container restart loops during transient database or cache outages.
- **Async Context Propagation:** Using `contextvars.ContextVar` inside Starlette `BaseHTTPMiddleware` (with `try/finally` token reset) binds `X-Request-ID` to the current coroutine execution context, ensuring zero cross-request leakage under concurrent asyncio workloads.
- **Unified Structured Telemetry:** `JsonFormatter` serializes `LogRecord` metadata, `request_id`, and `extra` fields as single-line JSON to stdout, while disabling `uvicorn.access` eliminates un-correlated plain-text access logs so 100% of request-scoped log lines carry `request_id`.

---

## PAY-006 · Alembic Baseline

### What We Did
- Added `alembic>=1.14.0` and `sqlalchemy[asyncio]>=2.0.36` (which includes `greenlet` for async SQLAlchemy) to `services/payments-api/pyproject.toml`, and synced `.venv`.
- Added `services/payments-api/alembic.ini` and `services/payments-api/alembic/env.py` configured to read `DATABASE_URL` dynamically from `app.config.settings` (converting `postgresql://` to `postgresql+asyncpg://`).
- Created the baseline revision `services/payments-api/alembic/versions/0001_baseline.py` (`revision = "0001"`, `down_revision = None`).
- Updated `services/payments-api/Dockerfile` to copy `alembic.ini` and `alembic/` into `/app/`.
- Created a root `Makefile` with `migrate`, `up`, `down`, `build`, `logs`, and `lint` targets.
- Verified on a clean DB inside Compose (`docker compose down -v` → `docker compose up -d --build` → `alembic upgrade head` → confirmed `alembic_version` holds `0001`).

### What We Learned
- **Database Migrations:** Alembic versions database schema changes just like Git versions code, ensuring every environment applies the exact same steps in order.
- **`sqlalchemy[asyncio]`:** Async SQLAlchemy requires `greenlet` (installed via the `[asyncio]` extra, not plain `sqlalchemy`).
- **Container Packaging:** Any migration files (`alembic.ini`, `alembic/`) executed inside the container must be explicitly `COPY`'d in the `Dockerfile`.

### Explain Like I'm 10
Imagine you and your friends are all building the same LEGO castle at home, and every week you add new rooms:
- **Alembic** is the numbered instruction booklet (`Page 1`, `Page 2`, `Page 3`).
- The **baseline revision (`0001`)** is **Page 1**—it puts a sticker on the baseplate saying *"We are on Page 1!"* (`alembic_version`) so later pages know where to start.
- **`make migrate`** is a single button that tells the database: *"Read any new pages in the booklet you haven't built yet!"*

### Software Engineer Explanation
- **Schema Version Control:** Alembic tracks applied DDL revisions in `alembic_version` inside PostgreSQL, enabling deterministic, idempotent schema evolution (`alembic upgrade head`) across local, CI, and production environments.
- **12-Factor Async Migration Runner:** `alembic/env.py` avoids hardcoding credentials in `alembic.ini` by sourcing `settings.database_url` at runtime and adapting the scheme to `postgresql+asyncpg://` for SQLAlchemy's `AsyncEngine` (`NullPool` to avoid pooled connection leaks during CLI runs, backed by `greenlet` via `sqlalchemy[asyncio]`).
- **Developer Ergonomics:** Root `Makefile` standardizes common Compose and migration workflows (`make migrate`), while updating `Dockerfile` ensures migration assets are baked into the immutable image.

---

## PAY-007 · Test Harness with pytest and Testcontainers

### What We Did
- Added `pytest`, `pytest-asyncio`, `testcontainers[postgres]`, and `httpx` under `[project.optional-dependencies] dev` in `services/payments-api/pyproject.toml` and configured `[tool.pytest.ini_options]`.
- Created `services/payments-api/tests/conftest.py` with:
  - `postgres_container` (session-scoped, `autouse=True`): starts a real `postgres:16-alpine` container via Testcontainers, sets `DATABASE_URL` / `REDIS_URL`, and runs Alembic `upgrade head`.
  - `db_conn` (function-scoped): wraps each test in an `asyncpg` transaction that rolls back in `finally` for clean per-test isolation.
  - `client` (function-scoped): provides an `httpx.AsyncClient` wired to FastAPI via `ASGITransport`.
- Created `services/payments-api/tests/test_smoke.py` with 4 smoke tests covering Postgres connectivity, Alembic baseline (`0001`), per-test rollback isolation, and `GET /health` + `X-Request-ID`.
- Added a `test` target to `Makefile` (`pytest services/payments-api`).
- Ran `.\.venv\Scripts\pytest services/payments-api -v` and observed all 4 tests pass (`4 passed`).

### What We Learned
- **Real DB Testing vs. Mocks:** Testcontainers spins up a disposable real Postgres container automatically, catching real SQL/migration bugs without manual `docker compose up` setup (locally or in CI).
- **Session Container + Per-Test Rollback:** Starting one container per test session and rolling back a transaction per test gives both speed and strict test isolation.
- **Fixture Ordering:** Importing `app.main` inside the `client` fixture ensures `Settings()` reads the Testcontainers `DATABASE_URL` rather than failing before the container boots.

### Explain Like I'm 10
Imagine testing a new toy boat:
- **Mocking** is pretending a cardboard box is a swimming pool—your boat might look fine in the box, then sink in real water!
- **Testcontainers** is an automatic inflatable pool: every time you run tests, a robot inflates a **real mini pool**, fills it with water, tests your boat, and packs the pool away when you're done.
- **Per-test cleanup** is draining out any splash or soap bubbles between each test so every boat gets clean water.

### Software Engineer Explanation
- **Ephemeral Integration Infrastructure:** `testcontainers` provisions an isolated `postgres:16-alpine` instance bound to the `pytest` session lifecycle, eliminating shared-state flakiness and manual environment prerequisites in local dev and CI.
- **Schema Parity & Isolation:** Applying `alembic.command.upgrade(..., "head")` at session startup tests the actual migration path, while per-test `asyncpg` transaction rollbacks (`db_conn`) provide deterministic, sub-millisecond state reset between test cases.
- **In-Process ASGI Testing:** `httpx.AsyncClient` with `ASGITransport` exercises the full FastAPI/Starlette middleware and routing stack without binding a TCP socket.

---

## PAY-008 · CI Pipeline

### What We Did
- Created `.github/workflows/ci.yml` triggered on every `push` and `pull_request` with three parallel jobs on `ubuntu-latest`:
  - **`lint`**: Installs `ruff` and runs `ruff check .`.
  - **`test`**: Installs `./services/payments-api[dev]` and runs `pytest services/payments-api -v` (using GitHub Actions' pre-installed Docker daemon for Testcontainers).
  - **`docker-build`**: Builds `services/payments-api` to verify the multi-stage `Dockerfile` stays healthy.
- Added the live GitHub Actions CI status badge to the top of `README.md`.

### What We Learned
- **Continuous Integration (CI):** Every push and PR is automatically verified in a clean cloud environment so broken lint, failing tests, or broken Dockerfiles never slip into `main` unnoticed.
- **Parallel Jobs:** Splitting `lint`, `test`, and `docker-build` into independent jobs gives faster feedback and clear per-check status.

### Explain Like I'm 10
Think of **GitHub Actions** like an automatic referee that watches your code locker:
- Every time you turn in new work (`git push`), three referees jump into action at the same time:
  1. **Lint referee** checks if your handwriting is neat (`ruff check .`).
  2. **Test referee** runs your toy boats in the inflatable pool (`pytest` + Testcontainers).
  3. **Docker referee** checks if your lunchbox packs cleanly (`docker build`).
- If all three give a thumbs-up, your `README.md` gets a shiny green **passing** sticker!

### Software Engineer Explanation
- **Automated Verification Pipeline:** `.github/workflows/ci.yml` defines a declarative CI workflow triggered on `push` and `pull_request` events, running `lint`, `test`, and `docker-build` concurrently on ephemeral `ubuntu-latest` runners.
- **Zero-Config Integration Testing in CI:** Because GitHub-hosted Ubuntu runners include a Docker Engine, `testcontainers` runs real PostgreSQL integration tests in CI identically to local development without extra service-container boilerplate.
- **Visibility:** Embedding the workflow's SVG badge in `README.md` surfaces live build health on the repository landing page.

---

## PAY-101 · ADR-001: Ledger Design (No Code)

### What We Did
- Authored `docs/adr/ADR-001-ledger-design.md` defining our double-entry ledger architecture before writing schema or API code.
- Documented the five account types (`Asset`, `Liability`, `Equity`, `Revenue`, `Expense`), the structure of a Ledger Transaction + Ledger Entries (in integer minor units, never floats), and the three core invariants.

### What We Learned
- **Why Double-Entry:** Mutable `balance` columns lose history and hide bugs; double-entry makes every dollar/cent traceable from source account to destination account.
- **The 3 Invariants:** (1) Debits always equal credits per transaction, (2) entries are immutable/append-only (refunds/fixes add new reversing entries), and (3) balances are derived from `SUM(entries)` (any stored balance is just a cache).

### Explain Like I'm 10
Think of a ledger like a **pen-only** class notebook for trading stickers:
- You are **never allowed to use an eraser** (entries are immutable). If you accidentally gave Sam 5 stickers instead of 3, you don't erase it—you write a new line: *"Sam gave 2 stickers back."*
- Every trade has to be fair and balanced (**debits = credits**): stickers don't magically appear out of thin air—if Sam gets +5 stickers, someone else's pile has -5.
- To know how many stickers you have right now, you just **add up all the lines** in the notebook (balances are derived from entries).

### Software Engineer Explanation
- **Append-Only Event-Sourced Accounting:** Modeling state as immutable `ledger_transactions` and `ledger_entries` (in integer minor units) guarantees full auditability and deterministic reconciliation, avoiding lost-update and non-auditable mutation hazards of `UPDATE balance` designs.
- **Zero-Sum Conservation Invariant:** Enforcing `SUM(debits) == SUM(credits)` per transaction and currency within a single ACID boundary ensures conservation of value across multi-leg postings (e.g., principal + platform fee splits).
- **CQRS-Style Derived Balances:** Treating `SUM(entries)` as the single source of truth means any cached `account_balances` table used for O(1) read latency or pessimistic locking (`SELECT ... FOR UPDATE`) remains a rebuildable projection.

---

## PAY-102 · Money Representation

### What We Did
- Created `services/payments-api/app/domain/money.py` with an immutable `Money(amount: int, currency: str)` value object storing integer minor units (e.g., paise) and normalized 3-letter ISO currency codes.
- Guarded against Python's `bool`-is-an-`int` gotcha (`isinstance(True, int) == True`), rejected floats/strings, and blocked cross-currency arithmetic.
- Created `services/payments-api/app/schemas/money.py` with `MoneySchema` using Pydantic's `StrictInt` so FastAPI rejects float inputs (`10.5` and `10.0`) instead of coercing `10.0` to `10`.
- Added `services/payments-api/tests/test_money.py` verifying that integer minor-unit math avoids `0.1 + 0.2` float drift and that the API returns `422` for float amounts.

### What We Learned
- **Why Integers:** Binary floats cannot represent base-10 decimals like `0.1` or `0.2` exactly (`0.1 + 0.2 != 0.3`). Integer minor units (`10 + 20 == 30`) make ledger math exact.
- **Pydantic `StrictInt`:** Standard `int` in Pydantic coerces `10.0` to `10`; `StrictInt` is required to reject all float values at the API boundary.

### Explain Like I'm 10
Instead of counting money as *"half a rupee"* (`0.5` or `0.1 + 0.2`), which makes computers slightly miscount tiny fractions, we **only count in whole paise** (like counting only in 1-paisa coins!).
- ₹10.50 is just `1050` coins.
- If someone tries to hand our API `10.5` coins (a broken half-coin!), the API says *"Nope, whole coins only!"* (`422` error).

### Software Engineer Explanation
- **Exact Fixed-Point Representation:** Representing money as `(amount: int, currency: str)` in minor units eliminates IEEE-754 binary floating-point rounding drift and keeps `SUM(debits) == SUM(credits)` exact.
- **Immutable Value Object:** Using `@dataclass(frozen=True, slots=True)` enforces value semantics, currency-match invariants on arithmetic, and explicit rejection of `bool` and `float` types.
- **Strict Boundary Validation:** `pydantic.StrictInt` disables implicit float-to-int coercion (`10.0 -> 10`) on FastAPI JSON payloads, enforcing integer-only contracts with `422 Unprocessable Entity` responses.

---

## PAY-103 · Schema: `accounts`, `ledger_transactions`, `ledger_entries`

### What We Did
- Created SQLAlchemy models in `services/payments-api/app/db/models.py` (`Account`, `LedgerTransaction`, `LedgerEntry`, plus `AccountType` and `EntryDirection` enums) and wired `Base.metadata` into `alembic/env.py`.
- Created Alembic migration `services/payments-api/alembic/versions/0002_ledger_schema.py` defining:
  - `account_type` and `entry_direction` PostgreSQL `ENUM` types.
  - `CHECK (amount_minor > 0)` on `ledger_entries` and `CHECK (char_length(currency) = 3)`.
  - `ON DELETE RESTRICT` foreign keys from `ledger_entries` to `accounts` and `ledger_transactions`.
  - Composite index `ix_ledger_entries_account_id_created_at` on `(account_id, created_at)`.
- Updated `services/payments-api/tests/test_smoke.py` to expect Alembic revision `0002`.
- Added `services/payments-api/tests/test_ledger_schema.py` using raw SQL against Testcontainers Postgres to verify Postgres itself rejects `amount_minor <= 0`, invalid `direction` enum values, and missing foreign keys, and that the `(account_id, created_at)` index exists.

### What We Learned
- **Defense in Depth:** App validation protects good clients, while database `CHECK`, `ENUM`, and `FOREIGN KEY` constraints protect data integrity even against raw SQL or buggy workers.
- **`ON DELETE RESTRICT`:** Prevents deleting an account or transaction that already has posted ledger entries, reinforcing immutability.
- **Composite Index `(account_id, created_at)`:** Supports fast per-account ledger history and balance queries without scanning the entire table.

### Explain Like I'm 10
Think of your Python app as a polite store clerk, and **PostgreSQL** as the locked vault in the back:
- Even if the clerk makes a mistake, the **vault door itself** has rules built in:
  - *"You can't put `0` or `-5` coins in an entry!"* (`CHECK (amount_minor > 0)`)
  - *"Direction can only say `DEBIT` or `CREDIT`, not `BANANA`!"* (`ENUM`)
  - *"You can't write an entry for an account that doesn't exist!"* (`FOREIGN KEY`)
- And the **index on `(account_id, created_at)`** is like alphabetical tabs in a filing cabinet so you can find Alice's entries in one second.

### Software Engineer Explanation
- **Database-Enforced Invariants:** Defining `CHECK (amount_minor > 0)`, PostgreSQL `ENUM` types (`account_type`, `entry_direction`), and `ON DELETE RESTRICT` foreign keys in `0002_ledger_schema.py` guarantees referential and domain integrity at the storage layer regardless of which client writes to the DB.
- **Query Performance:** Indexing `ledger_entries(account_id, created_at)` enables index-only or narrow index-range scans for per-account statements and time-ordered balance aggregations.
- **Real-DB Constraint Verification:** `test_ledger_schema.py` executes raw SQL via `asyncpg` against Testcontainers Postgres, asserting `CheckViolationError`, `InvalidTextRepresentationError`, and `ForeignKeyViolationError` directly from PostgreSQL.

---

## PAY-104 · Enforce Balanced Transactions in the Database

### What We Did
- Created Alembic migration `services/payments-api/alembic/versions/0003_enforce_balanced_transactions.py` defining:
  - PL/pgSQL trigger function `check_ledger_transaction_balanced()` that sums `DEBIT` vs `CREDIT` amounts per `(transaction_id, currency)` and raises `check_violation` (`23514`) if unbalanced.
  - `CONSTRAINT TRIGGER trg_ledger_entries_balanced` (`AFTER INSERT OR UPDATE OR DELETE ... DEFERRABLE INITIALLY DEFERRED FOR EACH ROW`).
- Updated `services/payments-api/tests/test_smoke.py` to expect Alembic revision `0003`.
- Added `services/payments-api/tests/test_balanced_transactions.py` using real `COMMIT`ting Postgres transactions to verify balanced multi-leg transactions commit while unbalanced or single-sided transactions fail at `COMMIT` and roll back completely.

### What We Learned
- **Deferred Constraint Triggers:** Because ledger entries are inserted row-by-row, balance checks must be `DEFERRABLE INITIALLY DEFERRED` so Postgres evaluates `debits == credits` at `COMMIT` rather than mid-transaction.
- **Database-Guaranteed Zero-Sum:** Even if application code has a bug or someone runs raw SQL, Postgres will never commit an unbalanced transaction.

### Explain Like I'm 10
Imagine putting groceries on a checkout belt one item at a time:
- If a rule checked *"Has the customer paid the full bill?"* after scanning just the **first** apple, nobody could ever buy anything!
- A **deferred trigger** waits until you say **"I'm done, check out now!" (`COMMIT`)**—then checks that the money paid equals the total bill. If it doesn't match, the whole checkout cancels and nothing is saved!

### Software Engineer Explanation
- **ACID-Boundary Invariant Enforcement:** Using PostgreSQL's `CREATE CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY DEFERRED` defers `SUM(debits) == SUM(credits)` validation to transaction `COMMIT`, allowing multi-row `INSERT`s within a transaction while strictly forbidding unbalanced commits.
- **Multi-Currency Grouping:** Grouping by `currency` inside `check_ledger_transaction_balanced()` ensures each currency leg balances independently and raises `SQLSTATE 23514` (`check_violation`).
- **Commit-Level Testing:** Unlike rollback-only unit fixtures, `test_balanced_transactions.py` exercises real `COMMIT` boundaries to verify that `INSERT`s succeed mid-transaction and `CheckViolationError` fires upon `COMMIT` with full rollback.

---

## PAY-105 · Append-Only Entries

### What We Did
- Created Alembic migration `services/payments-api/alembic/versions/0004_append_only_entries.py` defining:
  - PL/pgSQL function `prevent_ledger_entry_mutation()` raising `restrict_violation` (`23001`).
  - `BEFORE UPDATE OR DELETE ON ledger_entries FOR EACH ROW` trigger `trg_ledger_entries_immutable`.
- Updated `services/payments-api/tests/test_smoke.py` to expect Alembic revision `0004`.
- Updated `commit_conn` cleanup in `services/payments-api/tests/test_balanced_transactions.py` to use `TRUNCATE TABLE` (since `DELETE` is now blocked by the append-only trigger).
- Added `services/payments-api/tests/test_append_only_entries.py` verifying that both `UPDATE` and `DELETE` on `ledger_entries` raise `RestrictViolationError`.

### What We Learned
- **Triggers Over `REVOKE`:** A `BEFORE UPDATE OR DELETE` trigger blocks even the table owner/superuser from mutating posted ledger rows, whereas `REVOKE` only restricts non-owner roles.
- **Test Cleanup with `TRUNCATE`:** `TRUNCATE TABLE` bypasses row-level `BEFORE DELETE` triggers, making it ideal for resetting test tables while keeping `DELETE` strictly forbidden.

### Explain Like I'm 10
Think of `ledger_entries` as a **stone tablet** where you can only carve new lines at the bottom:
- If someone tries to use an eraser (`DELETE`) or chisel over an old number (`UPDATE`), a guard immediately yells *"Stop! Append-only!"* and refuses to let them touch it.

### Software Engineer Explanation
- **Storage-Layer Immutability:** Attaching a `BEFORE UPDATE OR DELETE` row trigger (`trg_ledger_entries_immutable`) guarantees append-only semantics across all database roles, preventing silent historical tampering or accidental `DELETE`s.
- **Auditability Guarantee:** Combined with `0003`'s deferred balance trigger, once a balanced transaction commits, its entries are permanently immutable; corrections must be modeled as compensating transactions.

---

## PAY-106 · `account_balances` with a Non-Negative Guard

### What We Did
- Added `AccountBalance` model to `services/payments-api/app/db/models.py` (`account_id`, `balance_minor`, `version`, `allow_negative`, `updated_at`).
- Created Alembic migration `services/payments-api/alembic/versions/0005_account_balances.py` with `CHECK (allow_negative OR balance_minor >= 0)` so customer accounts (`allow_negative = FALSE`) can never be overdrawn.
- Updated `tests/test_smoke.py` to expect revision `0005` and updated `tests/test_balanced_transactions.py` cleanup to include `account_balances`.
- Added `services/payments-api/tests/test_account_balances.py` verifying that Postgres blocks customer overdrafts (`CheckViolationError`), allows negative balances on `allow_negative = TRUE` system accounts, and supports `version`-based optimistic locking.

### What We Learned
- **Cached Balance + Overdraft Guard:** SQL `CHECK` constraints can't run `SUM()` across `ledger_entries`, so maintaining an `account_balances` projection lets Postgres itself enforce `balance_minor >= 0` on customer wallets.
- **Optimistic Locking (`version`):** Checking `WHERE account_id = $1 AND version = $2` prevents concurrent requests from double-spending the same balance.

### Explain Like I'm 10
Think of `account_balances` as a **digital piggy bank counter**:
- Instead of dumping out all 500 coins and counting them every time (`SUM(ledger_entries)`), you keep a sticky note on the piggy bank showing the current total (`balance_minor`).
- For customer piggy banks, there's a rule glued to the lid: **"Never go below `0`!"** (`CHECK (balance_minor >= 0)`). If someone tries to take ₹10 out of a ₹5 piggy bank, the piggy bank locks shut!

### Software Engineer Explanation
- **Materialized Projection with Storage-Layer Overdraft Guard:** `account_balances` caches `balance_minor` per `account_id` with `CHECK (allow_negative OR balance_minor >= 0)`, enforcing non-negative customer wallet invariants directly inside PostgreSQL while permitting contra/funding system accounts (`allow_negative = TRUE`).
- **Concurrency Control:** Including a monotonic `version` column enables optimistic concurrency control (`UPDATE ... WHERE version = expected_version`) alongside pessimistic locking (`SELECT ... FOR UPDATE`) in high-contention payment flows.

---

## PAY-107 · `post_transaction()` Function

### What We Did
- Created `services/payments-api/app/db/session.py` providing `build_session_factory()`, `async_session_factory`, and `get_session()` using `sqlalchemy.ext.asyncio`.
- Created `services/payments-api/app/services/ledger.py` implementing `post_transaction()` and `PostingLeg`:
  - Validates at least two positive legs with balanced debits and credits per currency.
  - Opens a single `async with session.begin():` ACID transaction.
  - Locks `accounts` and `account_balances` with `SELECT ... FOR UPDATE` in deterministic sorted `account_id` order (preventing deadlocks).
  - Inserts `LedgerTransaction` + `LedgerEntry` rows and updates `AccountBalance` (`balance_minor`, `version`) according to each account's `AccountType` normal balance.
- Added `services/payments-api/tests/test_post_transaction.py` verifying atomic multi-leg commits and full rollback on overdraft (`IntegrityError`), unbalanced legs, and missing accounts.

### What We Learned
- **Atomicity (All-or-Nothing):** Wrapping transaction insert, entry inserts, and balance updates inside one `async with session.begin():` block guarantees a failure at any step leaves zero partial rows behind.
- **Deadlock Prevention:** Always locking `account_balances` rows in sorted `account_id` order prevents circular lock waits under concurrent transfers.
- **Normal Balance Math:** `CREDIT` increases `LIABILITY`/`EQUITY`/`REVENUE` accounts and decreases `ASSET`/`EXPENSE` accounts; `DEBIT` does the opposite.

### Explain Like I'm 10
Imagine trading Pokémon cards with a friend:
- You have to **(1)** write the trade in the logbook, **(2)** hand over your Pikachu, and **(3)** update your card counter.
- `post_transaction()` puts a **magic bubble** around all 3 steps: if Step 3 fails (because you don't actually have a Pikachu!), the magic bubble pops and **even Step 1 in the logbook disappears** so nobody gets cheated!

### Software Engineer Explanation
- **Transactional Boundary:** `post_transaction()` executes `LedgerTransaction` creation, `LedgerEntry` appends, and `AccountBalance` updates within a single PostgreSQL ACID transaction (`async with session.begin():`), ensuring full rollback on any domain, constraint, or infrastructure failure.
- **Deterministic Pessimistic Locking:** Acquiring row locks (`SELECT ... FOR UPDATE`) ordered by `Account.id` eliminates lock-order inversion deadlocks between concurrent transfers touching overlapping account pairs.

---

## PAY-108 · Property-Based Tests

### What We Did
- Added `hypothesis>=6.120.0` to `[project.optional-dependencies] dev` in `services/payments-api/pyproject.toml` and installed it into `.venv`.
- Created `services/payments-api/tests/test_ledger_properties.py` with:
  - A Hypothesis property test (`@settings(max_examples=1000)`) generating 1,000 random sequences of transfers and asserting after every step that no customer wallet goes negative, the global balance sum is `0`, and `total_debits == total_credits`.
  - A randomized real-Postgres test exercising `post_transaction()` across random transfers and overdrafts and asserting the exact same invariants in `account_balances` and `ledger_entries`.

### What We Learned
- **Property-Based Testing:** Instead of checking a few hand-picked examples, Hypothesis generates 1,000 random event sequences to stress-test financial invariants (*conservation of money* and *non-negative wallets*).

### Explain Like I'm 10
Instead of testing your piggy-bank rules with just 2 examples you made up, **Hypothesis** is a robot that tries **1,000 random games** of kids trading coins back and forth—trying to trick your math! If after 1,000 random games nobody ever has negative coins and the total coins never change, your rules are rock-solid.

### Software Engineer Explanation
- **Invariant-Driven Fuzzing:** Using Hypothesis (`max_examples=1000`) validates double-entry conservation (`SUM(balances) == 0`, `SUM(debits) == SUM(credits)`) and non-negativity (`balance >= 0`) across arbitrary transfer graphs, complementing targeted `post_transaction()` database integration tests.

---

## PAY-109 · Reversals as Compensating Transactions

### What We Did
- Added `reverses_transaction_id` (`UUID`, `UNIQUE`, self-FK, `CHECK (reverses_transaction_id <> id)`) to `LedgerTransaction` in `services/payments-api/app/db/models.py` and Alembic migration `0006_transaction_reversals.py`.
- Refactored `post_transaction()` in `services/payments-api/app/services/ledger.py` around `_post_transaction_in_tx()` and added `reverse()`:
  - Locks the original `LedgerTransaction` (`FOR UPDATE`), verifies it exists and hasn't already been reversed, flips every entry (`DEBIT` ↔ `CREDIT`), and posts a linked compensating transaction atomically.
- Updated `tests/test_smoke.py` to expect revision `0006`.
- Added `services/payments-api/tests/test_reversals.py` verifying original rows remain untouched, balances are fully restored, and double-reversals raise `AlreadyReversedError`.

### What We Learned
- **Compensating Transactions:** In an append-only ledger, refunds/voids never mutate old rows—they append opposite entries linked to the original transaction.
- **Single-Reversal Guarantee:** Combining `FOR UPDATE` on the original transaction row with a `UNIQUE` `reverses_transaction_id` constraint prevents duplicate refunds under concurrency.

### Explain Like I'm 10
Because our ledger is written in **pen** (never pencil!), if you accidentally charged someone ₹50 and need to refund it, you don't scribble out the old line—you write a **new line** right below it: *"Undo receipt #101: give ₹50 back!"* That way everyone can see both the mistake and the refund, and the piggy banks go right back to their original totals!

### Software Engineer Explanation
- **Immutable Compensating Postings:** `reverse()` preserves full audit history by appending a balanced contra-transaction linked via `reverses_transaction_id` rather than mutating `ledger_entries`.
- **Idempotent Reversal Guard:** Acquiring `SELECT ... FOR UPDATE` on the target `ledger_transactions` row plus enforcing a `UNIQUE` index on `reverses_transaction_id` eliminates concurrent double-reversal race conditions.

---

## PAY-201 · API Contract (`POST /v1/payments` & `GET /v1/payments/{id}`)

### What We Did
- Created `services/payments-api/app/schemas/errors.py` defining a standard `ErrorResponse` (`error.code`, `error.message`, `error.request_id`, `error.details`) with Swagger examples.
- Created `services/payments-api/app/schemas/payments.py` defining `PaymentStatus`, `CreatePaymentRequest` (enforcing `StrictInt > 0`, 3-letter currency, and distinct source/destination accounts), and `PaymentResponse` with Swagger examples.
- Created `services/payments-api/app/api/v1/payments.py` exposing `POST /v1/payments` (`201`) and `GET /v1/payments/{payment_id}` (`200` / `404`), plus `APIError` for structured domain errors.
- Registered the router and global `APIError` / `RequestValidationError` handlers in `services/payments-api/app/main.py` so every error includes `request_id` in the standard `ErrorResponse` envelope.
- Added `services/payments-api/tests/test_payments_contract.py` verifying `/openapi.json` examples, integer-only `POST /v1/payments`, and standard `ErrorResponse` on `422` and `404`.

### What We Learned
- **Contract-First API Design:** Defining Pydantic request/response/error schemas and Swagger examples early gives frontend and QA a concrete contract before persistence and idempotency logic are wired in.
- **Consistent Error Envelope:** Custom FastAPI exception handlers ensure validation (`422`) and domain (`404`, `409`) errors share one predictable JSON structure with `request_id` correlation.

### Explain Like I'm 10
Think of an **API contract** like a restaurant menu before the kitchen starts cooking:
- It shows the exact **order form** (`CreatePaymentRequest`), what the **receipt** looks like (`PaymentResponse`), and what the **sorry note** looks like if you ask for something unavailable (`ErrorResponse`)—with sample pictures right in Swagger (`/docs`)!

### Software Engineer Explanation
- **OpenAPI-Driven Contracts:** Explicit `response_model`, `responses={...}`, and `ConfigDict(json_schema_extra={"examples": ...})` on `CreatePaymentRequest`, `PaymentResponse`, and `ErrorResponse` generate complete OpenAPI 3.1 documentation in `/docs`.
- **Uniform Error Serialization:** Overriding `RequestValidationError` and `APIError` handlers guarantees all client/domain errors emit the `ErrorResponse` envelope enriched with `request_id_ctx.get()`.

---

## PAY-202 · Merchant API-Key Authentication

### What We Did
- Added `Merchant` model (`id`, `name`, `api_key_hash` `VARCHAR(64) UNIQUE`, `is_active`, `created_at`) to `services/payments-api/app/db/models.py` and Alembic migration `0007_merchants.py`.
- Created `services/payments-api/app/core/exceptions.py` (`APIError`) and `services/payments-api/app/core/security.py`:
  - `hash_api_key()` computes the SHA-256 hex digest of an API key.
  - `require_merchant()` extracts `X-API-Key` via FastAPI's `APIKeyHeader`, queries active `Merchant` rows by hash, verifies equality in constant time with `hmac.compare_digest()`, and raises `401 UNAUTHORIZED` on failure.
- Protected `POST /v1/payments` and `GET /v1/payments/{payment_id}` with `Depends(require_merchant)`.
- Updated `tests/test_smoke.py` (`0007`), `tests/test_payments_contract.py` (with valid merchant headers), and added `tests/test_auth.py` verifying `401` on missing/wrong/inactive keys and asserting raw keys never appear in logs.

### What We Learned
- **Hash API Keys at Rest:** Storing SHA-256 digests instead of raw keys protects credentials if a database backup leaks.
- **Constant-Time Comparison:** `hmac.compare_digest()` prevents timing side-channel leaks when comparing key digests.
- **Zero Secret Logging:** Middleware and error handlers never log request headers or raw keys, and `caplog` tests verify secrets stay out of logs.

### Explain Like I'm 10
Think of an API key like a **secret clubhouse password**:
- Instead of writing the actual password in the guestbook, the bouncer writes down its **scrambled fingerprint** (SHA-256 hash).
- When a merchant shows up, the bouncer scrambles their key and checks if the fingerprints match—and always takes the exact same amount of time (`compare_digest`) so nobody can guess letters by timing the bouncer!
- And the bouncer **never** writes the secret password onto the daily log sheet.

### Software Engineer Explanation
- **OWASP API Security (Broken Authentication):** `merchants.api_key_hash` stores 64-char SHA-256 hex digests (never plaintext keys); `require_merchant` performs indexed hash lookup on `is_active = TRUE` and validates with `hmac.compare_digest` to prevent timing attacks.
- **Log Hygiene:** `RequestContextMiddleware` logs only method, path, status, and latency, and `tests/test_auth.py` asserts via `caplog` that neither valid nor invalid raw keys leak into application logs.

---

### Troubleshooting Note · `pytest-asyncio` & `asyncpg` Closed Event Loop (`AttributeError: 'NoneType' object has no attribute 'send'`)

- **What Happened:** After adding DB-backed auth (`get_session`), the first HTTP test passed, and the next HTTP test crashed inside `asyncpg` with `AttributeError: 'NoneType' object has no attribute 'send'`.
- **Why:** `pytest-asyncio` (with `function` loop scope) creates a brand-new `asyncio` event loop for each test and closes it when the test finishes. `app/db/session.py` cached a module-level `AsyncEngine` connection pool bound to **Test 1's event loop**—so **Test 2** tried to reuse a dead socket/loop.
- **How We Fixed It:** Overrode `app.dependency_overrides[get_session]` inside `conftest.py`'s `client` fixture to build a fresh `AsyncEngine` on each test's event loop and `await engine.dispose()` in `finally:`.
- **Key Takeaway:** Never share a module-level async DB connection pool across tests that each spin up their own event loop—always scope test engines/pools to the test's loop (or override the FastAPI dependency in `conftest.py`).

---

## PAY-203 · Idempotency Table and Required Header

### What We Did
- Added `IdempotencyStatus` (`IN_PROGRESS`, `COMPLETED`, `FAILED`) and `IdempotencyKey` model to `services/payments-api/app/db/models.py` with composite primary key `(merchant_id, key)`, `request_hash`, `status`, `response_code`, and `JSONB` `response_body`.
- Created Alembic migration `0008_idempotency_keys.py` (`idempotency_status` enum + `idempotency_keys` table + FK to `merchants.id`).
- Enforced `Idempotency-Key` header on `POST /v1/payments` in `services/payments-api/app/api/v1/payments.py`, returning `400 MISSING_IDEMPOTENCY_KEY` when missing or blank.
- Updated `tests/test_smoke.py` (`0008`), `tests/test_auth.py`, and added `tests/test_idempotency_schema.py`.

### What We Learned
- **Merchant-Scoped Keys:** Using `(merchant_id, key)` as the composite primary key ensures two merchants can safely use the same key (like `"order-1"`) without colliding, while blocking duplicate keys for the same merchant.
- **Explicit `400` vs. Default `422`:** FastAPI's required `Header(...)` returns `422` by default; checking `Idempotency-Key` explicitly lets us return `400 Bad Request` cleanly.

### Explain Like I'm 10
Think of `Idempotency-Key` like a **claim ticket** at a coat check:
- You're not allowed to drop off a coat without a ticket number (`400` if missing!).
- Every merchant has their own ticket board (`(merchant_id, key)`), so Merchant A's ticket `#1` and Merchant B's ticket `#1` never get mixed up!

### Software Engineer Explanation
- **Tenant-Isolated Idempotency Store:** Modeling `idempotency_keys` with `PRIMARY KEY (merchant_id, key)` and `JSONB` `response_body` enables lock/insert-first idempotency without cross-merchant key collisions.
- **HTTP Contract Enforcement:** Explicitly validating `Idempotency-Key` in `create_payment` produces a deterministic `400 Bad Request` (`MISSING_IDEMPOTENCY_KEY`) instead of FastAPI's `422` schema error.

---

## PAY-204 · Idempotent Processing (Happy Path)

### What We Did
- Added `Payment` model to `services/payments-api/app/db/models.py` and Alembic migration `0009_payments.py`.
- Created `services/payments-api/app/services/payments.py` implementing `create_idempotent_payment()` and `get_payment_for_merchant()`:
  - Inserts into `idempotency_keys` with `ON CONFLICT (merchant_id, key) DO NOTHING RETURNING key`.
  - If inserted: posts the double-entry ledger transaction (`_post_transaction_in_tx`), creates the `Payment` row, and updates `idempotency_keys` to `COMPLETED` with `response_code = 201` and `response_body`.
  - If conflicted: reads the existing record and branches on `status` (`COMPLETED` replays the exact stored response; `IN_PROGRESS` returns `409`; `FAILED` returns stored error).
- Wired `POST /v1/payments` and `GET /v1/payments/{payment_id}` in `app/api/v1/payments.py` to the real service.
- Added `services/payments-api/tests/test_idempotency_happy_path.py` verifying identical `201` responses on retry, single `ledger_transactions` / `payments` row creation, single balance debit, and `GET /v1/payments/{id}` retrieval.

### What We Learned
- **`INSERT ... ON CONFLICT DO NOTHING`:** Lets PostgreSQL atomically elect one winner under concurrent retries without race-prone `SELECT`-then-`INSERT` logic.
- **Response Replay:** Storing `response_code` and `JSONB` `response_body` on `idempotency_keys` guarantees retries return byte-for-byte identical responses without re-executing ledger postings.

### Explain Like I'm 10
Imagine ordering a pizza with a **receipt number** (`Idempotency-Key`):
- The first time you say *"Make order #555"*, the kitchen writes `#555` on the board, bakes the pizza, and saves a photocopy of your receipt.
- If your phone glitches and sends *"Make order #555"* a second time, the kitchen sees `#555` is already on the board—so they **don't bake a second pizza or charge you twice**; they just hand you the exact same receipt photocopy!

### Software Engineer Explanation
- **Atomic Idempotency Claim:** `pg_insert(IdempotencyKey).on_conflict_do_nothing(index_elements=["merchant_id", "key"]).returning(...)` acquires an atomic claim in PostgreSQL before running `_post_transaction_in_tx()` and persisting `Payment` within the same ACID transaction.
- **Deterministic Replay:** Canonicalized SHA-256 request hashing (`compute_request_hash`) and `JSONB` response persistence allow safe replay on `COMPLETED` keys and `409 Conflict` signaling on `IN_PROGRESS` keys.

---

## PAY-205 · Duplicate In Flight and Mismatched Payload

### What We Did
- Added `services/payments-api/tests/test_idempotency_conflicts.py` exercising the two conflict paths in `create_idempotent_payment()`:
  - **In-flight (`409 Conflict`):** Sending a request whose `(merchant_id, key)` is currently `IN_PROGRESS` returns `409 IDEMPOTENCY_IN_PROGRESS`.
  - **Mismatched payload (`422 Unprocessable`):** Reusing an `Idempotency-Key` with a different request body (`amount: 3000` vs `2000`) returns `422 IDEMPOTENCY_PAYLOAD_MISMATCH` without creating a second transaction or changing balances.

### What We Learned
- **Canonical Request Hashing:** Comparing SHA-256 of canonicalized JSON prevents silent bugs where a client accidentally reuses an old `Idempotency-Key` for a new amount or recipient.
- **Explicit In-Flight Signaling (`409`):** Returning `409 Conflict` on `IN_PROGRESS` keys tells clients to back off and retry safely rather than returning partial state.

### Explain Like I'm 10
- **409 (In-Flight):** You ask the kitchen *"Is order #555 done?"* while the chef is still baking it—the cashier says *"Hold on, we're still making #555 right now! Ask again in a second."*
- **422 (Mismatched Payload):** You hand the cashier ticket `#555` (which was for a **cheese pizza**) and ask for **ice cream** instead—the cashier says *"Hey! Ticket #555 was already used for something different!"*

### Software Engineer Explanation
- **Payload Integrity Verification:** `compute_request_hash()` hashes sorted canonical JSON (`json.dumps(..., sort_keys=True, separators=(",", ":"))`) so any parameter mutation under an existing `(merchant_id, key)` fails deterministically with `422 IDEMPOTENCY_PAYLOAD_MISMATCH`.
- **Concurrency Conflict Handling:** Detecting `IdempotencyStatus.IN_PROGRESS` surfaces `409 Conflict` (`IDEMPOTENCY_IN_PROGRESS`) cleanly to callers.

---

## PAY-206 · Crash Recovery for Stuck Keys

### What We Did
- Added `idempotency_lock_timeout_seconds: int = 30` to `Settings` in `services/payments-api/app/config.py`.
- Added `locked_at` (`TIMESTAMPTZ`, `NOT NULL`, `server_default=now()`) to `IdempotencyKey` (`app/db/models.py`) and Alembic migration `0010_idempotency_locked_at.py`.
- Updated `create_idempotent_payment()` in `services/payments-api/app/services/payments.py` to atomically reclaim expired `IN_PROGRESS` keys (`UPDATE ... WHERE status = 'IN_PROGRESS' AND request_hash = ... AND locked_at < stale_before RETURNING key`) and process the payment in one ACID transaction.
- Updated `tests/test_smoke.py` (`0010`) and added `services/payments-api/tests/test_idempotency_recovery.py` verifying fresh `IN_PROGRESS` keys return `409` while expired stuck keys are reclaimed and succeed exactly once.

### What We Learned
- **Leased Locks (`locked_at`):** Without a lock expiration timestamp, a process crash mid-request would leave an `Idempotency-Key` stuck in `IN_PROGRESS` permanently.
- **Atomic Conditional Reclaim:** Using `UPDATE ... WHERE locked_at < stale_before RETURNING key` ensures only one retrying worker can reclaim an expired key.

### Explain Like I'm 10
Imagine a bathroom stall with a broken lock if someone climbs out the window:
- Normally, while someone is inside (`IN_PROGRESS`), the sign says **"Occupied (`409`)"**.
- **`locked_at`** is a timer on the door: if 30 seconds pass and nobody is actually inside anymore (the worker crashed!), the janitor unlocks the door so the next retry can finish the job **once**!

### Software Engineer Explanation
- **Crash-Safe Lease Reclamation:** Persisting `locked_at` with a configurable TTL (`idempotency_lock_timeout_seconds`) bounds the duration of `IN_PROGRESS` locks; expired locks are atomically reclaimed via conditional `UPDATE ... RETURNING` guarded by `request_hash` equality, and safe replay is preserved by single-transaction ledger execution.

---

## PAY-207 · Parallel Duplicate Test

### What We Did
- Added `services/payments-api/tests/test_parallel_duplicates.py` firing **50 simultaneous identical `POST /v1/payments` requests** via `asyncio.gather()`.
- Verified every response is either an identical `201` replay or `409`, while Postgres contains **exactly 1 `Payment`**, **1 `LedgerTransaction`**, and **1 debit** (`100,000` → `97,500`).

### What We Learned
- **PostgreSQL Unique-Index Serialization:** When 50 concurrent transactions run `INSERT INTO idempotency_keys ... ON CONFLICT DO NOTHING`, Postgres's unique-index row lock ensures only 1 transaction wins and executes the payment, while the rest wait and replay the committed `201` response (or return `409`).

### Explain Like I'm 10
Imagine 50 kids all yelling *"Make order #1!"* into the kitchen at the exact same second:
- Because only **one** person can write `#1` on the chalkboard first (`ON CONFLICT DO NOTHING`), the other 49 all stop, look at the board, and get a photocopy of the exact same receipt—so only **1** pizza ever gets baked!

### Software Engineer Explanation
- **High-Concurrency Idempotency Verification:** `asyncio.gather()` drives 50 concurrent requests against `create_idempotent_payment()`, proving PostgreSQL's `ON CONFLICT DO NOTHING` + unique `(merchant_id, key)` index prevents duplicate ledger postings under bursty retry storms.

---

## PAY-208 · Redis Fast Path for Completed Responses

### What We Did
- Added `idempotency_cache_ttl_seconds: int = 86400` to `Settings` in `services/payments-api/app/config.py`.
- Created `services/payments-api/app/core/redis.py` with `get_redis_client()`, `get_cached_idempotency()`, and `set_cached_idempotency()` (using `SET ... EX <ttl>`), failing open on Redis errors so Postgres remains the source of truth.
- Wired cache-aside into `POST /v1/payments` (`app/api/v1/payments.py`): checks Redis before calling `create_idempotent_payment()`, enforces `IDEMPOTENCY_PAYLOAD_MISMATCH` (`422`) on cache hits too, and caches `201` responses on miss.
- Added `services/payments-api/tests/test_redis_idempotency_cache.py` (with a real `redis:7-alpine` Testcontainer) verifying cache hits skip Postgres and `FLUSHDB` falls back cleanly to Postgres with zero duplicate transactions.

### What We Learned
- **Cache-Aside Pattern:** Redis serves fast-path reads for completed idempotent responses with a TTL (`EX`), while PostgreSQL stays the authoritative source of truth.
- **Fail-Open Caching:** Wrapping cache reads/writes in `try/except` ensures a Redis restart or `FLUSHDB` never breaks payment correctness.

### Explain Like I'm 10
Think of **Redis** as a sticky note taped right on the cashier's monitor, and **Postgres** as the big filing cabinet in the back:
- After finishing order `#555`, the cashier tapes a copy of the receipt onto the monitor (`SET ... EX 86400`).
- If you ask for `#555` again, the cashier grabs the sticky note in 1 millisecond without walking to the filing cabinet!
- If someone wipes the monitor clean (`FLUSHDB`), no problem—the cashier just walks to the filing cabinet (Postgres), gets the real receipt, and tapes a new sticky note up!

### Software Engineer Explanation
- **Cache-Aside with TTL (`SET EX`):** `POST /v1/payments` probes `idem:{merchant_id}:{key}` in Redis before invoking `create_idempotent_payment()`; hits verify `request_hash` and short-circuit DB idempotency/ledger reads, while misses fall back to Postgres and asynchronously populate Redis with `EX` expiration.
- **Authoritative Persistence:** Because `idempotency_keys` and `ledger_transactions` live in PostgreSQL, cache eviction, `FLUSHDB`, or Redis unavailability degrades latency gracefully without compromising exactly-once semantics.

---

## PAY-209 · Idempotency Key Retention Job

### What We Did
- Added `prune_expired_idempotency_keys()` in `services/payments-api/app/services/payments.py` and CLI job `services/payments-api/app/jobs/prune_idempotency_keys.py` (with `make prune-idempotency` target in `Makefile`).
- Documented the 24-hour retention rule (matching Stripe's policy and our 24h Redis TTL) in `README.md`.
- Added `services/payments-api/tests/test_idempotency_retention.py` verifying keys older than 24 hours are deleted while newer keys remain.

### What We Learned
- **Bounded Table Growth:** Pruning `idempotency_keys` older than 24 hours keeps the table fast and aligned with the 24-hour Redis cache TTL.

### Explain Like I'm 10
Just like a coffee shop throws away yesterday's paper order slips at the end of the day so the counter doesn't overflow, `prune_idempotency_keys` cleans out old receipts after **24 hours** while keeping today's slips safe.

### Software Engineer Explanation
- **Scheduled Retention Hygiene:** `prune_expired_idempotency_keys()` performs a single set-based `DELETE WHERE created_at < now() - interval '24 hours'`, keeping index size bounded and matching Stripe's documented 24h idempotency window.

---

## PAY-210 · Per-Merchant Rate Limit with a Redis Lua Token Bucket

### What We Did
- Added `rate_limit_capacity` and `rate_limit_refill_per_second` to `Settings` (`app/config.py`) and header support on `APIError` (`app/core/exceptions.py`, `app/main.py`).
- Created `services/payments-api/app/core/rate_limit.py` implementing an atomic Redis Lua token bucket (`EVAL`) and `enforce_merchant_rate_limit()` dependency returning `429 RATE_LIMIT_EXCEEDED` with a `Retry-After` header when empty (failing open if Redis is unavailable).
- Added `services/payments-api/tests/test_rate_limit.py` simulating a 12-request burst across **2 independent FastAPI replicas** sharing one `redis:7-alpine` container, proving the global `capacity=6` limit is enforced across both replicas and isolated per merchant.

### What We Learned
- **Why Lua `EVAL`:** Running refill + check + decrement inside a single Redis Lua script makes the token bucket atomic, preventing race conditions when multiple API replicas share one limit.
- **`Retry-After` Header:** Returning `429` with `Retry-After` tells well-behaved clients exactly how many seconds to wait before retrying.

### Explain Like I'm 10
Imagine a carnival ride where two ticket booths (`Replica 1` and `Replica 2`) share **one jar of 6 tokens** in the middle:
- Before letting someone on, the booth checks the shared jar in one quick grab (Lua script).
- Once all 6 tokens are gone, both booths say *"Bucket's empty! Come back in X seconds!"* (`429` + `Retry-After`).

### Software Engineer Explanation
- **Distributed Atomic Rate Limiting:** Executing the token-bucket refill and decrement inside Redis `EVAL` guarantees linearizable per-merchant enforcement across horizontally scaled API replicas (`rl:merchant:{merchant_id}`), returning `429 Too Many Requests` with `Retry-After` when tokens `< 1` and failing open on Redis outages.
