# Static Analysis

Lints the JavaScript of a module and of its tests, and runs `audit-ci` on both. On a pull request event, the action can also check the changes of the pull request. Each of these checks is off by default, and its input turns it on:

- `skip_lint_java: false` lints the Java lines that the pull request adds.
- `skip_added_libraries: false` fails the pull request when it adds a JAR, a minified JavaScript file or a file under a `vendor/` folder.

## Usage

The `Reusable Workflow (On Code Change)` workflow runs the action, so a repository that calls that workflow needs nothing else. Its inputs `static_analysis_skip_lint_java`, `static_analysis_skip_added_libraries` and `static_analysis_tests_path` pass `skip_lint_java`, `skip_added_libraries` and `tests_path` to the action. To call the action from another workflow, check the module out first:

```yaml
    steps:
      - uses: actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd #v6.0.2
      - uses: jahia/jahia-modules-action/static-analysis@v2
```

Each step has an input that skips it:

| Input | Default | Step that the input skips |
| -- | -- | -- |
| `skip_lint_modules` | `false` | The lint of the JavaScript of the module |
| `skip_lint_tests` | `false` | The lint of the JavaScript of the tests |
| `skip_vulns_modules` | `false` | `audit-ci` on the module |
| `skip_vulns_tests` | `true` | `audit-ci` on the tests |
| `skip_lint_java` | `true` | The lint of the Java lines that a pull request adds |
| `skip_added_libraries` | `true` | The check of the libraries that a pull request adds |

## The audit of the dependencies

The audit of the module and the audit of the tests each run `audit-ci`. `skip_vulns_modules` skips the first, and `skip_vulns_tests` skips the second. `auditci_level` sets the level of the audit of the module, and `auditci_level_tests` sets the level of the audit of the tests. Each audit fails on an advisory of its level or higher. The audit of the module skips the development dependencies.

`audit-ci` 8 reads the audit output of Yarn 4, and it needs Node 22.13 or newer. The action installs `audit-ci` 8 on such a Node, and `audit-ci` 7 on an older Node with a warning. Version 7 cannot read the audit output of Yarn 4, so a Yarn 4 module needs Node 22.13 or newer. A module with a `mise.toml` declares its Node there. A module with no `mise.toml` sets `node_version`, or `static_analysis_node_version` in the reusable workflow, whose default is 18.

## The checks of a pull request

The two checks read the history of the pull request, so they run on a `pull_request` event only. The action checks that history out into `.static-analysis`, without the file contents, and its last step removes that directory. A check reads the changes between the merge base and the head of the pull request. A change on the base branch therefore never fails the pull request.

The lint of the Java lines runs after a refused library too, so one run reports the failures of both checks.

### The lint of the Java lines

The step runs PMD and Checkstyle on the Java files that the pull request adds or changes. The step reports a violation only on a line that the pull request adds. Code that the pull request keeps from its base never fails the step. The rules are these:

| Tool | Rule | What the rule finds |
| -- | -- | -- |
| PMD | [`CloseResource`](https://docs.pmd-code.org/latest/pmd_rules_java_errorprone.html#closeresource) | A stream, a reader or a connection that the code does not close |
| PMD | [`UseTryWithResources`](https://docs.pmd-code.org/latest/pmd_rules_java_bestpractices.html#usetrywithresources) | A resource that a `finally` block closes, where a `try`-with-resources block can close it |
| PMD | [`UnnecessaryFullyQualifiedName`](https://docs.pmd-code.org/latest/pmd_rules_java_codestyle.html#unnecessaryfullyqualifiedname) | A fully qualified name for a type that the file can name short |
| Checkstyle | [`AvoidEscapedUnicodeCharacters`](https://checkstyle.org/checks/misc/avoidescapedunicodecharacters.html) | A `\uXXXX` escape in a string or a character literal |

[`java-lint/pmd-ruleset.xml`](java-lint/pmd-ruleset.xml) and [`java-lint/checkstyle.xml`](java-lint/checkstyle.xml) hold the configuration. PMD reads the source files only, without the classpath of the module, so `CloseResource` finds a resource whose type the JDK declares. `CloseResource` checks a `java.io.Closeable` and the JDBC types `Connection`, `Statement` and `ResultSet`. Its default type, `AutoCloseable`, also covers an `ExecutorService` since Java 19, and a module shuts an executor down instead of closing it. A call to `closeQuietly` counts as a close, written `IOUtils.closeQuietly`, with its fully qualified name or through a static import.

A file that PMD or Checkstyle cannot parse fails the step, because the rules of that tool did not check the file.

The step runs on Java 21, which `actions/setup-java` installs, because Checkstyle 14 needs it. It downloads the jars of [`java-lint/tools.txt`](java-lint/tools.txt) from Maven Central and from the release page of Checkstyle, and it checks the SHA-256 of each jar. A pull request that changes no Java file installs nothing.

### The libraries that a pull request adds

The step fails when the pull request adds one of these files, by a new file, a copy or a rename:

- a `.jar` file;
- a `.min.js` file;
- a file under a `vendor/` folder.

A module declares a library as a dependency of its build. The step skips the folder of `tests_path` and each `src/test/` folder. A JAR in a test folder is a test fixture, such as a module that an end-to-end test deploys.

## Tests

[`tests/test-checks.sh`](tests/test-checks.sh) builds pull requests in a scratch repository and runs both checks on these pull requests. The `Test static-analysis` workflow runs the script on each pull request that changes the action. To run the script locally, put Java 21 on the `PATH` and run `bash static-analysis/tests/test-checks.sh`.
