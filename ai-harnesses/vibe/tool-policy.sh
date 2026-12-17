#!/usr/bin/env bash
# The tool policy of one Vibe run as a TOML fragment on stdout, translated from the tool rules of
# Claude Code that a caller passes as INPUT_CLAUDE_CODE_ALLOWED_TOOLS and
# INPUT_CLAUDE_CODE_DISALLOWED_TOOLS. ../README.md and the README of ai-agent-run state the
# contract and the table of the translation. The Bash rules also go, as JSON, to the file that
# VIBE_BASH_RULES_FILE names, for the pre_tool hook bash-guard.py, which matches them as Claude
# Code does. A rule that Vibe would hold weaker than asked prints its reason on stderr and exits
# 1: a failed step beats a weaker policy. An allow rule on a tool Vibe lacks grants nothing, and
# a deny rule on one denies nothing that exists, so both are skipped.
set -eo pipefail

ALLOWED="${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}"
DISALLOWED="${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}"

# Tools Claude Code never asks about. Vibe runs them without asking too, so an allow rule on one
# needs no counterpart. Read is not here: its path rules take the path branch below. Vibe starts
# a subagent (agents.spawn) without asking, so Task and Agent are here too.
FREE="Glob Grep Skill WebSearch TodoWrite AskUserQuestion Task Agent"
# The Vibe name of a Claude Code tool, for disabled_tools; empty when Vibe has no such tool.
vibe_name() {
  case "$1" in
    Read) echo read_file ;; Write) echo write_file ;; Edit) echo edit ;; Bash) echo bash ;;
    WebFetch) echo web_fetch ;; WebSearch) echo web_search ;; Task|Agent) echo agents_spawn ;;
    Skill) echo skill ;; TodoWrite) echo todo ;; AskUserQuestion) echo ask_user_question ;;
    EnterWorktree) echo enter_worktree ;; Glob|Grep) echo grep ;;
    *) echo "" ;;
  esac
}
is_free() { case " $FREE " in *" $1 "*) return 0 ;; esac; return 1; }

# A TOML basic string and a JSON string escape the same two characters.
toml_str() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; printf '"%s"' "$s"; }
trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; printf '%s' "${s%"${s##*[![:space:]]}"}"; }
refuse() { echo "$1" >&2; exit 1; }

# The Vibe allowlist entry of a Bash allow rule: Vibe matches an entry as the start of a command
# up to a word, so it is the text before the first '*', cut back to a whole word. It is exact for
# Bash(git status:*) and wider for Bash(git -C sources/*@* diff); the hook narrows it back.
bash_prefix() {
  local spec="$1" head
  case "$spec" in *:\*) [[ "${spec%:\*}" == *\** ]] || { printf '%s' "${spec%:\*}"; return; } ;; esac
  head="${spec%%\**}"
  if [ "$head" != "$spec" ]; then
    case "$head" in
      *' ') ;;
      *' '*) head="${head% *}" ;;
      *) head="" ;;
    esac
  fi
  trim "$head"
}

# A rule is a tool name, or a name with a specifier in parentheses: Bash(git status:*),
# Write(/out/**), WebFetch(domain:example.com). A list is comma-separated; a specifier may hold
# spaces. handle <allowed|disallowed> <rule>
handle() {
  local mode="$1" rule="$2" name spec
  rule=$(trim "$rule")
  [ -n "$rule" ] || return 0
  case "$rule" in
    *\(*) name="${rule%%(*}"; spec="${rule#*(}"; spec="${spec%)}"
      case "$rule" in *')') ;; *) refuse "'$rule' has no closing parenthesis" ;; esac ;;
    *) name="$rule"; spec="" ;;
  esac
  if [ "$mode" = allowed ] && is_free "$name"; then
    [ -z "$spec" ] || refuse "'$rule': Vibe takes no rule on $name beyond the tool itself"
    return 0
  fi
  case "$name" in
    Bash)
      case "$spec" in *[[:cntrl:]]*) refuse "'$rule' holds a control character" ;; esac
      if [ -z "$spec" ] || [ "$spec" = "*" ]; then
        # Bare Bash hands over the whole tool, still under the deny rules.
        if [ "$mode" = allowed ]; then B_MODE=always; G_ALLOW+=("*"); else DISABLED+=(bash); fi
      elif [ "$mode" = allowed ]; then
        local prefix; prefix=$(bash_prefix "$spec")
        [ -n "$prefix" ] || refuse "'$rule': its text before the first '*' holds no whole word, so Vibe has no command prefix to start from"
        B_ALLOW+=("$prefix"); G_ALLOW+=("$spec")
      else
        G_DENY+=("$spec")
        # Vibe's denylist also holds a rule with no '*' but a final ':*', as a second line.
        case "${spec%:\*}" in *\**) ;; *) B_DENY+=("${spec%:\*}") ;; esac
      fi ;;
    Write|Edit|Read)
      # A path rule: // marks a path absolute from the root, / one relative to the project.
      # A path rule of Edit applies to Write too in Claude Code, so it also gives the write_file rule.
      spec="${spec#/}"
      if [ "$mode" = disallowed ]; then
        [ -n "$spec" ] || { DISABLED+=("$(vibe_name "$name")"); return 0; }
        case "$name" in Write) W_DENY+=("$spec") ;; Edit) E_DENY+=("$spec"); W_DENY+=("$spec") ;; Read) R_DENY+=("$spec") ;; esac
      else
        # A path rule on Read allows nothing Vibe would ask about.
        case "$name" in
          Write) if [ -n "$spec" ]; then W_ALLOW+=("$spec"); else W_MODE=always; fi ;;
          Edit) if [ -n "$spec" ]; then E_ALLOW+=("$spec"); W_ALLOW+=("$spec"); else E_MODE=always; fi ;;
        esac
      fi ;;
    WebFetch)
      # Vibe pre-approves an origin of allowed_domains and refuses the others; bare, the whole tool.
      spec="${spec#domain:}"
      if [ "$mode" = allowed ]; then
        if [ -n "$spec" ]; then F_DOMAINS+=("$spec"); else F_MODE=always; fi
      else
        if [ -n "$spec" ]; then F_DENY+=("$spec"); else DISABLED+=(web_fetch); fi
      fi ;;
    *)
      local v; v=$(vibe_name "$name")
      if [ -z "$v" ]; then
        echo "'$rule': Vibe has no $name tool, so the rule is left out" >&2
        return 0
      fi
      [ -z "$spec" ] || refuse "'$rule': Vibe takes no rule on $name beyond the tool itself"
      if [ "$mode" = disallowed ]; then DISABLED+=("$v"); fi ;;
  esac
}

B_ALLOW=() B_DENY=() G_ALLOW=() G_DENY=() W_ALLOW=() W_DENY=() E_ALLOW=() E_DENY=() R_DENY=() F_DOMAINS=() F_DENY=() DISABLED=()
B_MODE=ask W_MODE=ask E_MODE=ask F_MODE=ask
if [ -n "$ALLOWED" ]; then IFS=',' read -r -a RULES <<< "$ALLOWED"; for r in "${RULES[@]}"; do handle allowed "$r"; done; fi
if [ -n "$DISALLOWED" ]; then IFS=',' read -r -a RULES <<< "$DISALLOWED"; for r in "${RULES[@]}"; do handle disallowed "$r"; done; fi

list() { # list <items...> prints the items as a TOML (and JSON) array on one line
  local out="" i
  for ((i=1; i<=$#; i++)); do out+="${out:+, }$(toml_str "${!i}")"; done
  printf '[%s]' "$out"
}

# The hook enforces the Bash rules whenever there is one; Vibe alone would hold them as prefixes.
if [ ${#G_ALLOW[@]} -gt 0 ] || [ ${#G_DENY[@]} -gt 0 ]; then
  [ -n "${VIBE_BASH_RULES_FILE:-}" ] || refuse "the Bash rules need the pre_tool hook of the harness: set VIBE_BASH_RULES_FILE to the file of its rules"
  printf '{"allow": %s, "deny": %s, "prefixes": %s}\n' \
    "$(list ${G_ALLOW[@]+"${G_ALLOW[@]}"})" "$(list ${G_DENY[@]+"${G_DENY[@]}"})" \
    "$(list ${B_ALLOW[@]+"${B_ALLOW[@]}"})" > "$VIBE_BASH_RULES_FILE"
fi

# A top-level key goes before every table.
[ ${#DISABLED[@]} -gt 0 ] && printf 'disabled_tools = %s\n' "$(list "${DISABLED[@]}")"
if [ ${#B_ALLOW[@]} -gt 0 ] || [ ${#B_DENY[@]} -gt 0 ] || [ "$B_MODE" = always ]; then
  echo '[tools.bash]'
  [ "$B_MODE" = always ] && echo 'permission = "always"'
  # Claude Code has no guard on .env reads. Vibe's makes every recursive grep, and its Grep
  # tool, approvable only as the exact command, which a headless run refuses.
  echo 'sensitive_file_patterns = []'
  # allowlist_extra keeps Vibe's read-only defaults; a headless ask policy refuses the rest.
  [ ${#B_ALLOW[@]} -gt 0 ] && printf 'allowlist_extra = %s\n' "$(list "${B_ALLOW[@]}")"
  # denylist replaces Vibe's defaults (vim, tmux, ...), which a headless run cannot use anyway.
  [ ${#B_DENY[@]} -gt 0 ] && printf 'denylist = %s\n' "$(list "${B_DENY[@]}")"
fi
if [ ${#W_ALLOW[@]} -gt 0 ] || [ ${#W_DENY[@]} -gt 0 ] || [ "$W_MODE" = always ]; then
  echo '[tools.write_file]'; echo "permission = \"$W_MODE\""
  [ ${#W_ALLOW[@]} -gt 0 ] && printf 'allowlist = %s\n' "$(list "${W_ALLOW[@]}")"
  [ ${#W_DENY[@]} -gt 0 ] && printf 'denylist = %s\n' "$(list "${W_DENY[@]}")"
fi
if [ ${#E_ALLOW[@]} -gt 0 ] || [ ${#E_DENY[@]} -gt 0 ] || [ "$E_MODE" = always ]; then
  echo '[tools.edit]'; echo "permission = \"$E_MODE\""
  [ ${#E_ALLOW[@]} -gt 0 ] && printf 'allowlist = %s\n' "$(list "${E_ALLOW[@]}")"
  [ ${#E_DENY[@]} -gt 0 ] && printf 'denylist = %s\n' "$(list "${E_DENY[@]}")"
fi
[ ${#R_DENY[@]} -gt 0 ] && { echo '[tools.read_file]'; printf 'denylist = %s\n' "$(list "${R_DENY[@]}")"; }
if [ ${#F_DOMAINS[@]} -gt 0 ] || [ ${#F_DENY[@]} -gt 0 ] || [ "$F_MODE" = always ]; then
  echo '[tools.web_fetch]'; echo "permission = \"$F_MODE\""
  [ ${#F_DOMAINS[@]} -gt 0 ] && printf 'allowed_domains = %s\n' "$(list "${F_DOMAINS[@]}")"
  [ ${#F_DENY[@]} -gt 0 ] && printf 'denied_domains = %s\n' "$(list "${F_DENY[@]}")"
fi
exit 0
