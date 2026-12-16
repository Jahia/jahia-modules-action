#!/usr/bin/env bash
# The tool policy of one Vibe run as a TOML fragment on stdout, translated from the tool rules of
# Claude Code that a caller passes as INPUT_CLAUDE_CODE_ALLOWED_TOOLS and
# INPUT_CLAUDE_CODE_DISALLOWED_TOOLS. ../README.md
# states the contract and the table of the translation. A rule with no Vibe counterpart prints its
# reason on stderr and exits 1: a failed step beats a policy weaker than the one asked for.
set -eo pipefail

ALLOWED="${INPUT_CLAUDE_CODE_ALLOWED_TOOLS:-}"
DISALLOWED="${INPUT_CLAUDE_CODE_DISALLOWED_TOOLS:-}"

# Tools Claude Code never asks about. Vibe runs them without asking too, so an allow rule on one
# needs no counterpart. Read is not here: its path rules take the path branch below.
FREE="Glob Grep Skill WebSearch TodoWrite AskUserQuestion"
# The Vibe name of a Claude Code tool, the snake case of its class, for disabled_tools.
vibe_name() {
  case "$1" in
    Read) echo read_file ;; Write) echo write_file ;; Edit) echo edit ;; Bash) echo bash ;;
    WebFetch) echo web_fetch ;; WebSearch) echo web_search ;; Task|Agent) echo task ;;
    Skill) echo skill ;; TodoWrite) echo todo ;; AskUserQuestion) echo ask_user_question ;;
    *) echo "" ;;
  esac
}
is_free() { case " $FREE " in *" $1 "*) return 0 ;; esac; return 1; }

toml_str() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; printf '"%s"' "$s"; }
trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; printf '%s' "${s%"${s##*[![:space:]]}"}"; }
refuse() { echo "$1" >&2; exit 1; }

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
      # Vibe lists command prefixes: a '*' anywhere but at the end of the specifier is no prefix.
      case "$spec" in
        *\**) [ "${spec##*:}" = "*" ] || refuse "'$rule': Vibe takes command prefixes only, as Bash(git status:*); a rule it cannot hold goes in vibe_tool_permissions, which then is the whole policy of the run" ;;
      esac
      spec="${spec%:*}"
      # Bare Bash hands over the whole tool.
      if [ -z "$spec" ] || [ "$spec" = "*" ]; then
        if [ "$mode" = allowed ]; then B_MODE=always; else DISABLED+=(bash); fi
      elif [ "$mode" = allowed ]; then B_ALLOW+=("$spec"); else B_DENY+=("$spec"); fi ;;
    Write|Edit|Read)
      # A path rule: // marks a path absolute from the root, / one relative to the project.
      spec="${spec#/}"
      if [ "$mode" = disallowed ]; then
        [ -n "$spec" ] || { DISABLED+=("$(vibe_name "$name")"); return 0; }
        case "$name" in Write) W_DENY+=("$spec") ;; Edit) E_DENY+=("$spec") ;; Read) R_DENY+=("$spec") ;; esac
      else
        # A path rule on Read allows nothing Vibe would ask about.
        case "$name" in
          Write) if [ -n "$spec" ]; then W_ALLOW+=("$spec"); else W_MODE=always; fi ;;
          Edit) if [ -n "$spec" ]; then E_ALLOW+=("$spec"); else E_MODE=always; fi ;;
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
    Task|Agent)
      [ -z "$spec" ] || refuse "'$rule': Vibe takes no rule on $name beyond the tool itself"
      if [ "$mode" = allowed ]; then T_MODE=always; else DISABLED+=(task); fi ;;
    *)
      local v; v=$(vibe_name "$name")
      [ -n "$v" ] || refuse "'$rule': no Vibe tool answers to $name"
      [ -z "$spec" ] || refuse "'$rule': Vibe takes no rule on $name beyond the tool itself"
      if [ "$mode" = disallowed ]; then DISABLED+=("$v"); fi ;;
  esac
}

B_ALLOW=() B_DENY=() W_ALLOW=() W_DENY=() E_ALLOW=() E_DENY=() R_DENY=() F_DOMAINS=() F_DENY=() DISABLED=()
B_MODE=ask W_MODE=ask E_MODE=ask F_MODE=ask T_MODE=ask
if [ -n "$ALLOWED" ]; then IFS=',' read -r -a RULES <<< "$ALLOWED"; for r in "${RULES[@]}"; do handle allowed "$r"; done; fi
if [ -n "$DISALLOWED" ]; then IFS=',' read -r -a RULES <<< "$DISALLOWED"; for r in "${RULES[@]}"; do handle disallowed "$r"; done; fi

list() { # list <items...> prints the items as a TOML array on one line
  local out="" i
  for ((i=1; i<=$#; i++)); do out+="${out:+, }$(toml_str "${!i}")"; done
  printf '[%s]' "$out"
}

# A top-level key goes before every table.
[ ${#DISABLED[@]} -gt 0 ] && printf 'disabled_tools = %s\n' "$(list "${DISABLED[@]}")"
if [ ${#B_ALLOW[@]} -gt 0 ] || [ ${#B_DENY[@]} -gt 0 ] || [ "$B_MODE" = always ]; then
  echo '[tools.bash]'
  [ "$B_MODE" = always ] && echo 'permission = "always"'
  # allowlist_extra keeps Vibe's read-only defaults; a headless ask policy refuses the rest.
  [ ${#B_ALLOW[@]} -gt 0 ] && printf 'allowlist_extra = %s\n' "$(list "${B_ALLOW[@]}")"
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
[ "$T_MODE" = always ] && { echo '[tools.task]'; echo 'permission = "always"'; }
exit 0
