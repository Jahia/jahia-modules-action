# One job-log line per event of a Vibe streaming output. Its schema is Vibe's own, so the filter
# prints the event type and whatever short text field the event carries.
fromjson? | select(type == "object") |
"[agent] \(.type // "event"): \((.text // .content // .tool // .name // "") | tostring | .[0:200])"
