# Private runtime test gate

The family repository is public but the real phone identity dependency is
private. Do not upload its source, access token, private logs or database
to the public family repository or public Actions artifacts. No dummy
identity addon is used in these tests.

On a trusted Ubuntu test host, install PostgreSQL, the pinned Odoo source
requirements in a Python 3.12 virtual environment, and clone all three
repositories with the owner's existing private access. Start PostgreSQL
and use a dedicated test database role with CREATEDB (not production
credentials). Use libpq PGHOST/PGPORT/PGUSER and an appropriate password
file or local authentication; the script does not print credentials.

Reviewed dependency revisions:
- Odoo 20.0: b08abc76c8ba3bb31fa4490fd70220c455a9a92b
- Phone identity 20.0: c9c6cab19b97ca8b207acdc0568103be31e28b78

```bash
export ODOO_ROOT=/path/to/odoo
export PHONE_ROOT=/path/to/odoo-phone-identity
export PYTHON=/path/to/venv/bin/python
bash checks/run_odoo_tests.sh core
bash checks/run_odoo_tests.sh full
```

Core is smaller; full includes Sale, Stock, POS and their native dependencies.
Both create fresh randomly named PostgreSQL databases and private data/log
directories, use an isolated Odoo config, disable HTTP and cron, install real
addons and execute the tagged tests. No existing database is selected or
deleted. Review the retained log and remove the generated test database only
after inspection. The parser rejects nonzero exit, missing/zero test count,
and reported failures. A summary alone cannot establish full coverage;
inspect individual test execution and run security/concurrency, UI/offline,
accounting correction and stock tests separately.

The public Actions job checks syntax and the runtime-log parser only.
Runtime execution has succeeded in the private CI environment for pinned
candidate revisions; see docs/release_readiness.md for scope and remaining gates. The POS fixture uses native CommonPosTest and deliberately checks
the actual pay_later invoice flow, not a mocked success.

The full profile additionally executes a separate Odoo shell concurrency gate
on the freshly created disposable database. Two independent PostgreSQL cursors
establish the same repeatable-read snapshot and contend for individual and
shared caps. Each case requires exactly one committed purchase, one business
rejection after a serialization/deadlock retry, and the correct resulting cap.
Synthetic data is retained in that test database only; never run on production.
This is not yet end-to-end concurrency coverage of every native checkout adapter.
