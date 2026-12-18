# Agent Studio

- Always inspect a relevant [Mobbin](https://mobbin.com/) screen before making frontend design decisions. Link the reference and explain the pattern and user task in the PR. Keep screenshots and proprietary material out of Git. If a screen is inaccessible, find an accessible reference and state any limitation.
- Use Tailwind CSS and daisyUI. Prioritize usability, keyboard operation, legibility and clear evidence over decoration. Check light and dark themes and narrow layouts.
- Before adding or upgrading any runtime, build, test or documentation dependency or GitHub Action, always verify the latest stable version in the official registry or upstream releases. Use that version unless a concrete incompatibility requires an exception. Document the evidence and reason in the PR, update the relevant lockfile and pin Actions to verified commit SHAs.
- Keep GitHub Pages guides and examples in sync with behavior. Run the checks in CONTRIBUTING.md. Use a topic branch and leave merging to the maintainer.
- Keep evaluation independent of voice transports. Never give a scenario authority to install code, select arbitrary network destinations or read credentials.
- Leave follow-up CodeRabbit requests to the maintainer. Before merge, inspect all automated reviews, changes since the last review and check runs for the current revision. Address concrete findings, verify fixes and resolve corresponding threads. Treat completed reviews without actionable feedback, including invalid or quota responses, as non-blocking. Never count a pending review as finished.
