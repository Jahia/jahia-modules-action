---
# Allowed version bumps: patch, minor, major
jahia-modules-action: minor
---

The AI issue agent can now drive a Cypress run to its end. It may run `npm`, `rm`, `sed`, `sleep`, `free`, `which` and `google-chrome --version`. On Vibe, it may also search a folder with `grep -r` or the Grep tool, and use `/tmp`, `~/.cache` and the workspace. Reading the environment (`env`, `printenv`) and `sudo` stay refused.
