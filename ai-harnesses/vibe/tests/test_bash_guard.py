"""Tests of bash-guard.py against the default tool rules of ai-issue-agent/run.

Run: python3 -m unittest discover -s ai-harnesses/vibe/tests
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
GUARD = HERE.parent / "bash-guard.py"
POLICY = HERE.parent / "tool-policy.sh"

spec = importlib.util.spec_from_file_location("bash_guard", GUARD)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def action_default(name):
    """The default of an input of ai-issue-agent/run, read without a YAML library."""
    current = None
    for line in (ROOT / "ai-issue-agent" / "run" / "action.yml").read_text().splitlines():
        if line.startswith("    default: '") and current == name:
            return line[len("    default: '") : -1].replace("''", "'")
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            current = line.strip()[:-1]
    raise KeyError(name)


class IssueAgentDefaults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rules_file = Path(tempfile.mkdtemp()) / "rules.json"
        env = dict(
            os.environ,
            INPUT_CLAUDE_CODE_ALLOWED_TOOLS=action_default("claude_code_allowed_tools"),
            INPUT_CLAUDE_CODE_DISALLOWED_TOOLS=action_default("claude_code_disallowed_tools"),
            VIBE_BASH_RULES_FILE=str(rules_file),
        )
        cls.policy = subprocess.run(
            ["bash", str(POLICY)], env=env, capture_output=True, text=True, check=True
        ).stdout
        cls.rules = json.loads(rules_file.read_text(encoding="utf-8"))

    def refused(self, command):
        return guard.verdict(self.rules, command)

    def test_translation_holds_every_default_rule(self):
        self.assertIn("[tools.bash]", self.policy)
        self.assertIn('disabled_tools = ["enter_worktree"]', self.policy)
        self.assertIn('[tools.write_file]\npermission = "always"', self.policy)

    def test_the_session_reads_and_posts(self):
        for command in (
            "ls",
            "git log --oneline -5 && git status",
            "tools/jahia-issue-agent/bin/jahia-issue-agent open --repo Jahia/sandbox --issue 756 --body-file scratchpad/a.md",
            "gh-wrapper issue comment 756 --repo Jahia/sandbox --body-file scratchpad/a.md",
            "gh-wrapper api --silent -X PATCH repos/Jahia/sandbox/issues/comments/12 -F body=@scratchpad/a.md",
            "git -C sources/foo@bar push -u origin feat/x",
            "git -C sources/foo@bar add ai-checks/vibe.md",
            "git -C sources/foo@bar diff",
            "git branch --show-current",
            "cortex-sources acquire sandbox docs/x --issue Jahia/sandbox#758",
        ):
            self.assertIsNone(self.refused(command), command)

    def test_the_deny_rules_hold(self):
        for command in (
            "git push --force origin main",
            "git push origin +main",
            "git -C sources/foo@bar push -u origin feat/x --force",
            "git -C sources/foo@bar push -u origin main:refs/heads/x",
            "git -C sources/../x@y push -u origin b",
            "git -C sources/foo@bar -c core.hooksPath=x add y",
            "git -C sources/foo@bar remote add y",
            "git log --output=/tmp/x",
            "ls && gh pr merge 3",
            "FOO=1 gh api repos/x",
            "timeout 5 gh api repos/x",
            "gh-wrapper issue comment 1 --delete-last",
            "gh-wrapper api --silent -X PATCH repos/a/issues/comments/1 -F body=@x -X DELETE",
            "git remote set-url origin x",
            "echo $(gh api user)",
        ):
            self.assertIsNotNone(self.refused(command), command)

    def test_a_widened_prefix_is_narrowed_back(self):
        self.assertIsNotNone(self.refused("git -C sources/foo@bar log"))
        self.assertIsNotNone(self.refused("git branch --show-current --foo"))
        self.assertIsNotNone(self.refused("gh-wrapper api --silent -X PATCH repos/a/pulls/1"))

    def test_a_command_outside_every_rule_is_left_to_vibe(self):
        self.assertIsNone(self.refused("pwd"))


class Splitting(unittest.TestCase):
    def test_operators_inside_quotes_do_not_split(self):
        self.assertEqual(guard.split_parts("echo 'a && b' | wc -l"), ["echo 'a && b'", "wc -l"])

    def test_wrappers_and_assignments_are_unwrapped(self):
        self.assertEqual(guard.unwrapped("A=1 timeout -k 5 30 gh api x"), "gh api x")


class Hook(unittest.TestCase):
    def run_hook(self, rules, event):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump(rules, handle)
        out = subprocess.run(
            [sys.executable, "-I", str(GUARD), handle.name],
            input=json.dumps(event), capture_output=True, text=True, check=True,
        ).stdout
        return json.loads(out) if out.strip() else None

    def test_a_denied_call_answers_deny(self):
        answer = self.run_hook(
            {"allow": ["*"], "deny": ["git push --force*"], "prefixes": []},
            {"tool_name": "file_system.bash", "tool_input": {"command": "git push --force"}},
        )
        self.assertEqual(answer["decision"], "deny")

    def test_an_allowed_call_answers_nothing(self):
        self.assertIsNone(self.run_hook(
            {"allow": ["ls:*"], "deny": [], "prefixes": ["ls"]},
            {"tool_name": "file_system.bash", "tool_input": {"command": "ls -la"}},
        ))

    def test_a_call_with_no_command_is_denied(self):
        answer = self.run_hook({"allow": [], "deny": [], "prefixes": []}, {"tool_name": "process.start", "tool_input": {}})
        self.assertEqual(answer["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
