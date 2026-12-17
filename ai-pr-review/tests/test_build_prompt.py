"""The allow list and the tool surface that src/build-prompt.py writes for one run."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'src', 'build-prompt.py')
PR_URL = 'https://github.com/Jahia/example/pull/7'
ORIGIN = 'https://github.com/Jahia/example.git'
REVIEW_NAME = 'pr-Jahia-example-7.review.json'
GIT_READS = ('diff', 'log', 'show', 'grep', 'blame')


def run_script(log_dir, allowed_tools, disallowed_tools='', review_round='', cortex_path=None, checkout='',
               reviewed_sha='', bin_dir=None, path=None, harness=''):
    if cortex_path is None:
        cortex_path = os.path.join(os.path.dirname(log_dir), 'cortex')
    env = dict(os.environ, PR_URL=PR_URL, MARKER='<!-- marker -->', CORTEX_PATH=cortex_path,
               ALLOWED_TOOLS=allowed_tools, DISALLOWED_TOOLS=disallowed_tools, REVIEW_ROUND=review_round,
               CHECKOUT=checkout, REVIEWED_SHA=reviewed_sha, AGENT_HARNESS=harness)
    if path is not None:
        env['PATH'] = path
    if bin_dir:
        env['PATH'] = bin_dir + os.pathsep + env['PATH']
    return subprocess.run([sys.executable, SCRIPT, log_dir], env=env, check=True,
                          capture_output=True, text=True)


def read_outputs(log_dir):
    with open(os.path.join(log_dir, 'allowed-tools.txt'), encoding='utf-8') as fh:
        allowed = fh.read().rstrip('\n')
    with open(os.path.join(log_dir, 'review.system.md'), encoding='utf-8') as fh:
        surface = fh.read()
    return allowed, surface


def run_build_prompt(log_dir, *args, **options):
    run_script(log_dir, *args, **options)
    return read_outputs(log_dir)


def make_checkout(path, origin=''):
    git = ['git', '-C', path, '-c', 'user.name=test', '-c', 'user.email=test@example.com',
           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    subprocess.run(['git', 'init', '-q', path], check=True)
    if origin:
        subprocess.run(['git', '-C', path, 'remote', 'add', 'origin', origin], check=True)
    subprocess.run(git + ['commit', '-q', '--allow-empty', '-m', 'head'], check=True)
    return subprocess.run(git + ['rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()


def read_action():
    with open(os.path.join(os.path.dirname(os.path.dirname(SCRIPT)), 'action.yml'), encoding='utf-8') as fh:
        return fh.read()


def read_action_default(name):
    return re.search(rf"\n  {name}:\n(?:    .*\n)*?    default: '([^']*)'", read_action()).group(1)


def write_git(root, script):
    bin_dir = os.path.join(root, 'bin')
    os.makedirs(bin_dir, exist_ok=True)
    with open(os.path.join(bin_dir, 'git'), 'w', encoding='utf-8') as fh:
        fh.write(f'#!/bin/sh\n{script}\n')
    os.chmod(os.path.join(bin_dir, 'git'), 0o755)
    return bin_dir


def select_bash_rules(rules):
    return [rule for rule in rules.split(',') if rule.startswith('Bash(')]


def matches(rule, command):
    # A model of the matcher of Claude Code: before a trailing `:*` the rule is literal, elsewhere `*` is any text.
    pattern = rule[len('Bash('):-len(')')].replace('\\' * 4, '\\')
    if pattern.endswith(':*'):
        prefix = pattern[:-len(':*')]
        return command == prefix or command.startswith(prefix + ' ')
    return re.fullmatch('.*'.join(map(re.escape, pattern.split('*'))), command, re.DOTALL) is not None


class BuildPromptTest(unittest.TestCase):

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)

    def test_the_allow_list_ends_on_the_three_rules_of_the_run(self):
        log_dir = os.path.join(self.root, 'logs')
        allowed, _ = run_build_prompt(log_dir, 'Read,Bash(git log:*)')
        self.assertEqual(allowed, ','.join([
            'Read,Bash(git log:*)',
            f'Edit(/{log_dir}/reviews/**)',
            f'Edit(/{log_dir}/collected/**)',
            f'Bash(python3 -m json.tool {log_dir}/reviews/{REVIEW_NAME})',
        ]))

    def read_denied(self, log_dir):
        with open(os.path.join(log_dir, 'disallowed-tools.txt'), encoding='utf-8') as fh:
            return fh.read().rstrip('\n')

    def test_the_deny_list_ends_on_the_rule_of_the_cortex_checkout(self):
        """An absolute rule: Claude Code 2.1.325 matches `Edit(./**)` in the --add-dir log directory too."""
        log_dir = os.path.join(self.root, 'logs')
        cortex = os.path.join(self.root, 'cortex')
        run_build_prompt(log_dir, 'Read', 'Edit,Bash(git push:*)', cortex_path=cortex)
        self.assertEqual(self.read_denied(log_dir), f'Edit,Bash(git push:*),Edit(/{cortex}/**)')

    def test_the_deny_rule_names_the_resolved_cortex_checkout(self):
        target = os.path.join(self.root, 'target')
        os.mkdir(target)
        link = os.path.join(self.root, 'link')
        os.symlink(target, link)
        log_dir = os.path.join(self.root, 'logs')
        run_build_prompt(log_dir, 'Read', cortex_path=link)
        self.assertEqual(self.read_denied(log_dir), f'Edit(/{target}/**)')

    def test_the_surface_names_the_deny_rule_of_the_cortex_checkout(self):
        cortex = os.path.join(self.root, 'cortex')
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'), 'Read', 'Edit', cortex_path=cortex)
        self.assertIn(f'- Tools: Edit, Edit(/{cortex}/**).\n', surface)

    def test_a_log_directory_inside_the_cortex_checkout_stops_the_script(self):
        """The deny rule of the checkout would refuse every write of the agent."""
        cortex = os.path.join(self.root, 'cortex')
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            run_build_prompt(os.path.join(cortex, 'logs'), 'Read', cortex_path=cortex)
        self.assertIn('inside the cortex checkout', raised.exception.stderr)

    def test_the_default_deny_list_of_the_action_carries_no_relative_edit_rule(self):
        default = read_action_default('claude_code_disallowed_tools')
        self.assertTrue(default.startswith('Edit,'))
        self.assertNotIn('Edit(./**)', default)

    def read_call(self, log_dir):
        with open(os.path.join(log_dir, 'review.prompt.md'), encoding='utf-8') as fh:
            return fh.read()

    def test_the_call_passes_the_round_that_the_trail_gives(self):
        """A runner keeps no trace between runs, so the prep step reads the round from the trail of the PR."""
        log_dir = os.path.join(self.root, 'logs')
        run_build_prompt(log_dir, 'Read', review_round='3')
        self.assertTrue(self.read_call(log_dir).rstrip('\n').endswith(' --round 3'))

    def test_the_call_with_no_round_passes_none(self):
        """With no checkout, with a checkout that the prep step refuses, or with a Cortex that has no trail, the run
        records no round."""
        log_dir = os.path.join(self.root, 'logs')
        run_build_prompt(log_dir, 'Read')
        self.assertNotIn('--round', self.read_call(log_dir))

    def test_the_rules_name_the_resolved_log_directory(self):
        """A rule that names a symbolic link may not match the path that the CLI compares."""
        target = os.path.join(self.root, 'target')
        os.mkdir(target)
        link = os.path.join(self.root, 'link')
        os.symlink(target, link)
        allowed, _ = run_build_prompt(link, 'Read')
        self.assertIn(f'Edit(/{target}/reviews/**)', allowed)
        self.assertNotIn(link, allowed)

    def test_a_prefix_entry_ends_on_the_marker_in_the_surface(self):
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'),
                                      'Bash(git log:*),Bash(git show *)')
        self.assertIn('  - `git log …`\n', surface)
        self.assertIn('  - `git show …`\n', surface)

    def test_an_exact_entry_keeps_its_whole_command_in_the_surface(self):
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'), 'Bash(git branch -a)')
        self.assertIn('  - `git branch -a`\n', surface)

    def test_the_surface_names_the_write_tool(self):
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'), 'Read')
        self.assertIn('Write each\n  file with the Write tool', surface)

    def test_the_surface_tells_the_agent_to_run_a_cortex_tool_by_its_command_name(self):
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'), 'Read')
        self.assertIn('A cortex tool runs by its command name', surface)
        self.assertIn('`tools/<tool>/bin/<tool>`', surface)

    def test_a_checkout_adds_the_git_reads_of_the_inspectors_with_its_literal_path(self):
        log_dir = os.path.join(self.root, 'logs')
        checkout = f'{self.root}/cortex//sources/example'
        allowed, _ = run_build_prompt(log_dir, 'Read', checkout=checkout, reviewed_sha=make_checkout(checkout))
        self.assertTrue(allowed.endswith(','.join(f'Bash(git -C {checkout} {verb}:*)' for verb in GIT_READS)))

    def test_a_checkout_path_with_each_typable_sign_keeps_the_git_reads(self):
        log_dir = os.path.join(self.root, 'logs')
        checkout = os.path.join(self.root, 'Ex_9@a+b-c.d', 'example')
        result = run_script(log_dir, 'Read', checkout=checkout, reviewed_sha=make_checkout(checkout))
        allowed, _ = read_outputs(log_dir)
        self.assertTrue(allowed.endswith(','.join(f'Bash(git -C {checkout} {verb}:*)' for verb in GIT_READS)))
        self.assertNotIn('No git reads', result.stderr)

    def run_at_checkout(self, allowed_tools='Read', disallowed_tools=''):
        log_dir = os.path.join(self.root, 'logs')
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        allowed, surface = run_build_prompt(log_dir, allowed_tools, disallowed_tools, checkout=checkout,
                                            reviewed_sha=make_checkout(checkout))
        return checkout, allowed, self.read_denied(log_dir), surface

    def test_a_checkout_adds_the_fences_of_the_git_reads_to_any_deny_list(self):
        checkout, _, denied, _ = self.run_at_checkout('Read', 'Edit')
        fences = ['*--output*', 'grep *O*', 'grep *--op*', "*'*", '*"*', '*' + '\\' * 4 + '*', '*$*', '*`*', '*{*']
        cortex_rule = f"Edit(/{os.path.join(self.root, 'cortex')}/**)"
        self.assertEqual(denied, ','.join(['Edit', cortex_rule] + [f'Bash(git -C {checkout} {fence})' for fence in fences]))

    def test_the_fences_deny_each_escape_of_a_git_read(self):
        checkout, _, denied, _ = self.run_at_checkout()
        denied = select_bash_rules(denied)
        escapes = ['diff --output=/tmp/x', 'grep -lOsh x', 'grep --open-files-in-pager=sh x', 'log --out"put"=x',
                   "log --out'put'=x", 'log --out\\put=x', 'log $OPTION', 'log `echo x`', 'log --out{put,}=x']
        for escape in escapes:
            with self.subTest(escape=escape):
                self.assertTrue(any(matches(rule, f'git -C {checkout} {escape}') for rule in denied))

    def test_the_default_lists_of_the_action_allow_each_plain_read(self):
        checkout, allowed, denied, _ = self.run_at_checkout(read_action_default('claude_code_allowed_tools'),
                                                            read_action_default('claude_code_disallowed_tools'))
        allowed, denied = select_bash_rules(allowed), select_bash_rules(denied)
        for read in ('log --oneline -5', 'grep -n foo', 'diff origin/main...HEAD', 'blame README.md', 'show HEAD:a.md'):
            with self.subTest(read=read):
                command = f'git -C {checkout} {read}'
                self.assertTrue(any(matches(rule, command) for rule in allowed))
                self.assertFalse(any(matches(rule, command) for rule in denied))

    def test_the_default_allow_list_of_the_action_admits_no_global_option(self):
        checkout, allowed, _, _ = self.run_at_checkout(read_action_default('claude_code_allowed_tools'),
                                                       read_action_default('claude_code_disallowed_tools'))
        allowed = select_bash_rules(allowed)
        options = ('-c core.fsmonitor=sh diff HEAD', '--config-env=core.pager=X log -1', '--exec-path=/tmp show HEAD')
        for option in options:
            with self.subTest(option=option):
                self.assertFalse(any(matches(rule, f'git -C {checkout} {option}') for rule in allowed))

    def test_no_checkout_adds_no_git_rule(self):
        log_dir = os.path.join(self.root, 'logs')
        allowed, surface = run_build_prompt(log_dir, 'Read')
        self.assertNotIn('git -C', allowed)
        self.assertNotIn('git -C', self.read_denied(log_dir))
        self.assertIn('this run has no checkout of it', surface)

    def test_a_checkout_off_the_reviewed_head_adds_no_git_rule(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        checkout_head = make_checkout(checkout)
        not_a_checkout = os.path.join(self.root, 'cortex', 'sources', 'plain')
        os.makedirs(not_a_checkout)
        missing = os.path.join(self.root, 'cortex', 'sources', 'missing')
        outer = os.path.join(self.root, 'outer')
        outer_head = make_checkout(outer)
        nested = os.path.join(outer, 'sources', 'plain')
        os.makedirs(nested)
        untypable = os.path.join(self.root, 'my work', 'example')
        untypable_head = make_checkout(untypable)
        head = 'f' * 40
        cases = (
            (checkout, head, f'the checkout {checkout} is at {checkout_head}, not at the reviewed head {head}'),
            (untypable, head, f'the checkout {untypable} is at {untypable_head}, not at the reviewed head {head}'),
            (checkout, '', 'the pre-fetch step read no reviewed head'),
            (not_a_checkout, head, f'git cannot read the head of the checkout {not_a_checkout}: fatal:'),
            (missing, head, f'git cannot read the head of the checkout {missing}: fatal:'),
            (nested, outer_head, f'the checkout {nested} is no repository of its own: git reads the one at {outer}'),
        )
        for path, reviewed_sha, warning in cases:
            with self.subTest(path=path, reviewed_sha=reviewed_sha):
                log_dir = os.path.join(self.root, 'logs')
                result = run_script(log_dir, 'Read', checkout=path, reviewed_sha=reviewed_sha)
                allowed, surface = read_outputs(log_dir)
                self.assertNotIn('git -C', allowed)
                self.assertNotIn('git -C', self.read_denied(log_dir))
                self.assertNotIn('git -C', surface)
                self.assertIn('so review none of its files', surface)
                self.assertIn(f'::warning title=No git reads::{warning}', result.stderr)

    def write_fake_git(self, checkout, body):
        call = f'-C {checkout} rev-parse --show-toplevel --verify HEAD'
        return write_git(self.root,
                         f'[ "$*" = "{call}" ] || {{ echo "fatal: unexpected call $*" >&2; exit 9; }}\n{body}')

    def test_a_head_that_git_cannot_read_names_the_error_of_git(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        os.makedirs(checkout)
        for stderr, error in (('warning: x\\nfatal: dubious ownership\\nhint: y\\n', 'fatal: dubious ownership'),
                              ('error: b\\nhint: c\\n', 'error: b'),
                              ('note: a\\nlast line\\n', 'last line'),
                              ('', 'exit code 3')):
            with self.subTest(error=error):
                bin_dir = self.write_fake_git(checkout, f"printf '{stderr}' >&2\nexit 3")
                result = run_script(os.path.join(self.root, 'logs'), 'Read', checkout=checkout, reviewed_sha='f' * 40,
                                    bin_dir=bin_dir)
                self.assertIn(f'git cannot read the head of the checkout {checkout}: {error}\n', result.stderr)

    def test_a_head_that_git_cannot_read_names_the_error_of_git_in_any_locale(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        os.makedirs(checkout)
        bin_dir = self.write_fake_git(checkout, '[ "$LC_ALL" = C ] && echo "fatal: dubious ownership" >&2 '
                                                '|| echo "fatal : propriété douteuse" >&2\necho "hint: y" >&2\nexit 3')
        with mock.patch.dict(os.environ, {'LC_ALL': 'fr_FR.UTF-8'}):
            result = run_script(os.path.join(self.root, 'logs'), 'Read', checkout=checkout, reviewed_sha='f' * 40,
                                bin_dir=bin_dir)
        self.assertIn(f'git cannot read the head of the checkout {checkout}: fatal: dubious ownership\n',
                      result.stderr)

    def test_a_run_with_no_git_names_the_error_of_the_call(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        os.makedirs(checkout)
        empty = os.path.join(self.root, 'empty')
        os.makedirs(empty)
        log_dir = os.path.join(self.root, 'logs')
        result = run_script(log_dir, 'Read', checkout=checkout, reviewed_sha='f' * 40, path=empty)
        self.assertIn(f'::warning title=No git reads::git cannot read the head of the checkout {checkout}: ',
                      result.stderr)
        self.assertIn("No such file or directory: 'git'\n", result.stderr)
        self.assertIn('so review none of its files', read_outputs(log_dir)[1])

    def test_a_toplevel_that_the_script_cannot_compare_names_the_error(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'example')
        os.makedirs(checkout)
        for case, stdout in (('no toplevel', f'{"f" * 40}\\n'), ('no UTF-8', f'\\377\\n{"f" * 40}\\n')):
            with self.subTest(case=case):
                bin_dir = self.write_fake_git(checkout, f"printf '{stdout}'")
                log_dir = os.path.join(self.root, 'logs')
                result = run_script(log_dir, 'Read', checkout=checkout, reviewed_sha='f' * 40, bin_dir=bin_dir)
                self.assertIn(f'::warning title=No git reads::the script cannot compare the checkout {checkout} '
                              'with the toplevel that git printed: [Errno 2] No such file or directory: ',
                              result.stderr)
                self.assertIn('so review none of its files', read_outputs(log_dir)[1])

    def test_a_checkout_path_in_another_case_keeps_the_git_reads(self):
        checkout = os.path.join(self.root, 'cortex', 'sources', 'Example')
        reviewed_sha = make_checkout(checkout)
        typed = os.path.join(self.root, 'cortex', 'sources', 'example')
        if not os.path.isdir(typed):
            self.skipTest('the file system of the temporary directory is case-sensitive')
        log_dir = os.path.join(self.root, 'logs')
        result = run_script(log_dir, 'Read', checkout=typed, reviewed_sha=reviewed_sha)
        allowed, _ = read_outputs(log_dir)
        self.assertTrue(allowed.endswith(','.join(f'Bash(git -C {typed} {verb}:*)' for verb in GIT_READS)))
        self.assertNotIn('No git reads', result.stderr)

    def test_a_checkout_path_that_the_agent_cannot_type_adds_no_git_rule(self):
        for name in ('my work', 'star*', 'café', 'dollar$sign', "quote'mark", 'comma,list'):
            with self.subTest(name=name):
                checkout = os.path.join(self.root, name, 'example')
                log_dir = os.path.join(self.root, 'logs')
                result = run_script(log_dir, 'Read', checkout=checkout, reviewed_sha=make_checkout(checkout))
                allowed, surface = read_outputs(log_dir)
                self.assertNotIn('git -C', allowed)
                self.assertNotIn('git -C', self.read_denied(log_dir))
                self.assertNotIn('git -C', surface)
                self.assertIn(f'`git` cannot run in the checkout at `{checkout}`', surface)
                self.assertIn('Read, Grep and Glob open its files, at the reviewed head', surface)
                self.assertIn(f'::warning title=No git reads::the agent cannot type the checkout path {checkout}',
                              result.stderr)

    def test_the_surface_states_the_git_reads_of_the_checkout(self):
        checkout, _, _, surface = self.run_at_checkout()
        self.assertIn(f'  - `git -C {checkout} grep …`\n', surface)
        self.assertIn(f'only as `git -C {checkout}`', surface)
        self.assertIn('The clone is blobless', surface)

    def test_the_surface_names_the_words_that_the_deny_list_refuses_in_a_git_read(self):
        _, _, _, surface = self.run_at_checkout('Read', read_action_default('claude_code_disallowed_tools'))
        self.assertIn('so search such a word with Grep: `push`, `commit`, `switch`, `checkout`, `reset`, `remote`.',
                      surface)
        _, _, _, surface = self.run_at_checkout('Read', 'Edit')
        self.assertNotIn('such a word', surface)

    def test_the_surface_shows_the_backslash_that_a_fence_denies(self):
        checkout, _, _, surface = self.run_at_checkout()
        self.assertIn(f'  - `git -C {checkout} *\\*`\n', surface)

    def test_a_rule_that_mixes_a_wildcard_with_the_trailing_prefix_prints_a_warning(self):
        for allowed_tools, disallowed_tools, prefix, advice in (
                ('Read', 'Bash(git -C * push:*)', 'git -C * push',
                 'Write Bash(git -C * push *) and Bash(git -C * push) instead.'),
                ('Bash(git -C * log:*)', 'Edit', 'git -C * log',
                 'Write its prefix with no *, because a * in an allow rule admits any word in its place.')):
            with self.subTest(prefix=prefix):
                result = run_script(os.path.join(self.root, 'logs'), allowed_tools, disallowed_tools)
                self.assertIn(f'::warning title=Dead permission rule::Bash({prefix}:*) matches no command. '
                              f'{advice}\n', result.stderr)
                self.assertEqual(result.stderr.count('Dead permission rule'), 1)
        result = run_script(os.path.join(self.root, 'logs'), 'Bash(git log:*)', 'Bash(git -C * push *)')
        self.assertNotIn('Dead permission rule', result.stderr)

    def test_the_surface_leaves_out_a_rule_that_matches_no_command(self):
        for allowed_tools, disallowed_tools in (('Read', 'Bash(git -C * push:*)'), ('Bash(git -C * log:*)', 'Edit')):
            with self.subTest(allowed_tools=allowed_tools, disallowed_tools=disallowed_tools):
                _, surface = run_build_prompt(os.path.join(self.root, 'logs'), allowed_tools, disallowed_tools)
                self.assertNotIn('git -C *', surface)

    def test_the_model_of_the_matcher_reads_a_mixed_rule_as_a_literal_prefix(self):
        self.assertFalse(matches('Bash(git -C * log:*)', 'git -C /work/example log -1'))
        self.assertTrue(matches('Bash(git -C * log:*)', 'git -C * log -1'))
        self.assertTrue(matches('Bash(git -C * log *)', 'git -C /work/example log -1'))

    def test_the_default_lists_of_the_action_mix_no_wildcard_with_the_trailing_prefix(self):
        for name in ('claude_code_allowed_tools', 'claude_code_disallowed_tools'):
            self.assertEqual(re.findall(r'Bash\([^)]*\*[^)]*:\*\)', read_action_default(name)), [], name)

    def test_the_default_deny_list_of_the_action_denies_each_git_write_in_a_directory(self):
        denied = read_action_default('claude_code_disallowed_tools').split(',')
        for write in ('push', 'commit', 'switch', 'checkout', 'reset', 'remote'):
            with self.subTest(write=write):
                self.assertIn(f'Bash(git -C * {write} *)', denied)
                self.assertIn(f'Bash(git -C * {write})', denied)

    def test_the_default_allow_list_of_the_action_grants_each_verb_of_pr_review(self):
        allowed = read_action_default('claude_code_allowed_tools').split(',')
        for verb in ('lenses', 'number-lines', 'render', 'record'):
            self.assertIn(f'Bash(pr-review {verb}:*)', allowed)
            self.assertIn(f'Bash(tools/pr-review/bin/pr-review {verb}:*)', allowed)

    def test_on_claude_code_the_prompt_is_the_call_of_the_skill_alone(self):
        for harness in ('', 'claude-code'):
            with self.subTest(harness=harness):
                log_dir = os.path.join(self.root, f'logs-{harness or "unset"}')
                _, surface = run_build_prompt(log_dir, 'Read,ReportFindings', harness=harness)
                call = self.read_call(log_dir)
                self.assertTrue(call.startswith('/pr-review ci '))
                self.assertEqual(call.count('\n'), 1)
                self.assertIn('ReportFindings', surface)
                self.assertNotIn('Mistral Vibe', surface)

    def test_on_vibe_the_prompt_asks_for_the_skill_in_words_and_keeps_the_call(self):
        """Vibe reads a headless prompt as text, not as a slash command."""
        log_dir = os.path.join(self.root, 'logs')
        run_build_prompt(log_dir, 'Read', review_round='2', harness='vibe')
        call = self.read_call(log_dir)
        self.assertTrue(call.startswith('Use the Cortex skill `pr-review`: load it with the `skill` tool'))
        self.assertIn(f"\n/pr-review ci {PR_URL} --context {log_dir}/context --out {log_dir}/reviews/{REVIEW_NAME}",
                      call)
        self.assertTrue(call.rstrip('\n').endswith(' --round 2'))

    def test_on_vibe_the_surface_names_the_tools_of_vibe_and_no_subagent(self):
        _, surface = run_build_prompt(os.path.join(self.root, 'logs'), 'Read,Grep,Task,ReportFindings',
                                      'Edit,NotebookEdit,MultiEdit', harness='vibe')
        self.assertIn('- Tools: Read, Grep, Task, Edit(/', surface)
        self.assertNotIn('ReportFindings,', surface)
        self.assertNotIn('NotebookEdit', surface)
        self.assertIn('# This run uses Mistral Vibe', surface)
        self.assertIn('Write is `write_file`', surface)
        self.assertIn('Run each lens and each refutation yourself', surface)

    def test_on_vibe_the_lists_of_the_run_stay_those_of_claude_code(self):
        """run.sh of the vibe harness translates the same lists."""
        claude_dir, vibe_dir = os.path.join(self.root, 'claude'), os.path.join(self.root, 'vibe')
        cortex = os.path.join(self.root, 'cortex')
        claude, _ = run_build_prompt(claude_dir, 'Read,ReportFindings', 'Edit', cortex_path=cortex)
        vibe, _ = run_build_prompt(vibe_dir, 'Read,ReportFindings', 'Edit', cortex_path=cortex, harness='vibe')
        self.assertEqual(vibe.replace(vibe_dir, claude_dir), claude)

    def test_each_rule_of_an_old_tool_path_has_the_same_rule_on_the_command_name(self):
        for name in ('claude_code_allowed_tools', 'claude_code_disallowed_tools'):
            value = read_action_default(name)
            rules = value.split(',')
            old = re.findall(r'Bash\(tools/([a-z0-9-]+)/bin/\1([^)]*)\)', value)
            self.assertTrue(old)
            for tool, rest in old:
                with self.subTest(name=name, rule=f'{tool}{rest}'):
                    self.assertIn(f'Bash({tool}{rest})', rules)

    def test_each_rule_on_the_command_name_of_a_cortex_tool_keeps_its_rule_on_the_old_path(self):
        for name in ('claude_code_allowed_tools', 'claude_code_disallowed_tools'):
            value = read_action_default(name)
            rules = value.split(',')
            tools = set(re.findall(r'Bash\(tools/([a-z0-9-]+)/bin/\1', value))
            for rule in rules:
                match = re.match(r'Bash\(([a-z0-9-]+)([ :)].*)$', rule)
                if match and match[1] in tools:
                    with self.subTest(name=name, rule=rule):
                        self.assertIn(f'Bash(tools/{match[1]}/bin/{match[1]}{match[2]}', rules)


class PrepStepTest(unittest.TestCase):

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.cortex = os.path.join(self.root, 'cortex')
        self.checkout_root = os.path.join(self.cortex, 'sources')
        self.checkout = os.path.join(self.checkout_root, 'example')
        self.write_pr_review(self.checkout)

    def run_prep_lines(self, checkout_root):
        lines = [line.strip() for line in read_action().splitlines()]
        start = lines.index('SLUG=${PR_URL#https://github.com/}; SLUG=${SLUG%/pull/*}')
        end = lines.index('export CHECKOUT REVIEWED_SHA')
        shell = '\n'.join([f"REVIEWED_SHA={'f' * 40}", *lines[start:end + 1],
                           '''sh -c 'echo "checkout=$CHECKOUT reviewed_sha=$REVIEWED_SHA round=$REVIEW_ROUND"' '''])
        env = {name: value for name, value in os.environ.items()
               if name not in ('CHECKOUT', 'REVIEWED_SHA', 'REVIEW_ROUND') and not name.startswith('GIT_')}
        with tempfile.TemporaryDirectory() as directory:
            env.update(PATH=f"{os.path.join(self.root, 'commands')}{os.pathsep}{env['PATH']}",
                       PR_URL=PR_URL, CHECKOUT_ROOT=checkout_root, CORTEX_PATH=self.cortex,
                       GIT_CEILING_DIRECTORIES=os.path.dirname(self.cortex), GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_CONFIG_NOSYSTEM='1', GITHUB_OUTPUT=os.path.join(directory, 'output'))
            # The options of `shell: bash` on GitHub Actions.
            stdout = subprocess.run(['bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', shell], env=env,
                                    check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
            with open(env['GITHUB_OUTPUT'], encoding='utf-8') as fh:
                return stdout, fh.read()

    def write_pr_review(self, checkout):
        tool = os.path.join(self.root, 'commands', 'pr-review')
        os.makedirs(os.path.dirname(tool), exist_ok=True)
        with open(tool, 'w', encoding='utf-8') as fh:
            fh.write(f'#!/bin/sh\n[ "$*" = "trail -C {checkout} --pr 7 --next-round" ] || exit 9\necho round=4\n')
        os.chmod(tool, 0o755)

    def assert_no_trail(self, output, step_outputs, refusal):
        self.assertIn(f'::warning title=No review trail::{refusal}, so the run records no round and the trail gets '
                      'no row\n', output)
        self.assertIn(f"checkout={self.checkout} reviewed_sha={'f' * 40} round=\n", output)
        self.assertEqual(step_outputs, 'trail_checkout=\n')

    def test_the_prep_step_passes_the_checkout_and_its_reviewed_head_to_the_script(self):
        make_checkout(self.cortex)
        make_checkout(self.checkout, ORIGIN)
        output, step_outputs = self.run_prep_lines(self.checkout_root)
        self.assertIn(f"checkout={self.checkout} reviewed_sha={'f' * 40} round=4\n", output)
        self.assertEqual(step_outputs, f'trail_checkout={self.checkout}\n')
        self.assertNotIn('::warning', output)

    def test_the_prep_step_warns_when_the_trail_gives_no_round(self):
        make_checkout(self.checkout, ORIGIN)
        tool = os.path.join(self.root, 'commands', 'pr-review')
        for body, status in (('exit 3', 3), ('echo nothing', 0)):
            with self.subTest(status=status):
                with open(tool, 'w', encoding='utf-8') as fh:
                    fh.write(f'#!/bin/sh\n{body}\n')
                output, step_outputs = self.run_prep_lines(self.checkout_root)
                self.assertIn(f'::warning title=No review round::pr-review trail --next-round exited {status} and '
                              'printed no round, so the run records no round and the trail gets no row\n', output)
                self.assertIn(f"checkout={self.checkout} reviewed_sha={'f' * 40} round=\n", output)
                self.assertEqual(step_outputs, f'trail_checkout={self.checkout}\n')

    def test_the_prep_step_reads_the_trail_through_a_symlink_to_the_checkout_root(self):
        make_checkout(self.checkout, ORIGIN)
        link = os.path.join(self.root, 'link')
        os.symlink(self.checkout_root, link)
        checkout = os.path.join(link, 'example')
        self.write_pr_review(checkout)
        output, step_outputs = self.run_prep_lines(link)
        self.assertIn(f"checkout={checkout} reviewed_sha={'f' * 40} round=4\n", output)
        self.assertEqual(step_outputs, f'trail_checkout={checkout}\n')

    def test_the_prep_step_reads_the_trail_of_each_form_of_the_origin_of_the_pull_request(self):
        for origin in ('https://github.com/Jahia/example', 'https://github.com/Jahia/example/',
                       'git@github.com:Jahia/example.git', 'ssh://git@github.com/Jahia/example.git',
                       'https://github.com/jahia/EXAMPLE.git'):
            with self.subTest(origin=origin):
                shutil.rmtree(self.checkout, ignore_errors=True)
                make_checkout(self.checkout, origin)
                output, step_outputs = self.run_prep_lines(self.checkout_root)
                self.assertIn(f"checkout={self.checkout} reviewed_sha={'f' * 40} round=4\n", output)
                self.assertEqual(step_outputs, f'trail_checkout={self.checkout}\n')

    def test_the_prep_step_reads_no_trail_through_an_enclosing_repository(self):
        os.makedirs(self.checkout)
        for enclosing in (self.cortex, self.checkout_root):
            with self.subTest(enclosing=enclosing):
                make_checkout(enclosing, ORIGIN)
                output, step_outputs = self.run_prep_lines(self.checkout_root)
                self.assert_no_trail(output, step_outputs,
                                     f'the checkout {self.checkout} is no repository of its own: git reads the one '
                                     f'at {enclosing}')

    def test_the_prep_step_reads_no_trail_of_a_checkout_of_another_repository(self):
        for origin, refusal in (
                ('https://github.com/Other/example.git',
                 f'the origin of the checkout {self.checkout} is https://github.com/Other/example.git, '
                 'not the repository Jahia/example'),
                ('https://github.com/Jahia/example-other.git',
                 f'the origin of the checkout {self.checkout} is https://github.com/Jahia/example-other.git, '
                 'not the repository Jahia/example'),
                ('', f'the checkout {self.checkout} has no origin')):
            with self.subTest(origin=origin):
                shutil.rmtree(self.checkout, ignore_errors=True)
                make_checkout(self.checkout, origin)
                self.assert_no_trail(*self.run_prep_lines(self.checkout_root), refusal)

    def test_the_prep_step_reads_no_trail_of_a_checkout_that_git_cannot_read(self):
        os.makedirs(self.checkout)
        output, step_outputs = self.run_prep_lines(self.checkout_root)
        self.assert_no_trail(output, step_outputs,
                             f'git cannot read the checkout {self.checkout}: fatal: not a git repository '
                             '(or any of the parent directories): .git')
        self.assertEqual(output.count('fatal:'), 1)

    def run_prep_lines_with_git(self, script, environ=None):
        make_checkout(self.checkout, ORIGIN)
        bin_dir = write_git(self.root, script)
        with mock.patch.dict(os.environ, {'PATH': f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **(environ or {})}):
            return self.run_prep_lines(self.checkout_root)

    def test_the_prep_step_names_a_failure_of_git_with_no_error_line(self):
        for script, failure in (
                ('exit 3', 'exit code 3'),
                ('echo "warning: unable to access /etc/gitconfig: Permission denied" >&2\necho >&2\nexit 128',
                 'warning: unable to access /etc/gitconfig: Permission denied')):
            with self.subTest(script=script):
                shutil.rmtree(self.checkout, ignore_errors=True)
                self.assert_no_trail(*self.run_prep_lines_with_git(script),
                                     f'git cannot read the checkout {self.checkout}: {failure}')

    def test_the_prep_step_reads_the_error_line_of_git_in_any_locale(self):
        script = ('[ "$LC_ALL" = C ] && echo "fatal: not a git repository" >&2 '
                  '|| echo "fatal : ce n\'est pas un dépôt git" >&2\nexit 128')
        self.assert_no_trail(*self.run_prep_lines_with_git(script, {'LC_ALL': 'fr_FR.UTF-8'}),
                             f'git cannot read the checkout {self.checkout}: fatal: not a git repository')

    def test_the_prep_step_names_the_error_of_git_that_cannot_read_the_origin(self):
        script = ('[ "$3" = rev-parse ] && echo "$2" && exit 0\n'
                  '[ "$LC_ALL" = C ] && echo "fatal: bad config line 8 in file .git/config" >&2 '
                  '|| echo "fatal : ligne de configuration 8 incorrecte" >&2\nexit 128')
        self.assert_no_trail(*self.run_prep_lines_with_git(script, {'LC_ALL': 'fr_FR.UTF-8'}),
                             f'git cannot read the origin of the checkout {self.checkout}: fatal: bad config line 8 '
                             'in file .git/config')

    def test_run_prep_lines_reads_no_repository_above_the_test_or_of_the_caller(self):
        other = os.path.join(self.root, 'other')
        make_checkout(other, ORIGIN)
        os.makedirs(self.checkout)
        make_checkout(self.root, ORIGIN)
        for case, environ in (('a repository above the test', {}),
                              ('GIT_DIR of the caller', {'GIT_DIR': os.path.join(other, '.git')})):
            with self.subTest(case=case), mock.patch.dict(os.environ, environ):
                output, step_outputs = self.run_prep_lines(self.checkout_root)
                self.assertIn(f'::warning title=No review trail::git cannot read the checkout {self.checkout}: ',
                              output)
                self.assertEqual(step_outputs, 'trail_checkout=\n')

    def test_run_prep_lines_reads_no_git_config_of_the_caller(self):
        home = os.path.join(self.root, 'home')
        os.makedirs(home)
        with open(os.path.join(home, '.gitconfig'), 'w', encoding='utf-8') as fh:
            fh.write('[url "git@github.com:"]\n\tinsteadOf = https://github.com/\n')
        make_checkout(self.checkout, 'https://github.com/Other/example.git')
        with mock.patch.dict(os.environ, {'HOME': home, 'XDG_CONFIG_HOME': home}):
            output, step_outputs = self.run_prep_lines(self.checkout_root)
        self.assert_no_trail(output, step_outputs,
                             f'the origin of the checkout {self.checkout} is https://github.com/Other/example.git, '
                             'not the repository Jahia/example')

    def test_each_output_of_the_prep_step_that_a_step_reads_is_one_that_the_prep_step_writes(self):
        action = read_action()
        prep = action[action.index('      id: prep\n'):]
        prep = prep[:prep.index('\n    - name: ')]
        written = set(re.findall(r'^\s*echo "(\w+)=.*>> "\$GITHUB_OUTPUT"$', prep, re.M))
        read = set(re.findall(r'steps\.prep\.outputs\.(\w+)', action))
        self.assertIn('trail_checkout', read)
        self.assertLessEqual(read, written)

    def test_the_prep_step_warns_when_the_pre_fetch_step_made_no_checkout(self):
        output, step_outputs = self.run_prep_lines(self.checkout_root)
        self.assertIn(f'::warning title=No git reads::the pre-fetch step made no checkout at {self.checkout}\n', output)
        self.assertNotIn('No review trail', output)
        self.assertIn('checkout= ', output)
        self.assertEqual(step_outputs, 'trail_checkout=\n')

    def test_the_prep_step_with_the_pre_fetch_of_the_checkout_turned_off_prints_no_warning(self):
        output, step_outputs = self.run_prep_lines('')
        self.assertNotIn('::warning', output)
        self.assertIn('checkout= ', output)
        self.assertEqual(step_outputs, 'trail_checkout=\n')


if __name__ == '__main__':
    unittest.main()
