"""Build the call of the Cortex skill pr-review, in its ci mode, for ONE pull request.

Usage: build-prompt.py <log-dir>, with the environment that the prep step of action.yml sets.

It writes review.prompt.md (the call), review.system.md (the tool surface), allowed-tools.txt
and disallowed-tools.txt in <log-dir>, then prints the PR key (owner-repo-number), which names
the files of the run. README.md states the variables it reads, the call, and each permission rule
that it adds.
"""
import os
import re
import shlex
import subprocess
import sys

# The commands that `.claude/agents/review-inspector.md` of Cortex runs in the checkout.
GIT_READS = ('diff', 'log', 'show', 'grep', 'blame')
# Claude Code reads this run of backslashes in a rule as a single backslash of the command.
BACKSLASH = '\\' * 4
GIT_FENCES = ('*--output*', 'grep *O*', 'grep *--op*', "*'*", '*"*', f'*{BACKSLASH}*', '*$*', '*`*', '*{*')
# The characters of a checkout path that the git rules accept: none of them needs a quote or a backslash.
TYPABLE_PATH = re.compile(r'[A-Za-z0-9._/@+-]+')
# A deny rule such as `git -C * push *` refuses a `git -C` read that has the word `push` as an argument.
GIT_WRITE_RULE = re.compile(r'Bash\(git -C \* ([^\s*)]+)(?: \*)?\)')
# Claude Code reads a rule that mixes a `*` with the trailing `:*` as a prefix that matches nothing.
DEAD_RULE = re.compile(r'Bash\(([^)]*\*[^)]*):\*\)')

log_dir = os.path.realpath(sys.argv[1])
pr_url = os.environ['PR_URL']
cortex_path = os.path.realpath(os.environ['CORTEX_PATH'])
# The deny rule of the cortex checkout would cover the log directory, and refuse every write
# of the agent.
if os.path.commonpath([log_dir, cortex_path]) == cortex_path:
    sys.exit(f'The log directory {log_dir} is inside the cortex checkout {cortex_path}')

match = re.search(r'([^/]+)/([^/]+)/pull/(\d+)$', pr_url)
if not match:
    sys.exit(f'Unrecognized pull request URL: {pr_url}')
key = '-'.join(match.groups())

reviews_dir = os.path.join(log_dir, 'reviews')
os.makedirs(reviews_dir, exist_ok=True)
review_file = os.path.join(reviews_dir, f'pr-{key}.review.json')
# Everything the agent gathers from resources it uses lands here (uploaded as the artifact).
collect_dir = os.path.join(log_dir, 'collected')
os.makedirs(collect_dir, exist_ok=True)
# Written by prefetch-context.py before this script runs.
context_dir = os.path.join(log_dir, 'context')

# shlex.quote: the marker is an HTML comment and the agent label holds spaces, so each
# value is quoted for the skill to read it as one argument.
CALL = ' '.join(['/pr-review', 'ci', shlex.quote(pr_url)] + [
    f'{flag} {shlex.quote(value)}' for flag, value in (
        ('--context', context_dir),
        ('--out', review_file),
        ('--marker', os.environ['MARKER']),
        ('--run-url', os.environ.get('RUN_URL', '')),
        ('--agent', os.environ.get('AGENT', 'Claude Code')),
        ('--collect', collect_dir),
    )])
if os.environ.get('REVIEW_ROUND'):
    CALL += f" --round {shlex.quote(os.environ['REVIEW_ROUND'])}"
# The harness that ai-agent-setup installed in the job; a job that predates the switch sets none.
harness = os.environ.get('AGENT_HARNESS') or 'claude-code'
# The tools of Claude Code that Vibe lacks: tool-policy.sh leaves their rules out, so the surface does too.
VIBE_LACKS = {'ReportFindings', 'NotebookEdit', 'MultiEdit'}


def split_tools(value):
    # A `Bash(...)` entry may hold a comma, so the split tracks the depth of the parentheses.
    entries, depth, current = [], 0, ''
    for char in value:
        if char == ',' and depth == 0:
            entries.append(current.strip())
            current = ''
            continue
        depth += (char == '(') - (char == ')')
        current += char
    entries.append(current.strip())

    plain, shell = [], []
    for entry in (e for e in entries if e):
        if DEAD_RULE.fullmatch(entry):
            continue
        match = re.fullmatch(r'Bash\((.*)\)', entry)
        if match:
            # `git log:*` and `git log *` are a prefix, which the prompt marks with ` …`;
            # `git branch -a` is the whole command.
            rule = match.group(1).strip()
            shell.append(f'{rule[:-2].rstrip()} …' if rule.endswith((':*', ' *')) else rule)
        else:
            plain.append(entry)
    return plain, shell


def find_checkout_refusal(path: str, reviewed_sha: str) -> str:
    if not reviewed_sha:
        return 'the pre-fetch step read no reviewed head'
    try:
        result = subprocess.run(['git', '-C', path, 'rev-parse', '--show-toplevel', '--verify', 'HEAD'],
                                capture_output=True, text=True, errors='replace', env={**os.environ, 'LC_ALL': 'C'})
    except OSError as error:
        return f'git cannot read the head of the checkout {path}: {error}'
    if result.returncode:
        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        errors = [line for line in lines if line.startswith(('fatal:', 'error:'))]
        error = (errors or lines or [f'exit code {result.returncode}'])[-1]
        return f'git cannot read the head of the checkout {path}: {error}'
    top, _, head = result.stdout.rstrip('\n').rpartition('\n')
    try:
        own_repository = os.path.samefile(top, path)
    except OSError as error:
        return f'the script cannot compare the checkout {path} with the toplevel that git printed: {error}'
    # git searches the parent directories, so a plain directory gives the head of an enclosing repository.
    if not own_repository:
        return f'the checkout {path} is no repository of its own: git reads the one at {top}'
    if head != reviewed_sha:
        return f'the checkout {path} is at {head}, not at the reviewed head {reviewed_sha}'
    return ''


# The checkout path as the README of the context names it, which is the text the agent types.
checkout = os.environ.get('CHECKOUT', '')
checkout_refusal = find_checkout_refusal(checkout, os.environ.get('REVIEWED_SHA', '')) if checkout else ''
typable = TYPABLE_PATH.fullmatch(checkout) is not None
if checkout_refusal:
    print(f'::warning title=No git reads::{checkout_refusal}', file=sys.stderr)
elif checkout and not typable:
    print(f'::warning title=No git reads::the agent cannot type the checkout path {checkout}', file=sys.stderr)
allow_git_reads = bool(checkout) and typable and not checkout_refusal
# A literal path, because a `*` before the subcommand matches a global option that runs a program.
git_allowed = [f'Bash(git -C {checkout} {verb}:*)' for verb in GIT_READS] if allow_git_reads else []
git_denied = [f'Bash(git -C {checkout} {fence})' for fence in GIT_FENCES] if allow_git_reads else []

# `/` and an absolute path give the `//<path>` form, which Claude Code reads from the filesystem root.
allowed_tools = ','.join(filter(None, [
    os.environ.get('ALLOWED_TOOLS', ''),
    f'Edit(/{reviews_dir}/**)',
    f'Edit(/{collect_dir}/**)',
    f'Bash(python3 -m json.tool {review_file})',
    *git_allowed,
]))
allowed_plain, allowed_shell = split_tools(allowed_tools)
# An absolute path, because Claude Code 2.1.325 matches `Edit(./**)` in an --add-dir directory too.
disallowed_tools = ','.join(filter(None, [
    os.environ.get('DISALLOWED_TOOLS', ''),
    f'Edit(/{cortex_path}/**)',
    *git_denied,
]))
denied_plain, denied_shell = split_tools(disallowed_tools)
if harness == 'vibe':
    allowed_plain = [tool for tool in allowed_plain if tool not in VIBE_LACKS]
    denied_plain = [tool for tool in denied_plain if tool not in VIBE_LACKS]
denied_shell = [command.replace(BACKSLASH, '\\') for command in denied_shell]
write_rule_words = list(dict.fromkeys(GIT_WRITE_RULE.findall(disallowed_tools)))
for prefix in DEAD_RULE.findall(allowed_tools):
    print(f'::warning title=Dead permission rule::Bash({prefix}:*) matches no command. '
          'Write its prefix with no *, because a * in an allow rule admits any word in its place.', file=sys.stderr)
for prefix in DEAD_RULE.findall(disallowed_tools):
    print(f'::warning title=Dead permission rule::Bash({prefix}:*) matches no command. '
          f'Write Bash({prefix} *) and Bash({prefix}) instead.', file=sys.stderr)


def bullets(commands):
    """One shell command per line, so a long list stays readable in the log."""
    return [f'  - `{command}`' for command in commands]


surface = [
    '# The tool surface of this CI run',
    '',
    'You run under an allowlist. A refusal is FINAL: it does not mean the tool is missing,',
    'and there is no way around it — a denied call means "use another route from this list".',
    'Never spend turns probing the permission surface; it is stated here in full.',
    '',
    '**You may use:**',
    '',
]
if allowed_plain:
    surface.append(f"- Tools: {', '.join(allowed_plain)}.")
surface += ['- These shell commands, and NOTHING else. An entry that ends on `…` is a command',
            '  prefix, and any arguments are allowed after it. An entry with no `…` is the whole',
            '  command:']
surface += bullets(allowed_shell)
surface += [
    '- A pipeline or a `;`-chain runs only when EVERY command in it is allowed:',
    '  `gh pr diff … | head -200` works, `… | jq …` and `… | python3 -c …` do not.',
    '',
    '**Denied — never retry these, in any spelling:**',
    '',
]
if denied_plain:
    surface.append(f"- Tools: {', '.join(denied_plain)}.")
surface.append('- These shell commands:')
surface += bullets(denied_shell)
surface += [
    '',
    'Four consequences of working from inside the cortex harness. On these four points THIS',
    'section wins — it is what the CLI enforces:',
    '',
    f'- Every file you write goes under `{reviews_dir}`, the directory of the review file, or',
    f'  under `{collect_dir}`, the `--collect` directory, where a scratch file goes too. A write',
    '  anywhere else is refused, through Write and through a shell redirection alike. Write each',
    '  file with the Write tool: an `Edit(…)` path rule of the allow list admits Write under its',
    '  path, and the Edit tool itself is denied, so a fix of the review file writes the whole',
    '  file again.',
    '  `python3 -m json.tool` runs on the review file, in the one form that the list names.',
    '- A cortex tool runs by its command name, such as `pr-review` or `gh-wrapper`, never by a',
    '  path. The list also names its old path, `tools/<tool>/bin/<tool>`, which a cortex skill may name.',
    '- cortex routes every `gh` write through `gh-wrapper`. You make no',
    '  write, and the list above carries the reads under both gh spellings, so either route',
    '  works. Use the one the list names; never retry a denied call through the other.',
    '- cortex denies `cd`, and it is not on the list above, so a directory is reached by',
    '  naming it: Read, Grep and Glob all take an absolute path.',
]
if allow_git_reads:
    surface += [
        f'  `git` runs in the pre-fetched checkout only as `git -C {checkout}`, with the path',
        '  written exactly so, followed by `diff`, `log`, `show`, `grep` or `blame`. Such a',
        '  command holds no quote, backslash, `$`, backtick or brace, and a `git grep` holds no',
        '  uppercase `O`, so search the files with Grep.',
    ]
    if write_rule_words:
        surface += [
            '  The deny list can also refuse a `git -C` read that has one of these words as an argument,',
            f"  so search such a word with Grep: {', '.join(f'`{word}`' for word in write_rule_words)}.",
        ]
    surface += [
        '  The clone is blobless, so `blame`, `log -p` and a `show` of an older commit fetch each',
        '  older file from GitHub, one by one: read `diff.patch` first.',
    ]
elif checkout_refusal:
    surface += [
        f'  `git` reads no pull request: the run cannot show that the checkout at `{checkout}`',
        '  is at the reviewed head, so review none of its files. Read the change and its history',
        '  from `diff.patch` and `pr.json` instead.',
    ]
elif checkout:
    surface += [
        f'  `git` cannot run in the checkout at `{checkout}`, because no command of the list',
        '  can carry its path. Read, Grep and Glob open its files, at the reviewed head. Read the',
        '  history from `diff.patch` and `pr.json`.',
    ]
else:
    surface += [
        '  `git` reads no pull request: this run has no checkout of it. Read the history from',
        '  `diff.patch` and `pr.json` instead.',
    ]

prompt = CALL
if harness == 'vibe':
    # Temporary: remove or refactor once cortex supports several harnesses (multi-harness support in cortex).
    # Vibe reads the prompt of a headless run as plain text, not as a slash command, and the
    # subagents and tool names of the skill are those of Claude Code.
    prompt = '\n'.join([
        'Use the Cortex skill `pr-review`: load it with the `skill` tool, then run its `ci` mode, which',
        'its `references/ci.md` states, with the arguments of this call:',
        '',
        CALL,
    ])
    surface += [
        '',
        '# This run uses Mistral Vibe',
        '',
        'The rules above are written in the syntax of Claude Code, and the run translates them for Vibe.',
        'Where the skill or this section names a tool of Claude Code, use the tool of Vibe:',
        '',
        '- Read is `read_file`, Grep and Glob are `grep`, Write is `write_file`, Skill is `skill`,',
        '  TodoWrite is `todo`, and a shell command runs with `bash`.',
        '- No subagent of Cortex exists here: `review-brief-writer`, `review-inspector`, `review-refuter`',
        '  and `review-rereviewer` are agents of Claude Code, and the `task` tool of Vibe starts only its',
        '  `explore` agent. Run each lens and each refutation yourself, in this session, one after the',
        '  other, with the inputs that the skill gives the subagent, and write the output that it asks of',
        '  the subagent. Where a step names the model of a subagent, name the model of this session.',
        '- No `ReportFindings` tool exists here: the findings go to the files that the steps name.',
    ]

os.makedirs(log_dir, exist_ok=True)
with open(os.path.join(log_dir, 'review.prompt.md'), 'w', encoding='utf-8') as fh:
    fh.write(prompt + '\n')
with open(os.path.join(log_dir, 'review.system.md'), 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(surface) + '\n')
with open(os.path.join(log_dir, 'allowed-tools.txt'), 'w', encoding='utf-8') as fh:
    fh.write(allowed_tools + '\n')
with open(os.path.join(log_dir, 'disallowed-tools.txt'), 'w', encoding='utf-8') as fh:
    fh.write(disallowed_tools + '\n')

print(key)
