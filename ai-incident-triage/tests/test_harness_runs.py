"""The prompt and the run summary of the triage on Claude Code and on Vibe."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src')

ISSUES = [{'repository': 'Jahia/example', 'number': 7, 'latest_failure_at': '2026-12-01T00:00:00Z'}]

VIBE_STREAM = [
    {'type': 'message', 'id': 'm-1', 'role': 'user', 'content': [{'type': 'text', 'text': 'Triage'}]},
    {'type': 'effect', 'id': 'effect-1', 'title': 'bash', 'state': {'status': 'running'},
     'detail': {'toolName': 'file_system.bash', 'input': {'command': 'gh-wrapper issue view 7'}}},
    {'type': 'effect', 'id': 'effect-1', 'title': 'bash', 'state': {'status': 'succeeded'},
     'detail': {'toolName': 'file_system.bash', 'input': {'command': 'gh-wrapper issue view 7'}}},
    {'type': 'message', 'id': 'm-2', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'Reading'}]},
    # Vibe repeats an entry at each update: the same message counts once.
    {'type': 'message', 'id': 'm-2', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'Reading the run.'}]},
    {'type': 'message', 'id': 'm-3', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'Posted.'}]},
]


class HarnessRunsTest(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.summary = os.path.join(self.root, 'summary.md')
        self.stream = os.path.join(self.root, 'triage.stream.jsonl')
        self.cortex = os.path.join(self.root, 'cortex')
        self.add_skill('jahia-ci-failure-analysis')

    def add_skill(self, name):
        folder = os.path.join(self.cortex, '.claude/skills', name)
        os.makedirs(folder)
        with open(os.path.join(folder, 'SKILL.md'), 'w', encoding='utf-8') as fh:
            fh.write('---\n')

    def run_script(self, name, *args, **env):
        environ = {k: v for k, v in os.environ.items() if k not in ('AGENT_HARNESS', 'AGENT_MODEL')}
        environ.update(GITHUB_STEP_SUMMARY=self.summary, **env)
        return subprocess.run([sys.executable, os.path.join(SRC, name), *args], env=environ, check=True,
                              capture_output=True, text=True).stdout

    def read(self, path):
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def build_prompt(self, issues=ISSUES, **env):
        self.run_script('build-prompts.py', os.path.join(ROOT, 'prompt.md'), self.root,
                        ISSUES_JSON=json.dumps(issues), MARKER='<!-- m -->', CORTEX_PATH=self.cortex, **env)
        return self.read(os.path.join(self.root, 'triage.prompt.md'))

    def write_stream(self, events):
        with open(self.stream, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(event) for event in events) + '\n')

    def test_the_claude_code_prompt_names_no_vibe_tool(self):
        prompt = self.build_prompt()
        self.assertNotIn('Mistral Vibe', prompt)
        self.assertNotIn('__', prompt.replace('<!-- m -->', ''))

    def test_the_vibe_prompt_ends_with_the_tools_of_vibe(self):
        prompt = self.build_prompt(AGENT_HARNESS='vibe')
        self.assertIn('## This run uses Mistral Vibe', prompt)
        self.assertIn('Skill is `skill`: load `jahia-ci-failure-analysis`', prompt)
        self.assertIn('Write is `write_file`', prompt)
        self.assertTrue(prompt.endswith('a shell command runs with `bash`.\n'))

    def test_the_prompt_names_the_skill_that_the_checkout_has(self):
        prompt = self.build_prompt(AGENT_HARNESS='vibe')
        self.assertEqual(prompt.count('`jahia-ci-failure-analysis`'), 4)
        self.assertNotIn('analyze-jahia-ci', prompt)
        self.add_skill('analyze-jahia-ci')
        self.assertNotIn('analyze-jahia-ci', self.build_prompt(AGENT_HARNESS='vibe'))

    def test_the_prompt_names_the_former_skill_on_an_older_checkout(self):
        shutil.rmtree(self.cortex)
        self.add_skill('analyze-jahia-ci')
        prompt = self.build_prompt(AGENT_HARNESS='vibe')
        self.assertEqual(prompt.count('`analyze-jahia-ci`'), 4)
        self.assertNotIn('jahia-ci-failure-analysis', prompt)

    def test_the_text_of_an_issue_keeps_a_word_that_reads_like_the_name_of_the_skill(self):
        prompt = self.build_prompt([{**ISSUES[0], 'title': 'Build fails on __SKILL__'}])
        self.assertIn('Build fails on __SKILL__', prompt)

    def test_a_checkout_with_neither_skill_stops_the_run(self):
        shutil.rmtree(self.cortex)
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.build_prompt()
        self.assertIn('jahia-ci-failure-analysis, analyze-jahia-ci', caught.exception.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, 'triage.prompt.md')))

    def test_summarize_run_reports_a_vibe_session_by_its_exit_code(self):
        self.write_stream(VIBE_STREAM)
        out = self.run_script('summarize-run.py', self.stream, 'all issues', '0', AGENT_MODEL='example-model')
        self.assertIn('[model] example-model (requested)', out)
        self.assertEqual(self.read(self.summary), '| all issues | success | 2 | n/a | n/a | 0 |\n')

    def test_summarize_run_reports_a_failed_vibe_session_as_an_error(self):
        self.write_stream(VIBE_STREAM)
        self.run_script('summarize-run.py', self.stream, 'all issues', '124')
        self.assertEqual(self.read(self.summary), '| all issues | error (exit 124) | 2 | n/a | n/a | 124 |\n')

    def test_summarize_run_keeps_a_claude_code_run_with_no_result_as_a_crash(self):
        self.write_stream([{'type': 'system', 'subtype': 'init', 'model': 'x'}])
        self.run_script('summarize-run.py', self.stream, 'all issues', '137')
        self.assertEqual(self.read(self.summary), '| all issues | no result (crash/kill) | n/a | n/a | n/a | 137 |\n')

    def test_summarize_run_reports_a_claude_code_result(self):
        self.write_stream([{'type': 'result', 'subtype': 'success', 'num_turns': 5, 'duration_ms': 3400,
                            'total_cost_usd': 0.5, 'result': 'done'}])
        self.run_script('summarize-run.py', self.stream, 'all issues', '0')
        self.assertEqual(self.read(self.summary), '| all issues | success | 5 | 3s | 0.5000 | 0 |\n')


if __name__ == '__main__':
    unittest.main()
