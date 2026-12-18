# Contributing to Agent Studio

Write an original example with fictional data. Keep provider keys, private configurations, real calls, screenshots of customer systems and personal transcripts outside this repository. Never use production services for CI.

1. Use a topic branch. Include a test that fails before a bug fix or demonstrates a new behavior.
2. Update affected guides and examples in the same pull request. Explain why if the change has no user impact.
3. Run `npm ci` and `npm run check` in `docs/`. Test navigation, keyboard focus and search with `npm run preview` after building.
4. Include expected output, prerequisites, limitations and recovery steps. Link guides from the sidebar and related tasks. Prefer stable URLs. Review generated pages alongside their source.
5. Verify from a clean checkout. For a provider integration distinguish fixture coverage from a live test and name the versions verified. Publish no private evidence.

Maintainers review external workflows before authorizing them. Only trusted changes on main may deploy documentation. Before a release, test both the quickstart and upgrade using the published guides and retain the previous supported documentation. A broken essential guide or failed deployment blocks release.
