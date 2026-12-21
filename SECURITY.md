# Security policy

Agent Studio is in development. Please [report a vulnerability privately](https://github.com/TheFancyRobot/agent-studio/security/advisories/new) with the affected revision, expected behavior and a minimal reproduction using fictional data. Do not include credentials or private call evidence.

Revoke any exposed credentials at the provider immediately. Removing a file from a branch does not undo an earlier disclosure.

Read the [local threat model](docs/src/content/docs/reference/threat-model.md) for data flows, client authority, residual risks and the tests covering each boundary.

## Workspace evidence

New histories and saved calls use authenticated SQLCipher storage with ML-KEM-1024 key establishment. Saved Vapi and Retell credentials and [hosted inference keys](docs/src/content/docs/guides/inference-keys.md) share this database. A terminal passphrase protects the private seed by default. Existing plaintext workspaces require migration or [explicit consent to plaintext credentials](docs/src/content/docs/guides/encryption.md#plaintext-labs). Anyone with those files can read and use those keys. The running service trusts all local clients. Protect backups and revoke old provider keys when replacing or removing a stored credential. Limit the MCP process environment to accounts that it may import. Keep private keys separate from database backups. Treat the running loopback service, local plugins and downloaded evidence as sensitive. See [key recovery, migration and limitations](docs/src/content/docs/guides/encryption.md).

## Maintainers

- Review changes to workflows, dependencies, installation hooks, generated assets and plugin loading before running code from contributors. Use isolated, disposable runners without user secrets.
- Keep the default Actions token read-only. Grant publishing rights only to the Pages deployment job. Keep the Pages environment limited to main. Never run a contributor checkout in privileged event workflows.
- Keep third-party code out of the process unless you trust its publisher. Do not approve a plugin based only on a scenario file.
- Check branch rules and installed apps periodically. Require passing checks on main, block force pushes and deletion, and keep the approval count at zero while this project has a single maintainer. Revisit this setting before granting anyone else write access.

## Automated review before merge

CodeRabbit automatically reviews a PR when it opens for review. Drafts wait until marked ready. Later pushes skip automatic review. To request another pass, the maintainer or an explicitly authorized delegate can comment `@coderabbitai review` on the PR for changes since the last review or `@coderabbitai full review` for the entire PR.

The main ruleset requires application checks, documentation checks and the CodeRabbit check from its installed GitHub App. All review threads must be resolved. Inspect changes since the last review and any earlier unresolved findings before merging. Assess bot reports in review summaries and top-level comments too. GitHub cannot enforce resolution of findings posted only in those summaries. Verify fixes and close resolved threads. Document why a finding does not apply if you disagree.

Every PR needs a thorough review by a separate subagent, including documentation and minor fixes. Have the reviewer check all follow-up changes. Record the reviewed commit, findings, fixes and remaining gaps in the PR description. When skipping CodeRabbit, use `gpt-6.2-sol` for the independent review.

A skipped review or completed quota error gives no assurance about the code. For delegated roadmap PRs, retry CodeRabbit after a timeout or rate limit resets and wait for that review unless the maintainer explicitly waives it. For a delegated minor bug fix, skip that retry, review the fix yourself as well and run regression tests. Other completed quota errors without actionable feedback need no retry. A pending or missing required check still blocks merging. If the check disappears, verify the app installation and request a rerun before merging. See [CodeRabbit check behavior](https://docs.coderabbit.ai/pr-reviews/status-check). Review default branch permissions when adding maintainers or changing review providers.
