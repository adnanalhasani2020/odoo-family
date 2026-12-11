# Family release readiness — 2026-12-12

This is an integration candidate, not a production release. The version branch
20.0 and main were both at c32cd638 when reviewed. The tracked POS candidate
314e078 had 19 commits ahead, 42 changed files relative to 20.0, and the
private isolated runtime gate reported 36/36 family tests, 8/8 identity tests
and two independent PostgreSQL cap-contention cases passing. The untracked
goods/refund candidate 6e1bb31 had 34/34 family tests and passed the same identity
and concurrency gates. The present candidate combines that tracked branch with
the new mobile catalog/history branch; it requires its own runtime result.

## Remaining work, ordered by importance

1. Release integration: review combined candidate, run private runtime gate,
   verify fresh installation and upgrade from the existing 20.0 version on
   disposable databases. No production data or secrets in public CI.
2. HTTP/session and security: authenticated route-level tests (not only model
   services), malicious payloads, unauthorized account/company access, rate
   limits beyond invitations, native record rules and direct RPC review.
3. Native merchant UI: POS manager preparation/challenge/refund actions are
   currently callable server-side; build a proper merchant interface and
   access-controlled workflow, not a second POS engine. Mobile family UI is
   not part of this repository and must consume the existing API.
4. Multi-merchant scope: company is the merchant boundary. Shared native
   catalog products are not proof of store-specific availability; distinguish
   actual branches, pricing and merchant account terms before expanding scope.
5. Stock and accounting: separate-transaction inventory contention against
   ordinary POS, native settlement/reconciliation cases, multi-location,
   packaging/consignment, deferred delivery, mixed lot lines and advanced
   tax/rounding need review. No offline delegated checkout.
6. Operations: real notification transport delivery, scheduled task execution,
   backups, load tests and release/upgrade monitoring.
7. Localization: deferred by product decision; preserve native translation
   hooks and stable machine-readable codes. Other Odoo versions require
   separate ports and tests.

No duplicate login, product, warehouse, sale, POS, invoice or ledger system.
Phone identity remains an independent required dependency. Do not present
successful isolated tests as production certification.
