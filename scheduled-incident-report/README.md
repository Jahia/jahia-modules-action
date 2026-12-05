# scheduled-incident-report

Reports the outcome of a scheduled workflow run through
[jahia-reporter](https://github.com/Jahia/jahia-reporter)'s `github:incident` command. A
failure opens a GitHub incident issue in the calling repository and updates the incident
Google spreadsheet (`--googleUpdateState`); a success reports with `--forceSuccess`, so no
notification goes out.

It replaces the `github-incident` job that every scheduled AI-agent caller (bug scoring,
perf trend, incident triage) used to copy by hand — a copy one caller forgot entirely, so
its failures were silent. Run it from a job with `if: always()` that `needs:` the called
workflow, so it reports whatever happened.

## Which message is reported

In priority order:

1. The first non-empty line of `status_messages` — a status one of the called jobs
   reported. The report is a failure with that message.
2. Without one, a `called_result` other than `success` means the called workflow failed
   before its own status steps ran (such as on a reference that does not resolve). The
   report is a failure with
   `<incident_service>: the run failed before a job reported its status (<result>)`.
3. Otherwise the run succeeded: the report carries `success_message` (or its default) and
   `--forceSuccess`.

## Inputs

| Name | Required | Default | Description |
|---|---|---|---|
| `incident_service` | yes | — | Name of the service the incident belongs to, passed as `--incidentService` |
| `status_messages` | no | `''` | Status messages from the outputs of the called workflow, one per line, in priority order. The first non-empty line is the failure message; all lines empty means no job reported a failure |
| `called_result` | no | `success` | Result of the called or monitored job, as `needs.<job>.result` |
| `success_message` | no | `''` | Message reported on success. Empty derives `<incident_service> workflow was successful` |
| `github_token` | yes | — | Token able to open the incident issue, passed as `--githubToken` |
| `google_spreadsheet_id` | yes | — | Identifier of the incident Google spreadsheet, whose service row carries the assignee and the notification gate |
| `google_client_email` | yes | — | Client email of the Google service account |
| `google_api_key` | yes | — | Base64-encoded private key of the Google service account |
| `source_url` | no | `''` | URL the incident links as its source. Empty derives the URL of the current run |

jahia-reporter exits 0 with no report when the spreadsheet id or the token is empty — the silent gap this action exists to close — so the action fails the job loudly on an empty `github_token` or `google_spreadsheet_id` instead of letting a missing secret end in silence.

## Example

```yaml
jobs:
  score:
    uses: Jahia/jahia-modules-action/.github/workflows/reusable-ai-bug-scoring.yml@v2
    secrets: inherit

  github-incident:
    runs-on: ubuntu-latest
    needs: score
    if: always()
    steps:
      - uses: Jahia/jahia-modules-action/scheduled-incident-report@v2
        with:
          incident_service: ai-bug-scoring
          status_messages: |
            ${{ needs.score.outputs.select_status }}
            ${{ needs.score.outputs.score_status }}
          called_result: ${{ needs.score.result }}
          github_token: ${{ secrets.GH_ISSUES_PRS_CHORES }}
          google_spreadsheet_id: ${{ secrets.INCIDENT_GOOGLE_SPREADSHEET_ID }}
          google_client_email: ${{ secrets.INCIDENT_GOOGLE_CLIENT_EMAIL }}
          google_api_key: ${{ secrets.INCIDENT_GOOGLE_PRIVATE_KEY_BASE64 }}
```

A workflow with a single status output passes it as the only line of `status_messages`.
