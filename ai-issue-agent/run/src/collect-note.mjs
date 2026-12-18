// The part of the prompt that tells the agent how to show its captures in the task comment, and
// where a collected file is readable once the run ends, so a person never opens the artifacts.
// The caller uploads the logs directory itself to the Jahia QA server, under the folder that
// jahia_artifacts_url names, so a file keeps its path below issue-agent-logs/.
export function collectNote(artifactsUrl) {
  const intro =
    'When the request asks for screenshots, videos or other evidence, show it in the task comment, ' +
    'as the Evidence section of the task comment layout states: show three captures at most, ' +
    'one if it says it all, attached to the task comment as soon as you have them with ' +
    '`--attach <file>` on the `jahia-issue-agent` command that writes it, and link any other ' +
    'relevant capture in a collapsed section.'
  if (!artifactsUrl) {
    return `${intro} No address publishes the other files: name each one by its path under \`collected/\`.`
  }
  const base = `${artifactsUrl.replace(/\/*$/, '/')}issue-agent-logs/collected/`
  return (
    `${intro} Once the run ends, the file \`collected/<path>\` is readable at \`${base}<path>\`, ` +
    'on the Jahia VPN: link each other capture by that address. GitHub cannot show an image from ' +
    'that address, so write a link with its description, never an image tag.'
  )
}
