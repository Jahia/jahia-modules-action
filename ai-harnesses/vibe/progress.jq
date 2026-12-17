# One job-log line per entry of a Vibe streaming output, read with jq -Rr. An entry is a message,
# a reasoning, an effect (a tool call) or a callback (an approval Vibe asked for, which a
# headless run denies). Tool results are never printed.
def short: tostring | gsub("\\s+"; " ") | .[0:200];
def summary: (.detail.display.summary // .detail.effect.display.summary // .title // "") | short;
fromjson? | select(type == "object") |
if .type == "message" then
  select(.role == "assistant") | ([.content[]? | select(.type == "text") | .text] | join(" ")) |
  select(length > 0) | "[agent] say: \(short)"
elif .type == "reasoning" then
  select(.generationStatus == "completed") | (.text // "") | select(length > 0) | "[agent] think: \(short)"
elif .type == "effect" then
  select(.state.status? != null and .state.status != "running") |
  "[agent] tool \(.state.status): \(summary)"
elif .type == "callback" then
  "[agent] approval \(.state.output.decision.type? // .state.status? // "asked"): \(summary)"
else
  "[agent] \(.type // "event")"
end
