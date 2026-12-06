#!/usr/bin/env bash
# Tests check-added-libraries.sh and java-lint/lint-java.sh on pull requests built in a scratch repository.
#
# Usage: test-checks.sh
# java runs Java 21 or later. The script downloads the jars of java-lint/tools.txt.
set -euo pipefail

ACTION="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
REPO="$WORK/repo"
FAILURES=0

bash "$ACTION/java-lint/install-tools.sh" "$WORK/tools"

git init -q -b main "$REPO"
git -C "$REPO" config user.name test
git -C "$REPO" config user.email test@example.com

commit() {
  git -C "$REPO" add -A
  git -C "$REPO" commit -q -m "$1"
}

# expect <name> <expected exit code> <exit code> <output> <pattern that must appear>... -- <pattern that must not appear>...
expect() {
  local NAME="$1" EXPECTED="$2" ACTUAL="$3" OUTPUT="$4"
  shift 4
  local OK=true MUST=true
  [ "$ACTUAL" = "$EXPECTED" ] || OK=false
  for PATTERN in "$@"; do
    if [ "$PATTERN" = "--" ]; then MUST=false; continue; fi
    if grep -qF -- "$PATTERN" <<< "$OUTPUT"; then
      [ "$MUST" = true ] || OK=false
    else
      [ "$MUST" = false ] || OK=false
    fi
  done
  if [ "$OK" = true ]; then
    echo "PASS $NAME"
  else
    echo "FAIL $NAME: exit $ACTUAL, expected $EXPECTED"
    echo "$OUTPUT"
    FAILURES=$((FAILURES + 1))
  fi
}

# run <command>... sets STATUS and OUTPUT.
run() {
  STATUS=0
  OUTPUT="$("$@" 2>&1)" || STATUS=$?
}

# The base: a Java file that breaks every rule, which a pull request inherits and never fails on.
mkdir -p "$REPO/src/main/java/org/jahia/test" "$REPO/lib"
JAVA="$REPO/src/main/java/org/jahia/test/Legacy.java"
printf '%s\n' \
  'package org.jahia.test;' \
  '' \
  'import java.io.FileInputStream;' \
  '' \
  'public class Legacy {' \
  '    void legacy() throws Exception {' \
  '        java.io.FileInputStream in = new java.io.FileInputStream("a");' \
  '        in.read();' \
  '    }' \
  '}' > "$JAVA"
printf 'existing' > "$REPO/lib/existing.jar"
commit base
BASE="$(git -C "$REPO" rev-parse HEAD)"

# A pull request that adds one line for each rule. %b turns the "\\" of the escape into one backslash.
git -C "$REPO" checkout -q -b breaks-rules "$BASE"
printf '%b\n' \
  'class Added {' \
  '    String escaped = "caf\\u00e9";' \
  '    void leak() throws Exception {' \
  '        java.io.FileInputStream in = new java.io.FileInputStream("b");' \
  '        in.read();' \
  '    }' \
  '    void closeInFinally() throws Exception {' \
  '        FileInputStream in = new FileInputStream("c");' \
  '        try {' \
  '            in.read();' \
  '        } finally {' \
  '            in.close();' \
  '        }' \
  '    }' \
  '}' >> "$JAVA"
commit breaks-rules
run bash "$ACTION/java-lint/lint-java.sh" "$REPO" "$BASE" HEAD "$WORK/tools"
expect "lint-java fails on each rule of a line that the pull request adds" 1 "$STATUS" "$OUTPUT" \
  "line=12,title=AvoidEscapedUnicodeCharacters" "line=14,title=CloseResource" \
  "line=14,title=UnnecessaryFullyQualifiedName" "line=19,title=UseTryWithResources" \
  -- "line=7,"

# A pull request that adds a clean line to the file that breaks the rules.
git -C "$REPO" checkout -q -b clean-line "$BASE"
printf '%s\n' 'class Clean {' '    int answer() { return 42; }' '}' >> "$JAVA"
commit clean-line
run bash "$ACTION/java-lint/lint-java.sh" "$REPO" "$BASE" HEAD "$WORK/tools"
expect "lint-java passes on a clean line of a file that breaks the rules" 0 "$STATUS" "$OUTPUT" -- "::error"

# A pull request that changes no Java file.
git -C "$REPO" checkout -q -b no-java "$BASE"
printf 'changed' > "$REPO/lib/existing.jar"
printf 'readme' > "$REPO/README.md"
commit no-java
run bash "$ACTION/java-lint/lint-java.sh" "$REPO" "$BASE" HEAD "$WORK/tools"
expect "lint-java passes on a pull request that adds no Java line" 0 "$STATUS" "$OUTPUT" "adds no Java line"
run bash "$ACTION/check-added-libraries.sh" "$REPO" "$BASE" HEAD
expect "check-added-libraries passes on a changed JAR that the base holds" 0 "$STATUS" "$OUTPUT" -- "::error"

# A pull request that adds a JAR, a minified JavaScript file and a vendor/ folder.
git -C "$REPO" checkout -q -b adds-libraries "$BASE"
mkdir -p "$REPO/src/main/resources/javascript/vendor"
printf 'jar' > "$REPO/lib/added.jar"
printf 'min' > "$REPO/src/main/resources/javascript/app.min.js"
printf 'lib' > "$REPO/src/main/resources/javascript/vendor/lib.js"
commit adds-libraries
run bash "$ACTION/check-added-libraries.sh" "$REPO" "$BASE" HEAD
expect "check-added-libraries fails on each library that the pull request adds" 1 "$STATUS" "$OUTPUT" \
  "file=lib/added.jar," "file=src/main/resources/javascript/app.min.js," \
  "file=src/main/resources/javascript/vendor/lib.js," -- "file=lib/existing.jar,"

# A pull request that adds a JAR to each test folder: the end-to-end tests and the unit tests of two modules.
git -C "$REPO" checkout -q -b adds-test-fixtures "$BASE"
mkdir -p "$REPO/tests/cypress/fixtures" "$REPO/src/test/resources" "$REPO/sub-module/src/test/resources"
printf 'jar' > "$REPO/tests/cypress/fixtures/module.jar"
printf 'jar' > "$REPO/src/test/resources/fixture.jar"
printf 'jar' > "$REPO/sub-module/src/test/resources/fixture.jar"
commit adds-test-fixtures
run bash "$ACTION/check-added-libraries.sh" "$REPO" "$BASE" HEAD
expect "check-added-libraries passes on a JAR of a test folder" 0 "$STATUS" "$OUTPUT" -- "::error"
run bash "$ACTION/check-added-libraries.sh" "$REPO" "$BASE" HEAD ./e2e/
expect "check-added-libraries reads the folder of the end-to-end tests from its argument" 1 "$STATUS" "$OUTPUT" \
  "file=tests/cypress/fixtures/module.jar," -- "file=src/test/resources/fixture.jar,"

if [ "$FAILURES" -gt 0 ]; then
  echo "$FAILURES test(s) failed"
  exit 1
fi
echo "Every test passed"
