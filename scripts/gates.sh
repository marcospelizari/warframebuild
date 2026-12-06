#!/usr/bin/env bash
# The gates CI no longer runs on merge requests (CI keeps only gitleaks, to save compute
# minutes): run before every push. Stops at the first failure.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== python"
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q -n 6 --dist worksteal -m "not timing"  # 6 workers at most
uv run pytest -q -m timing  # wall-clock limits: on an idle machine
req=$(mktemp)
trap 'rm -f "$req" "$req.ts"' EXIT
uv export --frozen --no-dev --no-emit-project -o "$req" >/dev/null
uv run pip-audit --strict --require-hashes --disable-pip -r "$req"
uv run wfb openapi > web/openapi.json

echo "== web"
cd web
npm ci --no-audit --no-fund
npm run lint
npm run typecheck
npm test
npm audit --omit=dev
cp src/api/types.ts "$req.ts"  # src/api/types.ts must match the API it is generated from
npm run gen:types
diff -u "$req.ts" src/api/types.ts
npm run build

echo "all gates passed"
