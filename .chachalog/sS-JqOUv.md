---
# Allowed version bumps: patch, minor, major
jahia-modules-action: patch
---

Fixed the AI PR review so it no longer reads its round and posts its trail row from the Cortex repository when the checkout of the pull request is a plain directory. The run now prints a `No review trail` warning and skips the trail.
