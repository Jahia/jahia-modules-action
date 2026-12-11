---
# Allowed version bumps: patch, minor, major
jahia-modules-action: patch
---

Fixed the integration tests so they build with Maven 3.9.16 again; Maven 3.10 broke the JSP templates of test modules. The new `mvn_maven_version` input sets another version.
