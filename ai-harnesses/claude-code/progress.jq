# One job-log line per event of a Claude Code stream-json: what the agent says, each tool it
# reaches for, and the closing result. Tool results are never printed.
fromjson? |
if .type == "assistant" then
  .message.content[]? |
  if .type == "tool_use" then "[agent] → \(.name) \(.input | tojson | .[0:160])"
  elif .type == "text" then (.text | split("\n") | map(select(length > 0)) | .[]? | "[agent] \(.[0:300])")
  else empty end
elif .type == "result" then
  "[agent] done: \(.subtype // "result"), \(.num_turns // "?") turns in \(((.duration_ms // 0) / 60000 * 10 | floor) / 10)m"
else empty end
