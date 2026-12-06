#!/usr/bin/env bash
# Lints the Java lines that a pull request adds, with PMD and Checkstyle, and fails on a violation.
#
# Usage: lint-java.sh <repository> <base-sha> <head-sha> <tools-directory>
# The repository holds the history of both commits, so the script can find their merge base.
# The tools directory is the one that install-tools.sh filled. java runs Java 21 or later.
set -euo pipefail

REPO="$1"
BASE_SHA="$2"
HEAD_SHA="$3"
TOOLS="$4"
RULES="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

git_diff() {
  # --no-prefix and --no-ext-diff keep the output the same whatever the configuration of git.
  git -C "$REPO" -c core.quotePath=false diff --no-color --no-ext-diff --no-prefix --find-renames \
    --diff-filter=AMR "$@" "$BASE_SHA...$HEAD_SHA" -- '*.java'
}

git_diff --name-only > "$WORK/files"
if [ ! -s "$WORK/files" ]; then
  echo "The pull request adds no Java line."
  exit 0
fi

# The files come from the head commit, so the line of a violation is the line of the diff.
mkdir "$WORK/src"
while IFS= read -r FILE; do
  mkdir -p "$WORK/src/$(dirname "$FILE")"
  git -C "$REPO" show "$HEAD_SHA:$FILE" > "$WORK/src/$FILE"
done < "$WORK/files"

# One "<path>:<line>" for each line that the pull request adds.
# A hunk of a zero-context diff names its added lines as "+<start>,<count>", and a missing count means 1.
git_diff --unified=0 | awk '
  /^\+\+\+ / { file = substr($0, 5); next }
  /^@@ / {
    split($3, range, ",")
    start = substr(range[1], 2)
    count = (2 in range) ? range[2] : 1
    for (i = 0; i < count; i++) print file ":" (start + i)
  }
' > "$WORK/added-lines"

# Each tool writes "<path>:<line>:<rule>:<message>" to the violations, with the path of the repository.
# A file that a tool cannot parse goes to the unread files as "<path>:<tool>", because no rule checked it.
: > "$WORK/unread"

# A PMD text line reads "<path>:<line>:\t<rule>:\t<message>", and its path is relative to the copy.
# PMD exits with 5 when it could not parse a file, and writes "<path>\t-\t<error>" for that file.
PMD_STATUS=0
java -cp "$TOOLS/pmd/*" net.sourceforge.pmd.cli.PmdCli check --no-progress --no-fail-on-violation \
  --dir "$WORK/src" --relativize-paths-with "$WORK/src" \
  --rulesets "$RULES/pmd-ruleset.xml" --format text --report-file "$WORK/pmd.txt" || PMD_STATUS=$?
if [ "$PMD_STATUS" -ne 0 ] && [ "$PMD_STATUS" -ne 5 ]; then
  echo "::error title=PMD::PMD stopped with the exit code $PMD_STATUS"
  exit 1
fi
sed -n 's|^\([^:]*\):\([0-9]*\):	\([A-Za-z]*\):	\(.*\)$|\1:\2:\3:\4|p' "$WORK/pmd.txt" > "$WORK/violations"
sed -n 's|^\([^	]*\)	-	.*$|\1:PMD|p' "$WORK/pmd.txt" >> "$WORK/unread"

# A Checkstyle plain line reads "[WARN] <path>:<line>:<column>: <message> [<rule>]", with the path it read.
# The configuration skips a file that Checkstyle cannot parse, and reports it as an error, which Checkstyle
# counts in its exit code. An audit with no "Audit done." line stopped before its end.
java -jar "$TOOLS"/checkstyle/checkstyle-*-all.jar -c "$RULES/checkstyle.xml" -f plain "$WORK/src" \
  > "$WORK/checkstyle.txt" 2>&1 || true
if ! grep -qx 'Audit done.' "$WORK/checkstyle.txt"; then
  echo "::error title=Checkstyle::Checkstyle stopped before the end of its audit:"
  cat "$WORK/checkstyle.txt"
  exit 1
fi
awk -v copy="$WORK/src/" '
  index($0, "[ERROR] " copy) == 1 {
    line = substr($0, length("[ERROR] " copy) + 1)
    print substr(line, 1, index(line, ":") - 1) ":Checkstyle"
  }
' "$WORK/checkstyle.txt" >> "$WORK/unread"
awk -v copy="$WORK/src/" '
  index($0, "[WARN] " copy) == 1 && match($0, /:[0-9]+(:[0-9]+)?: /) && match($0, / \[[A-Za-z]+\]$/) {
    line = substr($0, length("[WARN] " copy) + 1)
    path = substr(line, 1, index(line, ":") - 1)
    rest = substr(line, length(path) + 2)
    number = substr(rest, 1, index(rest, ":") - 1)
    rule = substr($0, RSTART + 2, RLENGTH - 3)
    message = rest
    sub(/^[0-9]+(:[0-9]+)?: /, "", message)
    sub(/ \[[A-Za-z]+\]$/, "", message)
    print path ":" number ":" rule ":" message
  }
' "$WORK/checkstyle.txt" >> "$WORK/violations"

# A violation on a line that the pull request kept from its base is not the pull request's.
# A workflow command escapes "%", and a property of it escapes "," and ":" too.
FAILED=false
if ! awk -F: '
  function escape(text) { gsub(/%/, "%25", text); return text }
  function property(text) { text = escape(text); gsub(/,/, "%2C", text); gsub(/:/, "%3A", text); return text }
  NR == FNR { added[$1 ":" $2] = 1; next }
  ($1 ":" $2) in added {
    message = substr($0, length($1 ":" $2 ":" $3 ":") + 1)
    printf "::error file=%s,line=%s,title=%s::%s\n", property($1), $2, property($3), escape(message)
    found = 1
  }
  END { exit found ? 1 : 0 }
' "$WORK/added-lines" "$WORK/violations"; then
  FAILED=true
fi

# A file that a tool cannot parse fails the step, because the rules of that tool did not check it.
while IFS=: read -r FILE TOOL; do
  echo "::error file=${FILE},title=${TOOL}::${TOOL} could not parse the file, so its rules did not check it."
  FAILED=true
done < "$WORK/unread"

if [ "$FAILED" = true ]; then
  exit 1
fi
echo "The Java lines that the pull request adds break none of the rules."
