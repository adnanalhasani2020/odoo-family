#!/usr/bin/env bash
# Run in a private local/test environment with the real phone addon installed
# in the supplied checkout. Never use a production database.
set -euo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
: "${ODOO_ROOT:?Set ODOO_ROOT to the Odoo 20 checkout}"
: "${PHONE_ROOT:?Set PHONE_ROOT to the actual private phone-identity checkout}"
PYTHON="${PYTHON:-python3}"
PROFILE="${1:-full}"
case "$PROFILE" in
  core) MODULES=matjari_phone_identity,matjari_family,matjari_family_commerce
        TAGS=/matjari_family,/matjari_family_commerce ;;
  full) MODULES=matjari_phone_identity,matjari_family,matjari_family_commerce,matjari_family_sale,matjari_family_stock,matjari_family_pos,matjari_family_pos_stock,matjari_family_chat
        TAGS=/matjari_family,/matjari_family_commerce,/matjari_family_sale,/matjari_family_stock,/matjari_family_pos,/matjari_family_pos_stock,/matjari_family_chat ;;
  *) echo "Usage: $0 [core|full]" >&2; exit 2 ;;
esac
ODOO_ROOT="$(cd "$ODOO_ROOT" && pwd)"
PHONE_ROOT="$(cd "$PHONE_ROOT" && pwd)"
test -f "$ODOO_ROOT/odoo-bin"
test -f "$PHONE_ROOT/matjari_phone_identity/__manifest__.py"
command -v createdb >/dev/null
"$PYTHON" -c 'import psycopg2'
# Never accept a pre-existing database name. createdb fails if already present.
DB="family_test_$(date -u +%Y%m%d_%H%M%S)_$("$PYTHON" -c 'import secrets; print(secrets.token_hex(4))')"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/family-test.XXXXXXXX")"
printf '[options]\nlist_db = False\n' > "$WORK/odoo.conf"
echo "Isolated database: $DB"
echo "Private logs/data: $WORK"
echo "Odoo checkout:"
git -C "$ODOO_ROOT" rev-parse HEAD || true
echo "Phone checkout:"
git -C "$PHONE_ROOT" rev-parse HEAD || true
createdb "$DB"
export PYTHONDONTWRITEBYTECODE=1
set +e
"$PYTHON" "$ODOO_ROOT/odoo-bin" -c "$WORK/odoo.conf" -d "$DB" \
  --addons-path="$ODOO_ROOT/odoo/addons,$ODOO_ROOT/addons,$PHONE_ROOT,$ROOT" \
  --data-dir="$WORK/data" --without-demo=all --no-http --workers=0 \
  --max-cron-threads=0 --test-enable --test-tags="$TAGS" \
  -i "$MODULES" --stop-after-init --logfile="$WORK/odoo.log"
RC=$?
set -e
echo "Odoo exit code: $RC; inspect $WORK/odoo.log"
if [[ "${FAMILY_TEST_DIAGNOSTICS:-0}" == 1 && -f "$WORK/odoo.log" ]]; then
  grep -E -A 25 " (ERROR|CRITICAL) |Traceback|failed, [0-9]+ error" "$WORK/odoo.log" | tail -n 400 || true
  tail -n 35 "$WORK/odoo.log"
fi
# Treat missing summary, no tests, or logged failures as a failed gate.
"$PYTHON" "$ROOT/checks/verify_odoo_log.py" "$WORK/odoo.log" "$RC"
if [[ "$PROFILE" == full ]]; then
  echo "Running two independent PostgreSQL transactions against the same cap"
  FAMILY_CONCURRENCY_TEST_DB="$DB" "$PYTHON" "$ODOO_ROOT/odoo-bin" shell \
    -c "$WORK/odoo.conf" -d "$DB" \
    --addons-path="$ODOO_ROOT/odoo/addons,$ODOO_ROOT/addons,$PHONE_ROOT,$ROOT" \
    --data-dir="$WORK/data" --no-http --workers=0 --max-cron-threads=0 \
    < "$ROOT/checks/test_concurrent_checkout.py" | tee "$WORK/concurrency.log"
  grep -Fxq "FAMILY_CONCURRENCY_ALL_PASSED" "$WORK/concurrency.log"
fi
echo "Test database retained for inspection: $DB"
