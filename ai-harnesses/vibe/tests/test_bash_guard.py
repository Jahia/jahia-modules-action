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


def action_default(name, action=ROOT / "ai-issue-agent" / "run" / "action.yml"):
    """The default of an input of an action, ai-issue-agent/run by default, read without a YAML library."""
    current = None
    for line in action.read_text().splitlines():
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

    def test_the_session_runs_a_local_jahia_and_cypress(self):
        for prefix in ("cortex-lab", "tools/cortex-lab/bin/cortex-lab", "jahia-provisioning",
                       "tools/jahia-provisioning/bin/jahia-provisioning", "docker", "node", "npx", "yarn"):
            self.assertIn(prefix, self.rules["prefixes"], prefix)
        for command in (
            "tools/cortex-lab/bin/cortex-lab list",
            "cortex-lab up --name repro --conf jahia --profile search",
            "tools/jahia-provisioning/bin/jahia-provisioning apply labs/jahia/provisioning/x.yml --lab repro",
            "docker ps",
            "yarn --cwd tests install && npx cypress run --spec cypress/e2e/repro.cy.ts",
            "node --version",
        ):
            self.assertIsNone(self.refused(command), command)

    def test_the_session_drives_a_cypress_run(self):
        # The calls a jcontent run refused (jahia-modules-action#587, run 50133587765).
        for prefix in ("npm", "rm", "sed", "sleep", "free", "which", "google-chrome --version"):
            self.assertIn(prefix, self.rules["prefixes"], prefix)
        for command in (
            "sleep 90",
            "free -g",
            "which google-chrome chromium",
            "google-chrome --version",
            "npm init -y && npm install playwright-core",
            "sed -i 's/a.groovy/b.groovy/' labs/jahia/provisioning/list-sets.yaml",
            "rm -rf sources/jcontent/tests/results",
        ):
            self.assertIsNone(self.refused(command), command)

    def test_the_session_runs_the_verbs_of_a_worktree_under_both_names(self):
        for prefix in ("cortex-sources acquire", "cortex-workspace acquire", "cortex-workspace current",
                       "cortex-workspace release", "cortex-workspace list-worktrees"):
            self.assertIn(prefix, self.rules["prefixes"], prefix)
        for prefix in ("cortex-sources exec", "cortex-workspace exec", "cortex-workspace", "cortex-workspace prune"):
            self.assertNotIn(prefix, self.rules["prefixes"], prefix)

    def test_the_session_greps_recursively(self):
        self.assertIn("sensitive_file_patterns = []", self.policy)

    def test_no_rule_reads_the_environment_or_elevates(self):
        # Left to Vibe, whose headless run refuses a command its allowlist lacks.
        for prefix in ("env", "printenv", "sudo"):
            self.assertNotIn(prefix, self.rules["prefixes"], prefix)
        self.assertIsNotNone(self.refused("google-chrome --version && gh api repos/x"))

    def test_the_deny_rules_hold_past_a_lab_command(self):
        for command in ("docker ps && gh api repos/x", "npx cypress run; git push --force"):
            self.assertIsNotNone(self.refused(command), command)

    def test_a_widened_prefix_is_narrowed_back(self):
        self.assertIsNotNone(self.refused("git -C sources/foo@bar log"))
        self.assertIsNotNone(self.refused("git branch --show-current --foo"))
        self.assertIsNotNone(self.refused("gh-wrapper api --silent -X PATCH repos/a/pulls/1"))

    def test_a_command_outside_every_rule_is_left_to_vibe(self):
        self.assertIsNone(self.refused("pwd"))


def translate(allowed, disallowed):
    """The TOML policy, the notices and the hook rules that tool-policy.sh makes of two lists."""
    rules_file = Path(tempfile.mkdtemp()) / "rules.json"
    env = dict(os.environ, INPUT_CLAUDE_CODE_ALLOWED_TOOLS=allowed,
               INPUT_CLAUDE_CODE_DISALLOWED_TOOLS=disallowed, VIBE_BASH_RULES_FILE=str(rules_file))
    done = subprocess.run(["bash", str(POLICY)], env=env, capture_output=True, text=True, check=True)
    rules = json.loads(rules_file.read_text(encoding="utf-8")) if rules_file.exists() else {}
    return done.stdout, done.stderr, rules


class EditPathRules(unittest.TestCase):
    def test_an_edit_path_rule_also_rules_write_file(self):
        """Claude Code applies a path rule of Edit to Write too."""
        policy, _, _ = translate("Edit(//out/**)", "Edit(//src/**)")
        self.assertIn('[tools.write_file]\npermission = "ask"\nallowlist = ["/out/**"]\ndenylist = ["/src/**"]', policy)
        self.assertIn('[tools.edit]\npermission = "ask"\nallowlist = ["/out/**"]\ndenylist = ["/src/**"]', policy)

    def test_a_bare_edit_rule_leaves_write_file_alone(self):
        policy, _, _ = translate("Read", "Edit")
        self.assertIn('disabled_tools = ["edit"]', policy)
        self.assertNotIn("write_file", policy)


class PrReviewDefaults(unittest.TestCase):
    """The default lists of ai-pr-review, with the rules that its build-prompt.py adds for a run."""

    @classmethod
    def setUpClass(cls):
        root = Path(tempfile.mkdtemp())
        cls.log_dir = root / "logs"
        action = ROOT / "ai-pr-review" / "action.yml"
        env = dict(os.environ, PR_URL="https://github.com/Jahia/example/pull/7", MARKER="<!-- m -->",
                   CORTEX_PATH=str(root / "cortex"), AGENT_HARNESS="vibe",
                   ALLOWED_TOOLS=action_default("claude_code_allowed_tools", action),
                   DISALLOWED_TOOLS=action_default("claude_code_disallowed_tools", action))
        subprocess.run([sys.executable, str(ROOT / "ai-pr-review" / "src" / "build-prompt.py"), str(cls.log_dir)],
                       env=env, check=True, capture_output=True, text=True)
        cls.log_dir = cls.log_dir.resolve()
        cls.cortex = (root / "cortex").resolve()
        cls.policy, cls.notices, cls.rules = translate(
            (cls.log_dir / "allowed-tools.txt").read_text().strip(),
            (cls.log_dir / "disallowed-tools.txt").read_text().strip())

    def test_the_review_file_is_writable_and_the_cortex_checkout_is_not(self):
        self.assertIn(
            f'[tools.write_file]\npermission = "ask"\nallowlist = ["{self.log_dir}/reviews/**", '
            f'"{self.log_dir}/collected/**"]\ndenylist = ["{self.cortex}/**"]', self.policy)

    def test_the_tools_vibe_lacks_are_left_out_with_a_notice(self):
        for tool in ("ReportFindings", "NotebookEdit", "MultiEdit"):
            self.assertIn(f"Vibe has no {tool} tool", self.notices)

    def test_the_review_reads_and_renders(self):
        review = f"{self.log_dir}/reviews/pr-Jahia-example-7.review.json"
        for command in (
            "gh pr diff https://github.com/Jahia/example/pull/7 | head -200",
            "gh-wrapper pr view 7 --repo Jahia/example",
            f"tools/pr-review/bin/pr-review number-lines {self.log_dir}/context/diff.patch",
            f"python3 -m json.tool {review}",
            "git log --oneline -5",
        ):
            self.assertIsNone(guard.verdict(self.rules, command), command)

    def test_the_review_reaches_no_forge_write(self):
        for command in (
            "gh pr review 7 --approve",
            "gh-wrapper pr comment 7 --body x",
            "gh api repos/Jahia/example/pulls/7/reviews",
            "git push origin main",
            "git -C sources/example push",
            "git log --output=/tmp/x",
        ):
            self.assertIsNotNone(guard.verdict(self.rules, command), command)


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
