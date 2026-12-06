#!/usr/bin/env bash
# Fails when a pull request adds a JAR, a minified JavaScript file or a file under a vendor/ folder.
# The test folders are out of scope: a JAR there is a fixture, such as a module that a test deploys.
#
# Usage: check-added-libraries.sh <repository> <base-sha> <head-sha> [<tests-path>]
# The repository holds the history of both commits, so the script can find their merge base.
# The tests path is the folder of the end-to-end tests, relative to the repository, "tests/" by default.
set -euo pipefail

REPO="$1"
BASE_SHA="$2"
HEAD_SHA="$3"
TESTS_PATH="${4:-tests/}"
TESTS_PATH="${TESTS_PATH#./}"

# A copy or a rename adds the file at its new path, so it counts as an addition.
# The diff is an assignment of its own, so that a failed git diff fails the script, and grep alone may find nothing.
ADDED="$(git -C "$REPO" -c core.quotePath=false diff --name-only --no-ext-diff --find-renames --find-copies \
  --diff-filter=ACR "$BASE_SHA...$HEAD_SHA" -- . ":(exclude,glob)**/src/test/**" \
  ${TESTS_PATH:+":(exclude)$TESTS_PATH"})"
FOUND="$(grep -E '\.jar$|\.min\.js$|(^|/)vendor/' <<< "$ADDED" || true)"

if [ -z "$FOUND" ]; then
  echo "The pull request adds no JAR, no minified JavaScript file and no vendor/ folder."
  exit 0
fi

while IFS= read -r FILE; do
  echo "::error file=${FILE},title=Committed library::A module declares a library as a dependency of its build, and never commits it."
done <<< "$FOUND"
exit 1
