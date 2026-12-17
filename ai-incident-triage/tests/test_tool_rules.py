"""The rules on the command name and on the old path of each cortex tool in the allow list."""
import os
import re
import unittest

ACTION = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'action.yml')


def read_rule_lists():
    with open(ACTION, encoding='utf-8') as fh:
        text = fh.read()
    # YAML: '' in a single-quoted string stands for one quote.
    default = re.search(r"\n  claude_code_allowed_tools:\n(?:    .*\n)*?    default: '((?:[^']|'')*)'", text)[1].replace("''", "'")
    rerun = re.search(r"format\('\{0\},([^']*)', inputs\.claude_code_allowed_tools\)", text)[1]
    return {'allowed_tools': default.split(','), 'rerun': rerun.split(',')}


class ToolRulesTest(unittest.TestCase):

    def test_each_rule_on_an_old_tool_path_has_the_same_rule_on_the_command_name(self):
        for name, rules in read_rule_lists().items():
            old = re.findall(r'^Bash\(tools/([a-z0-9-]+)/bin/\1(.*)$', '\n'.join(rules), re.MULTILINE)
            self.assertTrue(old, name)
            for tool, rest in old:
                with self.subTest(name=name, rule=f'{tool}{rest}'):
                    self.assertIn(f'Bash({tool}{rest}', rules)

    def test_each_rule_on_the_command_name_of_a_cortex_tool_keeps_its_rule_on_the_old_path(self):
        for name, rules in read_rule_lists().items():
            tools = set(re.findall(r'^Bash\(tools/([a-z0-9-]+)/bin/\1', '\n'.join(rules), re.MULTILINE))
            for rule in rules:
                match = re.match(r'Bash\(([a-z0-9-]+)([ :)].*)$', rule)
                if match and match[1] in tools:
                    with self.subTest(name=name, rule=rule):
                        self.assertIn(f'Bash(tools/{match[1]}/bin/{match[1]}{match[2]}', rules)


if __name__ == '__main__':
    unittest.main()
