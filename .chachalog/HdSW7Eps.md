---
# Allowed version bumps: patch, minor, major
jahia-modules-action: minor
---

Routed the AI review and TL;DR requests through the jahia-ai triage in repositories that enable dispatch, so each starts on a right-sized runner. The triage now screens every request and refuses one that directs harm, such as exposing secrets, before any agent starts, and each triage run keeps the full transcript of its reasoning in the workflow logs.
