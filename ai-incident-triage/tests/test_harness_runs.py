"""The prompt and the run summary of the triage on Claude Code and on Vibe."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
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
        self.write_checkout('jahia-ci-failure-analysis')

    def write_checkout(self, skill):
        shutil.rmtree(self.cortex, ignore_errors=True)
        folder = os.path.join(self.cortex, '.claude/skills', skill)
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
        names = ('jahia-ci-failure-analysis', 'analyze-jahia-ci')
        for name, other in (names, names[::-1]):
            self.write_checkout(name)
            for harness in ('claude-code', 'vibe'):
                with self.subTest(name=name, harness=harness):
                    prompt = self.build_prompt(AGENT_HARNESS=harness)
                    self.assertIn(f'invoke the `{name}` skill', prompt)
                    self.assertNotIn(other, prompt)

    def test_the_prompt_downloads_no_log_in_the_folder_of_the_project_sources(self):
        for harness in ('claude-code', 'vibe'):
            with self.subTest(harness=harness):
                prompt = self.build_prompt(AGENT_HARNESS=harness)
                self.assertIn('--dir scratchpad/ci-runs/incident-<key>`', prompt)
                self.assertIn('-P scratchpad/ci-runs/incident-<key> ', prompt)
                self.assertNotIn('sources/', prompt)

    def test_a_job_log_that_jahia_ci_triage_fetches_goes_outside_the_folder_of_the_project_sources(self):
        action = self.read(os.path.join(ROOT, 'action.yml'))
        step = action.split('- name: Run the triage agent over all issues\n')[1].split('\n    - name: ')[0]
        script = textwrap.dedent(step.split('\n      run: |\n')[1])
        agent = '#!/bin/sh\n{ [ -d "$CORTEX_SOURCES" ] && echo "$CORTEX_SOURCES"; } > "$LOG_DIR/fetch-folder"\n'
        commands = os.path.join(self.root, '.local/bin')
        os.makedirs(commands)
        for path in (os.path.join(commands, 'claude'), os.path.join(self.root, 'run.sh')):
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(agent)
            os.chmod(path, 0o755)
        for harness in ('claude-code', 'vibe'):
            with self.subTest(harness=harness):
                self.write_checkout('jahia-ci-failure-analysis')
                self.build_prompt(AGENT_HARNESS=harness)
                env = {k: v for k, v in os.environ.items() if k not in ('AGENT_MODEL', 'CORTEX_SOURCES')}
                env.update(HOME=self.root, LOG_DIR=self.root, HARNESS_DIR=self.root, AGENT_HARNESS=harness,
                           ISSUE_KEYS='Jahia-example-7', ALLOWED_TOOLS='Read', GITHUB_ACTION_PATH=ROOT,
                           GITHUB_STEP_SUMMARY=self.summary)
                # The options of `shell: bash` on GitHub Actions.
                subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', script],
                               cwd=self.cortex, env=env, check=True, capture_output=True)
                self.assertEqual(self.read(os.path.join(self.root, 'fetch-folder')),
                                 os.path.join(os.path.realpath(self.cortex), 'scratchpad/ci-runs/fetched\n'))

    def test_the_text_of_an_issue_keeps_a_word_that_reads_like_the_name_of_the_skill(self):
        prompt = self.build_prompt([{**ISSUES[0], 'title': 'Build fails on __SKILL__'}])
        self.assertIn('Build fails on __SKILL__', prompt)

    def test_a_checkout_with_neither_skill_stops_the_run(self):
        self.write_checkout('another-skill')
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            self.build_prompt()
        self.assertEqual(caught.exception.returncode, 1)
        self.assertTrue(caught.exception.stderr.startswith('::error title=No triage skill::'))
        self.assertIn('jahia-ci-failure-analysis, analyze-jahia-ci', caught.exception.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, 'triage.prompt.md')))

    def test_the_action_gives_its_checkout_to_the_script(self):
        step = self.read(os.path.join(ROOT, 'action.yml')).split('\n      id: prep\n')[1].split('\n      run: |\n')[0]
        self.assertIn('\n        CORTEX_PATH: ${{ inputs.cortex_path }}\n', step)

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
