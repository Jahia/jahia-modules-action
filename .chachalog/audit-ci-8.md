---
# Allowed version bumps: patch, minor, major
jahia-modules-action: patch
---

Fixed the static analysis of a Yarn 4 module, which failed as soon as a dependency had an advisory. The module needs Node 22.13 or newer.
