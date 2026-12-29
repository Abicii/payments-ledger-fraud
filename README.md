# Payments Ledger & Fraud Simulation

[![CI](https://github.com/Abicii/payments-ledger-fraud/actions/workflows/ci.yml/badge.svg)](https://github.com/Abicii/payments-ledger-fraud/actions/workflows/ci.yml)

Simulated payments backend featuring idempotent payment APIs, a double-entry ledger, outbox events, and fraud scoring with fallback mechanisms.

## Tech Stack

- **Backend**: FastAPI, Python 3.11+
- **Data & Messaging**: PostgreSQL, Redis
- **Frontend**: React
- **Code Quality**: Ruff (linting & formatting), pre-commit

## Getting Started

### Prerequisites

- Python 3.11+
- Docker & Docker Compose
- Git

### Local Development Setup

1. **Clone the repository and switch to the development branch:**
   ```bash
   git checkout develop
   ```

2. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # Linux / macOS:
   source .venv/bin/activate
   ```

3. **Install development dependencies:**
   ```bash
   pip install -e ".[dev]"
   ```

4. **Install pre-commit hooks:**
   ```bash
   pre-commit install
   ```

### Running with Docker Compose

Start Postgres, Redis, and `payments-api`:
```bash
docker compose up -d --build
```

Check service health:
```bash
docker compose ps
curl http://localhost:8000/health
```

Stop containers (preserving database volumes):
```bash
docker compose down
```

## Code Quality

Run lint checks with Ruff:
```bash
ruff check .
```

Format code with Ruff:
```bash
ruff format .
```

Run pre-commit hooks manually on all files:
```bash
pre-commit run --all-files
```

## Idempotency Key Retention Policy

Following Stripe's 24-hour idempotency key retention rule, `idempotency_keys` rows (and Redis fast-path cache entries) are retained for **24 hours** (`IDEMPOTENCY_RETENTION_HOURS=24`, `IDEMPOTENCY_CACHE_TTL_SECONDS=86400`).

Run the retention cleanup job manually or via cron/scheduled task:
```bash
docker compose exec payments-api python -m app.jobs.prune_idempotency_keys
# or: make prune-idempotency
```
