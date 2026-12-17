#!/usr/bin/env bash
# Phase prepare of the vibe harness, run in the cortex checkout: point Vibe at the skills of the
# harness. ../README.md states the contract.
set -eo pipefail

# Claude Code loads the .claude/skills/ of its working directory by itself. Vibe reads skills from
# the skill_paths of its config.toml and from no directory of the layout cortex carries, so without
# that key a session that starts in the checkout sees none of the harness.
SKILLS_DIR="$PWD/.claude/skills"
if [ ! -d "$SKILLS_DIR" ]; then
  echo "::error title=No cortex skills::$SKILLS_DIR is missing: this cortex_ref holds no .claude/skills, so Vibe would run with none of the harness"
  exit 1
fi
TEMPLATE="${VIBE_HOME_TEMPLATE:-}/config.toml"
if [ ! -f "$TEMPLATE" ]; then
  echo "::error::No VIBE_HOME template in the job environment — run the install phase of the vibe harness first"
  exit 1
fi
# The path lands inside a quoted TOML string.
case "$SKILLS_DIR" in
  *\"*|*\'*|*\\*)
    echo "::error::the cortex checkout path '$SKILLS_DIR' holds a quote or a backslash, which config.toml cannot hold"
    exit 1 ;;
esac
# An absolute path: smoke.sh runs a copy of the template from outside the checkout. A top-level key
# goes before the first table header of the file, so the line is put first, not last, and a key
# written twice makes the file unreadable, so the one an earlier run wrote is dropped.
{
  printf 'skill_paths = ["%s"]\n' "$SKILLS_DIR"
  grep -v '^skill_paths = ' "$TEMPLATE" || true
} > "$TEMPLATE.with-skills"
mv "$TEMPLATE.with-skills" "$TEMPLATE"
# The cortex tools the skills call launch through `mise exec`, and a skill that validates its
# output (jahia-ai-triage checks its decision JSON with jsonschema) imports a Python library of
# mise run libraries. A Vibe session in the checkout is a session of the harness like any other,
# so the prepare phase provisions them, the same way the claude-code one does.
if ! command -v mise >/dev/null; then
  echo "::group::Installing mise"
  curl -fsSL https://mise.run | MISE_INSTALL_PATH="$HOME/.local/bin/mise" sh
  echo "::endgroup::"
fi
mise --version
echo "::group::mise install — the programs mise.toml pins"
mise install
echo "::endgroup::"
# A fresh headless clone: trust its mise.toml, then install the tools' Python libraries.
mise trust
echo "::group::mise run libraries — the tools' Python libraries into the venv"
mise run libraries
echo "::endgroup::"
# The uv tools of cortex, such as gh-wrapper and cortex-sources, are console scripts of that venv.
mise exec -- python3 -c 'import os, sys; print(os.path.join(sys.prefix, "bin"))' >> "$GITHUB_PATH"

COUNT=$(find "$SKILLS_DIR" -mindepth 2 -maxdepth 2 -name SKILL.md | wc -l | tr -d ' ')
echo "Vibe loads the cortex skills from $SKILLS_DIR ($COUNT skills)"
