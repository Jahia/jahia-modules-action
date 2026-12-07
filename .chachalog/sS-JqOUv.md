---
# Allowed version bumps: patch, minor, major
jahia-modules-action: patch
---

Fixed the AI PR review so it reads its round and posts its trail row only from the repository of the pull request. When the checkout is a plain directory or holds another repository, the run now prints a `No review trail` warning and skips the trail.
