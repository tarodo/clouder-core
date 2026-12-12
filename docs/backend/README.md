# Backend

Lambda runtimes, vendor integrations, and the data-access layer.

- [Handlers](handlers.md) — entry points: API, worker, search, spotify, vendor_match, migration.
- [Vendor providers](providers.md) — Protocol pattern, `VENDORS_ENABLED`, adding a vendor.
- [Database client](data-api.md) — `PgClient` on RDS PostgreSQL, the `DataAPIClient` interface, retry policy, transactions, `find_identities`.
- [Testing](testing.md) — pytest setup, `FakeDataAPI`, what it misses.
- [Gotchas](gotchas.md) — backend-only sharp edges.

See also [`docs/architecture.md`](../architecture.md), [`docs/adr/`](../adr/).
