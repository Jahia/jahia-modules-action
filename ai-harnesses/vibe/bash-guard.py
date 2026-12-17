"""The pre_tool hook of a Vibe run: the Bash rules of Claude Code, matched as Claude Code does.

Vibe matches a [tools.bash] allowlist or denylist entry as a command prefix, so tool-policy.sh
hands it the literal start of each allow rule, which can be wider than the rule. This hook
narrows it back: it reads the pre_tool event on stdin and refuses a shell call that a deny rule
matches, or that only a widened prefix lets through. Every other call goes on to Vibe's own
permission check. ../README.md states the contract.

Usage, from hooks.toml: python3 -I bash-guard.py <rules.json>
rules.json: {"allow": [<spec>], "deny": [<spec>], "prefixes": [<Vibe allowlist entry>]}, where a
spec is the text inside Bash(...).
"""

import json
import re
import sys
from pathlib import Path

# A command that runs another command: the deny rules judge the command it runs.
WRAPPERS = {"command", "env", "exec", "nice", "nohup", "stdbuf", "time", "timeout"}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=\S*")


def split_parts(command):
    """The simple commands of a shell line, split on its control operators outside quotes."""
    parts, current, quote, i = [], [], None, 0
    while i < len(command):
        char = command[i]
        if quote:
            current.append(char)
            if char == "\\" and quote == '"' and i + 1 < len(command):
                current.append(command[i + 1])
                i += 1
            elif char == quote:
                quote = None
        elif char == "\\" and i + 1 < len(command):
            current.extend(command[i : i + 2])
            i += 1
        elif char in "'\"":
            quote = char
            current.append(char)
        elif char in ";&|()\n":
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
        i += 1
    parts.append("".join(current))
    return [" ".join(part.split()) for part in parts if part.strip()]


def unwrapped(part):
    """The part without its leading variable assignments and wrapper commands."""
    words = part.split(" ")
    while words:
        if ASSIGNMENT.fullmatch(words[0]):
            words = words[1:]
        elif words[0] in WRAPPERS:
            words = words[1:]
            # The options and the duration of a wrapper, such as timeout -k 5 30.
            while words and (words[0].startswith("-") or words[0][:1].isdigit()):
                words = words[1:]
        else:
            break
    return " ".join(words)


def matches(spec, command, *, deny=False):
    """Whether a Claude Code rule specifier matches one simple command."""
    if spec in ("", "*"):
        return True
    if spec.endswith(":*") and "*" not in spec[:-2]:
        prefix = spec[:-2]
        if deny:
            return command.startswith(prefix)
        return command == prefix or command.startswith(prefix + " ")
    if "*" in spec:
        candidates = [spec, spec[:-2]] if spec.endswith(" *") else [spec]
        for candidate in candidates:
            pattern = ".*".join(re.escape(piece) for piece in candidate.split("*"))
            if re.fullmatch(pattern, command, re.DOTALL):
                return True
        return False
    return command == spec


def verdict(rules, command):
    """None to let the call through, else the reason of the refusal."""
    if any(token in command for token in ("$(", "`", "<(", ">(")):
        return (
            "a command substitution hides the command it runs from the tool rules of this run: "
            "run the inner command first, then pass its output literally"
        )
    allow, prefixes = rules.get("allow", []), rules.get("prefixes", [])
    # A deny rule written with an escaped backslash means one backslash.
    deny = [re.sub(r"\\+", lambda _: "\\", spec) for spec in rules.get("deny", [])]
    for part in split_parts(command):
        for candidate in {part, unwrapped(part)}:
            for spec in deny:
                if matches(spec, candidate, deny=True):
                    return f"'{part}' matches the deny rule Bash({spec}) of this run"
        widened = any(part == prefix or part.startswith(prefix + " ") for prefix in prefixes)
        if widened and not any(matches(spec, part) for spec in allow):
            return f"'{part}' matches no allow rule of this run"
    return None


def main():
    rules = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    event = json.load(sys.stdin)
    tool_input = event.get("tool_input") or {}
    command = tool_input.get("command")
    if isinstance(command, list):
        command = " ".join(str(word) for word in command)
    if not isinstance(command, str):
        reason = f"the call of {event.get('tool_name', 'a shell tool')} names no command the tool rules can judge"
    else:
        reason = verdict(rules, command)
    if reason:
        print(json.dumps({"decision": "deny", "reason": reason}))


if __name__ == "__main__":
    main()
