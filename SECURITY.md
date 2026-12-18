# Security policy

Agent Studio is in development. Please [report a vulnerability privately](https://github.com/TheFancyRobot/agent-studio/security/advisories/new) with the affected revision, expected behavior and a minimal reproduction using fictional data. Do not include credentials or private call evidence.

Revoke any exposed credentials at the provider immediately. Removing a file from a branch does not undo an earlier disclosure.

## Maintainers

- Review changes to workflows, dependencies, installation hooks, generated assets and plugin loading before running code from contributors. Use isolated, disposable runners without user secrets.
- Keep the default Actions token read-only. Grant publishing rights only to the Pages deployment job. Keep the Pages environment limited to main. Never run a contributor checkout in privileged event workflows.
- Keep third-party code out of the process unless you trust its publisher. Do not approve a plugin based only on a scenario file.
- Check branch rules and installed apps periodically. Require passing checks on main, block force pushes and deletion, and keep the approval count at zero while this project has a single maintainer. Revisit this setting before granting anyone else write access.
