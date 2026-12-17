import json
import os
import subprocess
import tempfile
import unittest

ACTION = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'action.yml')
STEP = '- name: Put the commands of the cortex tools on the PATH'
# An entry prints the path that it reads as its own, which a tool uses to find its lib/, and its arguments.
ENTRY = '#!/bin/sh\nprintf "%s|" "$0" "$@"\n'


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


def write_executable(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)
    os.chmod(path, 0o755)


class LinkStepTest(unittest.TestCase):

    def setUp(self):
        # A space in the path of the checkout reaches the quoting of each command.
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='link step '))
        self.addCleanup(subprocess.run, ['rm', '-rf', self.root], check=True)
        self.cortex = os.path.join(self.root, 'cortex')
        self.venv = os.path.join(self.cortex, '.venv-cortex-3.13')
        self.runner_temp = os.path.join(self.root, 'temp')
        self.commands = os.path.join(self.runner_temp, 'cortex-commands')
        os.makedirs(self.runner_temp)
        for name in ('gh-wrapper', 'both', 'python3'):
            write_executable(os.path.join(self.venv, 'bin', name), ENTRY)
        os.makedirs(os.path.join(self.cortex, 'tools', 'gh-wrapper'))
        for name in ('jahia-pr', 'both'):
            write_executable(os.path.join(self.cortex, 'tools', name, 'bin', name), ENTRY)
        os.makedirs(os.path.join(self.cortex, 'tools', 'no-entry', 'src'))

    def run_step(self, virtual_env):
        home = os.path.join(self.root, 'home')
        answer = f'echo {virtual_env}' if virtual_env else 'exit 1'
        write_executable(os.path.join(home, '.local', 'bin', 'mise'),
                         f'#!/bin/sh\n[ "$*" = "exec -- printenv VIRTUAL_ENV" ] || exit 9\n{answer}\n')
        github_path = os.path.join(self.root, 'github_path')
        env = dict(os.environ, HOME=home, RUNNER_TEMP=self.runner_temp, GITHUB_PATH=github_path)
        # The options of `shell: bash` on GitHub Actions.
        result = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', read_step_script()],
                                cwd=self.cortex, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)
        return result, github_path

    def commands_run(self):
        """The path that each command of the folder runs, as that program reads it, and its arguments."""
        return {name: subprocess.run([os.path.join(self.commands, name), 'a', 'b c'], check=True,
                                     stdout=subprocess.PIPE, text=True).stdout
                for name in os.listdir(self.commands)}

    def test_a_tool_of_the_venv_runs_its_script_and_a_tool_of_the_old_layout_its_bin(self):
        result, github_path = self.run_step(self.venv)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.commands_run(), {
            'gh-wrapper': f"{os.path.join(self.venv, 'bin', 'gh-wrapper')}|a|b c|",
            'both': f"{os.path.join(self.venv, 'bin', 'both')}|a|b c|",
            'jahia-pr': f"{os.path.join(self.cortex, 'tools', 'jahia-pr', 'bin', 'jahia-pr')}|a|b c|",
        })
        with open(github_path, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), f'{self.commands}\n')

    def test_a_tool_with_no_command_gets_a_warning_that_names_it(self):
        result, _ = self.run_step(self.venv)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('::warning title=Cortex tools with no command::', result.stdout)
        self.assertIn(' no-entry', result.stdout)
        self.assertNotIn('jahia-pr', result.stdout.split('::warning', 1)[1].splitlines()[0])

    def test_a_cortex_with_no_venv_runs_the_old_layout(self):
        result, _ = self.run_step('')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.commands_run(), {
            'both': f"{os.path.join(self.cortex, 'tools', 'both', 'bin', 'both')}|a|b c|",
            'jahia-pr': f"{os.path.join(self.cortex, 'tools', 'jahia-pr', 'bin', 'jahia-pr')}|a|b c|",
        })

    def write_settings(self, name, settings):
        os.makedirs(os.path.join(self.cortex, '.claude'), exist_ok=True)
        with open(os.path.join(self.cortex, '.claude', name), 'w', encoding='utf-8') as fh:
            json.dump(settings, fh)

    def local_settings(self):
        path = os.path.join(self.cortex, '.claude', 'settings.local.json')
        if not os.path.exists(path):
            return None
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)

    def test_a_cortex_rule_on_the_old_path_alone_gets_its_twin_in_the_local_settings(self):
        old = 'Bash(tools/gh-wrapper/bin/gh-wrapper issue close:*)'
        for kind in ('deny', 'ask'):
            with self.subTest(kind=kind):
                self.write_settings('settings.json', {'permissions': {kind: [old, 'Read(tools/a/bin/a)']}})
                self.write_settings('settings.local.json', {'env': {'KEY': 'value'}})
                result, _ = self.run_step(self.venv)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(self.local_settings(), {
                    'env': {'KEY': 'value'}, 'permissions': {kind: ['Bash(gh-wrapper issue close:*)']}})
                self.assertIn('Added 1 rules on the command name', result.stdout)

    def test_a_twin_of_another_kind_does_not_stand_for_the_rule(self):
        self.write_settings('settings.json', {'permissions': {
            'deny': ['Bash(tools/gh-wrapper/bin/gh-wrapper pr merge:*)'], 'ask': ['Bash(gh-wrapper pr merge:*)']}})
        result, _ = self.run_step(self.venv)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.local_settings(), {'permissions': {'deny': ['Bash(gh-wrapper pr merge:*)']}})

    def test_a_cortex_rule_with_its_twin_writes_no_local_settings(self):
        self.write_settings('settings.json', {'permissions': {
            'deny': ['Bash(tools/gh-wrapper/bin/gh-wrapper pr merge:*)', 'Bash(gh-wrapper pr merge:*)'],
            'ask': ['Bash(gh-wrapper issue close:*)']}})
        result, _ = self.run_step(self.venv)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIsNone(self.local_settings())
        self.assertNotIn('Added', result.stdout)

    def test_a_uv_workspace_with_no_venv_fails_the_step(self):
        with open(os.path.join(self.cortex, 'pyproject.toml'), 'w', encoding='utf-8') as fh:
            fh.write('[project]\nname = "cortex"\n\n[tool.uv.workspace]\nmembers = ["tools/*"]\n')
        for virtual_env in ('', os.path.join(self.cortex, '.venv-not-synced')):
            with self.subTest(virtual_env=virtual_env):
                result, _ = self.run_step(virtual_env)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('::error title=No venv of the cortex tools::', result.stdout)


if __name__ == '__main__':
    unittest.main()
