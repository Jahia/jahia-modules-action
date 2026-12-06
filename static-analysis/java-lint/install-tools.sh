#!/usr/bin/env bash
# Downloads the jars of tools.txt into <directory>/<classpath>/, and checks the SHA-256 of each one.
#
# Usage: install-tools.sh <directory>
# A jar already in the directory is downloaded again only when its SHA-256 differs.
set -euo pipefail

DIR="$1"
MANIFEST="$(dirname "${BASH_SOURCE[0]}")/tools.txt"

# The plain output of sha256sum is the same on GNU and macOS, so a developer can run the script locally.
sha256_of() { [ -f "$1" ] && sha256sum "$1" | cut -d' ' -f1; }

grep -v '^#' "$MANIFEST" | while read -r CLASSPATH SHA256 URL; do
  JAR="$DIR/$CLASSPATH/$(basename "$URL")"
  mkdir -p "$(dirname "$JAR")"
  if [ "$(sha256_of "$JAR")" != "$SHA256" ]; then
    # --retry alone fails on a reset connection or a cut transfer, so --retry-all-errors retries them too.
    # --max-time ends a stalled attempt, which curl then retries.
    curl -fsSL --retry 5 --retry-all-errors --max-time 60 -o "$JAR" "$URL"
    if [ "$(sha256_of "$JAR")" != "$SHA256" ]; then
      echo "::error::The SHA-256 of $URL is not the one of tools.txt"
      exit 1
    fi
  fi
done
