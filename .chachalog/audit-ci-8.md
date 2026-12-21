---
# Allowed version bumps: patch, minor, major
jahia-modules-action: patch
---

Fixed the static analysis of a Yarn 4 module, which failed at the JavaScript vulnerability scan as soon as a dependency had an advisory. audit-ci 7 cannot read the audit output of Yarn 4. The action now installs audit-ci 8 and gives it its options in a config file. A module on a Node older than 22.13 keeps audit-ci 7.
