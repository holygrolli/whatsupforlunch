#!/usr/bin/env bash
set -Eeuo pipefail

PLAYWRIGHT_IMAGE="mcr.microsoft.com/playwright:v1.66.0-noble"
EXPECTED_PW_VERSION="1.66.0"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

docker run --rm --init --ipc=host \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -e npm_config_cache=/tmp/.npm \
  -v "${REPO_ROOT}:/work" \
  -w /work/site \
  "${PLAYWRIGHT_IMAGE}" \
  bash -euo pipefail -c '
    expected_version="$1"
    shift
    installed_version=""
    if [[ -f node_modules/@playwright/test/package.json ]]; then
      installed_version=$(node -p "require(\"./node_modules/@playwright/test/package.json\").version")
    fi
    if [[ "$installed_version" != "$expected_version" ]]; then
      npm ci
    fi
    npm run build:visual
    npx playwright test "$@"
  ' -- "${EXPECTED_PW_VERSION}" "$@"
