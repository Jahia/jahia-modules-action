"""Tests of run.sh with a stub vibe CLI: the resume of a session that ended before its work was done.

Run: python3 -m unittest discover -s ai-harnesses/vibe/tests
"""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

RUN = Path(__file__).resolve().parent.parent / "run.sh"

# Records its arguments, one run a line, prints one stream line, and exits with the code that
# VIBE_STUB_EXIT names (0 by default). It writes an export.json and a process segment, as Vibe does.
STUB_VIBE = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_CALLS"
echo '{"type":"message","role":"assistant","content":[]}'
mkdir -p "$LOG_DIR/session/processes/process-1/segments"
printf '\033[31mError\033[0m pulling\r\nimage unauthorized\r\n' > "$LOG_DIR/session/processes/process-1/segments/0.bin"
echo '{"outcome":"finished"}' > "$LOG_DIR/export.json"
[ -z "${VIBE_STUB_SLEEP:-}" ] || sleep "$VIBE_STUB_SLEEP"
exit "${VIBE_STUB_EXIT:-0}"
"""


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        home = self.tmp / "home"
        (home / ".local" / "bin").mkdir(parents=True)
        stub = home / ".local" / "bin" / "vibe"
        stub.write_text(STUB_VIBE)
        stub.chmod(0o755)
        template = self.tmp / "template"
        template.mkdir()
        (template / "config.toml").write_text('active_model = "a-model"\n')
        (self.tmp / "logs").mkdir()
        (self.tmp / "runner").mkdir()
        self.prompt = self.tmp / "prompt.md"
        self.prompt.write_text("Do the task.\n")
        self.calls = self.tmp / "calls.txt"
        self.checks = self.tmp / "checks.txt"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "VIBE_HOME_TEMPLATE": str(template),
            "RUNNER_TEMP": str(self.tmp / "runner"),
            "LOG_DIR": str(self.tmp / "logs"),
            "PROMPT_FILE": str(self.prompt),
            "AGENT_MODEL": "a-model",
            "STUB_CALLS": str(self.calls),
            "STUB_CHECKS": str(self.checks),
        }

    def run_script(self, **env):
        return subprocess.run(
            ["bash", str(RUN)], cwd=self.tmp, env={**self.env, **env},
            capture_output=True, text=True, timeout=60,
        )

    def runs(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    # Exits 0 (work remains) for its first `pending` runs, then 1.
    def check(self, pending):
        return f'echo x >> "$STUB_CHECKS"; [ "$(wc -l < "$STUB_CHECKS")" -le {pending} ]'

    def run_home_config(self):
        return next((self.tmp / "runner").glob("vibe-home-run.*/config.toml")).read_text()

    def test_the_translated_tool_policy_lands_before_the_first_table_of_the_config(self):
        template = Path(self.env["VIBE_HOME_TEMPLATE"])
        (template / "config.toml").write_text('active_model = "a-model"\n\n[[models]]\nname = "a-model"\n')
        result = self.run_script(INPUT_CLAUDE_CODE_DISALLOWED_TOOLS="WebFetch")
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.run_home_config()
        self.assertLess(config.index('disabled_tools = ["web_fetch"]'), config.index("[[models]]"))

    def test_a_vibe_tool_permissions_fragment_lands_before_the_first_table(self):
        template = Path(self.env["VIBE_HOME_TEMPLATE"])
        (template / "config.toml").write_text('active_model = "a-model"\n\n[[models]]\nname = "a-model"\n')
        result = self.run_script(INPUT_VIBE_TOOL_PERMISSIONS='disabled_tools = ["web_fetch"]')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.run_home_config()
        self.assertLess(config.index('disabled_tools = ["web_fetch"]'), config.index("[[models]]"))

    def test_a_template_with_no_table_takes_the_policy_at_its_end(self):
        result = self.run_script(INPUT_VIBE_TOOL_PERMISSIONS='disabled_tools = ["web_fetch"]')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('disabled_tools = ["web_fetch"]', self.run_home_config())

    def test_no_check_runs_the_cli_once(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs()
        self.assertEqual(len(runs), 1)
        self.assertIn("--prompt-file", runs[0])
        self.assertIn("--session-id", runs[0])
        self.assertIn("--model a-model", runs[0])

    def test_a_pending_task_resumes_the_same_session_without_the_model(self):
        result = self.run_script(AGENT_CONTINUE_CHECK=self.check(1))
        self.assertEqual(result.returncode, 0, result.stderr)
        first, resume = self.runs()
        session_id = first.split("--session-id ")[1].split()[0]
        self.assertIn(f"--resume {session_id}", resume)
        self.assertNotIn("--model", resume)
        self.assertNotIn(str(self.prompt), resume)
        self.assertTrue((self.tmp / "logs" / "export.1.json").exists())
        self.assertEqual(result.stdout.count('"type":"message"'), 2)

    def test_the_resumes_stop_at_the_limit(self):
        result = self.run_script(AGENT_CONTINUE_CHECK=self.check(99))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.runs()), 4)

    def test_a_failed_run_is_not_resumed(self):
        result = self.run_script(AGENT_CONTINUE_CHECK=self.check(99), VIBE_STUB_EXIT="3")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(len(self.runs()), 1)

    def test_a_check_that_cannot_read_the_state_stops_the_resumes(self):
        result = self.run_script(AGENT_CONTINUE_CHECK="exit 2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.runs()), 1)

    def test_no_resume_when_the_budget_is_nearly_spent(self):
        # BUDGET_MINUTES=1 leaves the 30s floor, under the two minutes a resume needs.
        result = self.run_script(AGENT_CONTINUE_CHECK=self.check(99), BUDGET_MINUTES="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.runs()), 1)
        self.assertIn("--time-limit", self.runs()[0])

    def test_the_output_of_a_background_process_is_readable(self):
        self.run_script()
        log = (self.tmp / "logs" / "processes" / "process-1.log").read_text()
        self.assertEqual(log, "Error pulling\nimage unauthorized\n")

    def test_a_term_reaches_the_cli_and_ends_the_resumes(self):
        process = subprocess.Popen(
            ["bash", str(RUN)], cwd=self.tmp,
            env={**self.env, "AGENT_CONTINUE_CHECK": self.check(99), "VIBE_STUB_SLEEP": "30"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(100):
            if self.calls.exists():
                break
            time.sleep(0.1)
        process.terminate()
        self.assertNotEqual(process.wait(timeout=10), 0)
        self.assertEqual(len(self.runs()), 1)


if __name__ == "__main__":
    unittest.main()
