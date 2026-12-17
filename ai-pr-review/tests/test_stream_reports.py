"""The reports that src/ writes from the stream of a run of Claude Code or of Vibe."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')

VIBE_DENIED = [
    {'type': 'callback', 'id': 'cb-1', 'relatedEntryId': 'effect-1', 'title': 'bash',
     'detail': {'kind': 'approval', 'requiredPermissions': [{'scope': 'outside_directory'}]}},
    {'type': 'effect', 'id': 'effect-1', 'title': 'bash', 'state': {'status': 'running'},
     'detail': {'toolName': 'file_system.bash', 'input': {'command': 'gh api user'}}},
    {'type': 'effect', 'id': 'effect-1', 'title': 'bash',
     'state': {'status': 'failed', 'error': {'code': 'tool_denied', 'message': 'Tool execution denied'}},
     'detail': {'toolName': 'file_system.bash', 'input': {'command': 'gh api user'}}},
    # Vibe repeats an entry at each update: the same denial counts once.
    {'type': 'effect', 'id': 'effect-1', 'title': 'bash',
     'state': {'status': 'failed', 'error': {'code': 'tool_denied', 'message': 'Tool execution denied'}},
     'detail': {'toolName': 'file_system.bash', 'input': {'command': 'gh api user'}}},
    {'type': 'effect', 'id': 'effect-2', 'title': 'read_file',
     'state': {'status': 'failed', 'error': {'message': 'No such file'}},
     'detail': {'toolName': 'file_system.read_file', 'input': {'path': '/x'}}},
    {'type': 'message', 'id': 'm-1', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'Review'}]},
    {'type': 'message', 'id': 'm-1', 'role': 'assistant', 'content': [{'type': 'text', 'text': 'Review written.'}]},
]


class StreamReportsTest(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.stream = os.path.join(self.root, 'review.stream.jsonl')
        self.summary = os.path.join(self.root, 'summary.md')

    def write_stream(self, events):
        with open(self.stream, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(json.dumps(event) for event in events) + '\n')

    def run_script(self, name, *args, **env):
        environ = dict(os.environ, GITHUB_STEP_SUMMARY=self.summary, **env)
        return subprocess.run([sys.executable, os.path.join(SRC, name), *args], env=environ, check=True,
                              capture_output=True, text=True).stdout

    def read(self, path):
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_denied_calls_counts_a_claude_code_refusal(self):
        self.write_stream([
            {'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'id': 't1', 'name': 'Bash', 'input': {'command': 'gh api user'}}]}},
            {'type': 'system', 'subtype': 'permission_denied', 'tool_use_id': 't1', 'tool_name': 'Bash',
             'decision_reason_type': 'rule'},
        ])
        out = os.path.join(self.root, 'denied-calls.md')
        self.run_script('denied-calls.py', self.stream, out)
        report = self.read(out)
        self.assertIn('| 1 | `Bash` | `gh api user` | rule |', report)
        self.assertIn('- `Bash(gh api:*)` — reached for 1×', report)

    def test_denied_calls_counts_a_vibe_refusal_once_with_its_scope(self):
        self.write_stream(VIBE_DENIED)
        out = os.path.join(self.root, 'denied-calls.md')
        self.run_script('denied-calls.py', self.stream, out)
        report = self.read(out)
        self.assertIn('1 refused call(s), 1 distinct.', report)
        self.assertIn('| 1 | `Bash` | `gh api user` | needs approval: outside_directory |', report)
        self.assertIn('- `Bash(gh api:*)` — reached for 1×', report)
        self.assertNotIn('read_file', report)

    def test_summarize_run_reports_a_vibe_session_by_its_exit_code(self):
        self.write_stream(VIBE_DENIED)
        self.run_script('summarize-run.py', self.stream, 'Jahia-example-7', '0', '--no-trace',
                        AGENT_MODEL='example-model')
        self.assertEqual(self.read(self.summary),
                         '| Jahia-example-7 | success | example-model (requested) | 1 | n/a | n/a | 0 |\n')

    def test_summarize_run_keeps_a_claude_code_run_with_no_result_as_a_crash(self):
        self.write_stream([{'type': 'system', 'subtype': 'init', 'model': 'x'}])
        self.run_script('summarize-run.py', self.stream, 'k', '137', '--no-trace', AGENT_MODEL='opus')
        self.assertEqual(self.read(self.summary), '| k | no result (crash/kill) | unknown | n/a | n/a | n/a | 137 |\n')

    def test_render_transcript_renders_the_last_state_of_each_vibe_entry_once(self):
        self.write_stream(VIBE_DENIED)
        out = os.path.join(self.root, 'review.transcript.log')
        self.run_script('render-transcript.py', self.stream, out)
        transcript = self.read(out)
        self.assertEqual(transcript.count('--- tool call: file_system.bash (failed) ---'), 1)
        self.assertNotIn('(running)', transcript)
        self.assertIn('--- assistant ---\nReview written.\n', transcript)
        self.assertIn('--- approval asked: bash ---', transcript)


if __name__ == '__main__':
    unittest.main()
