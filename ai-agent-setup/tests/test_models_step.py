import json
import os
import subprocess
import tempfile
import unittest

ACTION = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'action.yml')
STEP = '- name: Resolve the models'
POLICY = json.dumps({'claude-code': {'simple': 'small', 'medium': 'mid', 'complex': 'big'}})


def read_step_script():
    with open(ACTION, encoding='utf-8') as fh:
        lines = fh.read().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == STEP)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == 'run: |')
    indent = len(lines[run + 1]) - len(lines[run + 1].lstrip())
    script = []
    for line in lines[run + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        script.append(line[indent:])
    return '\n'.join(script)


class ModelsStepTest(unittest.TestCase):

    def run_step(self, models_config='', harness='claude-code', **deprecated):
        root = tempfile.mkdtemp(prefix='models step ')
        self.addCleanup(subprocess.run, ['rm', '-rf', root], check=True)
        github_env = os.path.join(root, 'github_env')
        env = dict(os.environ, GITHUB_ENV=github_env, MODELS_CONFIG=models_config, HARNESS=harness,
                   COMPLEXITY='medium')
        for alias in ('OPUS', 'SONNET', 'HAIKU'):
            env[f'DEPRECATED_{alias}_MODEL'] = deprecated.get(alias.lower(), '')
        result = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', read_step_script()],
                                env=env, capture_output=True, text=True, check=False)
        exported = ''
        if os.path.exists(github_env):
            with open(github_env, encoding='utf-8') as fh:
                exported = fh.read()
        return result, exported.splitlines()

    def test_the_deprecated_inputs_fill_the_aliases_when_no_policy_is_given(self):
        result, exported = self.run_step(opus='big-old', sonnet='mid-old')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(exported, ['ALIAS_OPUS_MODEL=big-old', 'ALIAS_SONNET_MODEL=mid-old'])
        self.assertIn('deprecated', result.stderr)

    def test_the_policy_wins_over_the_deprecated_inputs(self):
        result, exported = self.run_step(POLICY, opus='big-old')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ALIAS_OPUS_MODEL=big', exported)
        self.assertIn('AGENT_MODEL=mid', exported)
        self.assertNotIn('ALIAS_OPUS_MODEL=big-old', exported)

    def test_no_policy_and_no_deprecated_input_exports_nothing(self):
        result, exported = self.run_step()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(exported, [])

    def test_vibe_with_no_policy_fails_whatever_the_deprecated_inputs(self):
        result, _ = self.run_step(harness='vibe', opus='big-old')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No model policy', result.stderr)


if __name__ == '__main__':
    unittest.main()
