#!/usr/bin/env bash
# Runs audit-ci on one package, with the options that the installed major version of audit-ci accepts.
#
# Usage: audit-ci.sh <package-path> <level> <skip-dev>
# The level is low, moderate, high or critical. The skip-dev argument is true or false.
# audit-ci 8 reads its options from a config file only, so the script writes one. audit-ci 7 takes
# them as flags. The step "Install audit-ci" of action.yml sets AUDIT_CI_MAJOR to the installed major.
set -euo pipefail

PACKAGE_PATH="$1"
LEVEL="$2"
SKIP_DEV="$3"

cd "${PACKAGE_PATH}"

if [[ "${AUDIT_CI_MAJOR:-8}" == "7" ]]; then
  FLAGS=("--${LEVEL}")
  if [[ "${SKIP_DEV}" == "true" ]]; then
    FLAGS+=("--skip-dev")
  fi
  audit-ci "${FLAGS[@]}"
else
  CONFIG="$(mktemp -d)/audit-ci.json"
  printf '{ "%s": true, "skip-dev": %s }\n' "${LEVEL}" "${SKIP_DEV}" > "${CONFIG}"
  audit-ci --config "${CONFIG}"
fi
