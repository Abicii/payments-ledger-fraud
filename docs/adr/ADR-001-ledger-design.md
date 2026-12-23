# ADR-001: Double-Entry Ledger Design

- **Status:** Accepted
- **Ticket:** PAY-101
- **Date:** 2026-12-23

## Context

In a naive payments system, balances are stored as mutable columns (e.g., `UPDATE users SET balance = balance - 5000`). Under retries, partial failures, or bugs, mutable balances leave no audit trail, make reconciliation impossible, and risk silent money creation or loss.

We need a ledger model that guarantees financial correctness, full auditability, and safe concurrency.

## Decision

We will model all money movement using an **append-only, double-entry ledger** in PostgreSQL, storing all monetary amounts as **64-bit integers in minor units** (e.g., cents/paise, never floating-point).

### 1. Account Types

Every account belongs to one of five standard accounting categories, with a defined **normal balance** (the side that increases the account):

| Account Type | Meaning in Our System | Normal Balance | Examples |
| :--- | :--- | :--- | :--- |
| **Asset** | Resources we hold or are owed | Debit | `platform_bank_cash`, `card_settlement_receivable` |
| **Liability** | Money we owe to external parties | Credit | `user_wallet:alice`, `merchant_payable:bob` |
| **Equity** | Owner capital / retained earnings | Credit | `system_initial_capital` |
| **Revenue** | Income earned by the platform | Credit | `platform_fee_revenue` |
| **Expense** | Costs incurred by the platform | Debit | `processor_fee_expense` |

*(Balances follow the fundamental accounting equation: `Assets = Liabilities + Equity + (Revenue - Expenses)`.)*

### 2. What an Entry Is

Money moves via **Transactions** (journal entries), each composed of **two or more Entries** (lines):

- **Ledger Transaction:** Represents one atomic business event (e.g., deposit, payment, refund, payout) with an `id`, `idempotency_key`, `reference`, and `created_at`.
- **Ledger Entry (Line):** Belongs to one transaction and one account, specifying:
  - `account_id`
  - `direction` (`DEBIT` or `CREDIT`)
  - `amount` (positive integer in minor units, e.g., `5000` for \$50.00)
  - `currency` (ISO 4217 code, e.g., `USD`)

**Example — Alice pays Merchant Bob \$50.00 with a \$2.00 platform fee:**
1. `DEBIT` `user_wallet:alice` — `5000`
2. `CREDIT` `merchant_payable:bob` — `4800`
3. `CREDIT` `platform_fee_revenue` — `200`

### 3. Non-Negotiable Invariants

1. **Debits Equal Credits (`SUM(debits) == SUM(credits)`):**
   Every transaction must balance to zero per currency. Money cannot be created or destroyed—only transferred between accounts. This is enforced atomically inside a single database transaction before commit.
2. **Entries Are Immutable (Append-Only):**
   Posted ledger transactions and entries are **never** `UPDATE`d or `DELETE`d. Corrections, chargebacks, or refunds are recorded by appending a **new reversing/compensating transaction** that preserves the full historical audit trail.
3. **Balances Are Derived (or Cached, Never Source of Truth):**
   An account's authoritative balance is always derived from its entries (`SUM(credits) - SUM(debits)` for credit-normal accounts; `SUM(debits) - SUM(credits)` for debit-normal accounts). If we maintain a cached balance column/table for O(1) reads or concurrency locking, it is strictly a **projection** of the entries and must always be reproducible by summing the ledger.

## Consequences

- **Pros:** Complete auditability, provable zero-sum integrity, straightforward reconciliation against external bank/processor statements, and safe idempotent retries.
- **Cons:** Slightly more schema and query complexity than a single `balance` column; high-volume accounts may eventually require cached/materialized balances or row-level locking (`SELECT ... FOR UPDATE`) to prevent overdrafts under concurrent writes.
