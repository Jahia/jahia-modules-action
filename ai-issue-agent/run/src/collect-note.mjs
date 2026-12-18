// The part of the prompt that tells the agent where a collected file is readable once the run
// ends, so its task comment links each capture instead of sending a person into the artifacts.
// The caller uploads the logs directory itself to the Jahia QA server, under the folder that
// jahia_artifacts_url names, so a file keeps its path below issue-agent-logs/.
export function collectNote(artifactsUrl) {
  const intro =
    'When the request asks for screenshots, videos or other evidence, your task comment must let a ' +
    'person see the result without opening the artifacts. Put the most relevant capture first, then ' +
    'one bullet for each other capture, with what it shows: the step, the variant and the state.'
  if (!artifactsUrl) {
    return `${intro} No address publishes these files: name each one by its path under \`collected/\`.`
  }
  const base = `${artifactsUrl.replace(/\/*$/, '/')}issue-agent-logs/collected/`
  return (
    `${intro} Once the run ends, the file \`collected/<path>\` is readable at \`${base}<path>\`, ` +
    'on the Jahia VPN: link each capture by that address. GitHub shows no image of that address ' +
    'inline, so write a link with its description, never an image tag.'
  )
}
