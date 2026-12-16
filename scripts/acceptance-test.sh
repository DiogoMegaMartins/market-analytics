#!/usr/bin/env bash
set -Eeuo pipefail

API_BASE_URL="${API_BASE_URL:-http://127.0.0.1:8000/api/v1}"
FRONTEND_BASE_URL="${FRONTEND_BASE_URL:-http://127.0.0.1:3000}"
API_ROOT="${API_BASE_URL%/api/v1}"
CORS_TEST_ORIGIN="${CORS_TEST_ORIGIN:-http://localhost:3000}"
REQUIRE_AUTH_ACCEPTANCE="${REQUIRE_AUTH_ACCEPTANCE:-false}"
TMP_DIR="$(mktemp -d)"
COOKIE_JAR="$TMP_DIR/cookies.txt"
trap 'rm -rf "$TMP_DIR"' EXIT

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
pass() { printf 'PASS: %s\n' "$1"; }

status_code() {
  curl --silent --show-error --output "$TMP_DIR/body" --dump-header "$TMP_DIR/headers" \
    --write-out '%{http_code}' "$@"
}

code="$(status_code "$API_ROOT/health/live")"
[[ "$code" == "200" ]] || fail "API liveness returned HTTP $code"
grep -qi '^x-request-id: .\+' "$TMP_DIR/headers" || fail "API response did not include X-Request-ID"
grep -q '"status":"alive"' "$TMP_DIR/body" || fail "Unexpected liveness response"
pass "API liveness and request ID"

code="$(status_code "$API_ROOT/health/ready")"
[[ "$code" == "200" ]] || fail "API readiness returned HTTP $code (database/migrations may be unavailable)"
grep -q '"database":"connected"' "$TMP_DIR/body" || fail "Readiness did not confirm database connectivity"
pass "API readiness and database connectivity"

code="$(status_code "$API_BASE_URL/auth/me")"
[[ "$code" == "401" ]] || fail "Unauthenticated /auth/me should return 401, got HTTP $code"
pass "Unauthenticated API access is rejected"

code="$(status_code -X OPTIONS "$API_BASE_URL/auth/me" \
  -H "Origin: $CORS_TEST_ORIGIN" \
  -H 'Access-Control-Request-Method: GET' \
  -H 'Access-Control-Request-Headers: authorization,content-type')"
[[ "$code" == "200" ]] || fail "CORS preflight returned HTTP $code"
grep -Fqi "access-control-allow-origin: $CORS_TEST_ORIGIN" "$TMP_DIR/headers" \
  || fail "CORS did not allow the configured local frontend origin"
pass "CORS preflight for local frontend"

code="$(status_code "$FRONTEND_BASE_URL/")"
[[ "$code" == "200" ]] || fail "Frontend returned HTTP $code"
pass "Frontend HTTP response"

if [[ "$REQUIRE_AUTH_ACCEPTANCE" == "true" ]]; then
  [[ -n "${MA_ACCEPTANCE_EMAIL:-}" && -n "${MA_ACCEPTANCE_PASSWORD:-}" \
    && -n "${MA_ACCEPTANCE_FOREIGN_COMPANY_ID:-}" && -n "${MA_ACCEPTANCE_COMPANY_ID:-}" ]] \
    || fail "Required authenticated acceptance credentials/company identifiers are missing"
fi

if [[ -n "${MA_ACCEPTANCE_EMAIL:-}" || -n "${MA_ACCEPTANCE_PASSWORD:-}" ]]; then
  [[ -n "${MA_ACCEPTANCE_EMAIL:-}" && -n "${MA_ACCEPTANCE_PASSWORD:-}" ]] \
    || fail "Set both MA_ACCEPTANCE_EMAIL and MA_ACCEPTANCE_PASSWORD"
  code="$(status_code -X POST "$API_BASE_URL/auth/token" \
    -H 'Content-Type: application/json' \
    -c "$COOKIE_JAR" \
    --data "$(python -c 'import json,os; print(json.dumps({"email":os.environ["MA_ACCEPTANCE_EMAIL"],"password":os.environ["MA_ACCEPTANCE_PASSWORD"]}))')")"
  [[ "$code" == "200" ]] || fail "Configured acceptance user could not log in (HTTP $code)"
  grep -q 'ma_access' "$COOKIE_JAR" || fail "Login did not issue the access cookie"
  csrf_token="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["csrf_token"])' "$TMP_DIR/body")"
  [[ -n "$csrf_token" ]] || fail "Login did not return a CSRF token"
  pass "Configured test account can authenticate"

  code="$(status_code "$API_BASE_URL/auth/me" -b "$COOKIE_JAR")"
  [[ "$code" == "200" ]] || fail "Authenticated /auth/me returned HTTP $code"
  pass "Authenticated profile endpoint"

  if [[ -n "${MA_ACCEPTANCE_FOREIGN_COMPANY_ID:-}" ]]; then
    code="$(status_code "$API_BASE_URL/financial-data/companies/${MA_ACCEPTANCE_FOREIGN_COMPANY_ID}/facts" -b "$COOKIE_JAR")"
    [[ "$code" == "404" ]] || fail "Cross-tenant company access should return 404, got HTTP $code"
    pass "Cross-tenant company access is hidden (404)"
  else
    printf 'SKIP: cross-tenant HTTP test (MA_ACCEPTANCE_FOREIGN_COMPANY_ID not set)\n'
  fi

  if [[ -n "${MA_ACCEPTANCE_COMPANY_ID:-}" ]]; then
    portfolio_url="$API_BASE_URL/portfolio/companies/${MA_ACCEPTANCE_COMPANY_ID}/portfolios"
    code="$(status_code -X POST "$portfolio_url" \
      -H 'Content-Type: application/json' -H "x-csrf-token: $csrf_token" \
      -b "$COOKIE_JAR" \
      --data '{"name":"CI Acceptance Portfolio","base_currency":"USD"}')"
    [[ "$code" == "201" ]] || fail "Portfolio creation returned HTTP $code"
    portfolio_id="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["id"])' "$TMP_DIR/body")"
    [[ -n "$portfolio_id" ]] || fail "Portfolio creation did not return an ID"
    pass "Authenticated user can create a company-scoped portfolio"

    code="$(status_code "$portfolio_url" -b "$COOKIE_JAR")"
    [[ "$code" == "200" ]] || fail "Portfolio list returned HTTP $code"
    python - "$TMP_DIR/body" "$portfolio_id" <<'PY'
import json
import sys
payload = json.load(open(sys.argv[1], encoding="utf-8"))
assert any(item["id"] == sys.argv[2] for item in payload["portfolios"])
PY
    pass "Created portfolio is visible in the authorized company"

    transactions_url="$portfolio_url/$portfolio_id/transactions"
    today="$(date -u +%F)"
    transaction_payload="{\"transaction_type\":\"DEPOSIT\",\"trade_date\":\"$today\",\"gross_amount\":\"1250.00\",\"idempotency_key\":\"ci-acceptance-deposit-v1\"}"
    code="$(status_code -X POST "$transactions_url" \
      -H 'Content-Type: application/json' -H "x-csrf-token: $csrf_token" \
      -b "$COOKIE_JAR" --data "$transaction_payload")"
    [[ "$code" == "201" ]] || fail "Portfolio deposit returned HTTP $code"
    transaction_id="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["id"])' "$TMP_DIR/body")"
    pass "Portfolio ledger accepts a valid cash deposit"

    code="$(status_code -X POST "$transactions_url" \
      -H 'Content-Type: application/json' -H "x-csrf-token: $csrf_token" \
      -b "$COOKIE_JAR" --data "$transaction_payload")"
    [[ "$code" == "201" ]] || fail "Idempotent portfolio transaction replay returned HTTP $code"
    python - "$TMP_DIR/body" "$transaction_id" <<'PY'
import json
import sys
payload = json.load(open(sys.argv[1], encoding="utf-8"))
assert payload["id"] == sys.argv[2]
assert payload["idempotent_replay"] is True
PY
    pass "Portfolio transaction replay is idempotent"

    conflicting_payload="{\"transaction_type\":\"DEPOSIT\",\"trade_date\":\"$today\",\"gross_amount\":\"1300.00\",\"idempotency_key\":\"ci-acceptance-deposit-v1\"}"
    code="$(status_code -X POST "$transactions_url" \
      -H 'Content-Type: application/json' -H "x-csrf-token: $csrf_token" \
      -b "$COOKIE_JAR" --data "$conflicting_payload")"
    [[ "$code" == "409" ]] || fail "Conflicting idempotency-key reuse should return 409, got HTTP $code"
    pass "Conflicting idempotency-key reuse is rejected"

    code="$(status_code "$transactions_url" -b "$COOKIE_JAR")"
    [[ "$code" == "200" ]] || fail "Portfolio transaction list returned HTTP $code"
    python - "$TMP_DIR/body" "$transaction_id" <<'PY'
import json
import sys
payload = json.load(open(sys.argv[1], encoding="utf-8"))
assert len(payload["transactions"]) == 1
assert payload["transactions"][0]["id"] == sys.argv[2]
PY
    pass "Portfolio ledger contains exactly one persisted deposit"

    code="$(status_code "$portfolio_url/$portfolio_id/positions?as_of=$today" -b "$COOKIE_JAR")"
    [[ "$code" == "200" ]] || fail "Portfolio positions returned HTTP $code"
    python - "$TMP_DIR/body" <<'PY'
import json
import sys
from decimal import Decimal
payload = json.load(open(sys.argv[1], encoding="utf-8"))
assert payload["transaction_count"] == 1
assert Decimal(payload["cash_reconciliation"]["trade_date_balance"]) == Decimal("1250.00")
assert Decimal(payload["cash_reconciliation"]["settled_balance"]) == Decimal("1250.00")
assert payload["reconciliation"]["status"] == "BALANCED"
PY
    pass "Portfolio cash snapshot reconciles the ledger deterministically"
  else
    printf 'SKIP: portfolio API acceptance (MA_ACCEPTANCE_COMPANY_ID not set)\n'
  fi
else
  printf 'SKIP: authenticated acceptance tests (MA_ACCEPTANCE_EMAIL/PASSWORD not set)\n'
fi

printf '\nAcceptance checks completed.\n'
