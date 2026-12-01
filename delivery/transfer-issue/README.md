# Transfer issue

This action transfers an issue to another repository of the same organization when a label
matches. It is a TypeScript re-implementation of
[lando/transfer-issue-action](https://github.com/lando/transfer-issue-action) (MIT license). The
original action runs in Docker, and GitHub builds its image on every run, which costs about 8
seconds. This action runs on Node 20 from a prebuilt `dist/index.js`, so no build runs.

## Usage

```yaml
- name: Transfer issue labeled jahia-only to jahia-private
  id: transfer-issue
  uses: jahia/jahia-modules-action/delivery/transfer-issue@v2
  with:
    token: ${{ secrets.GH_ISSUES_PRS_CHORES }}
    router: jahia-only:jahia-private
```

Run the action on an `issues` event. When the event carries no issue, the action writes a notice
and stops without an error. The same applies when the label of the event does not match the router.

## Inputs

| Input | Required | Default | Description |
| -- | -- | -- | -- |
| `token` | yes | | A token that can write issues in the source and destination repositories. |
| `router` | yes | | The route, written `LABEL:REPOSITORY`. |
| `create_stub` | no | `false` | Set `true` to create a stub issue in the source repository. |
| `apply_label` | no | `false` | A label for the transferred issue, written `LABEL` or `LABEL:HEXCOLOR`. |

The stub issue keeps the title and the body of the transferred issue. The action comments on the
stub issue with a link to the new location, then closes and locks the stub issue.

When `apply_label` names a label that the destination repository does not have, the action creates
the label first. The color defaults to `e327ae`.

## Outputs

| Output | Description |
| -- | -- |
| `destination_repo` | The name of the destination repository. |
| `new_issue_number` | The number of the transferred issue. |
| `new_issue_url` | The URL of the transferred issue. |
| `stub_issue_number` | The number of the stub issue, when `create_stub` is `true`. |

## Differences from the original action

- The action applies `apply_label` with the "add labels" endpoint, so the labels that survive the
  transfer stay. The original action replaced every label on the transferred issue.
- The `debug` and `test` inputs were removed. Set the `ACTIONS_STEP_DEBUG` secret to `true` to see
  the debug log.
- A bare `REPOSITORY` router keeps the behavior of the original action: the trigger label and the
  repository share the name.

## Development

```bash
npm install
npm run all   # compiles, runs the tests, bundles dist/index.js
```

The `dist/` folder is committed, because the workflow runs `dist/index.js` without a build step.
Commit the result of `npm run all` with every change under `src/`.
