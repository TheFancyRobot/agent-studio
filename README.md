# Agent Studio

A local-first workspace for testing voice agents where they already run. Drive a conversation, check what happened and trace a regression to the change that introduced it.

**Development preview.** The first application build is in progress. No distribution is published. See [the documentation](https://thefancyrobot.github.io/agent-studio/) for the current scope and test design.

## Contributing

Use a Git client that supports SHA-256 repositories. Open a pull request against `main`. Read [the contribution guide](CONTRIBUTING.md) and [security policy](SECURITY.md) first.

To preview the guides with Node 24 and Python 3.11 or later:

```sh
cd docs
npm ci
npm run check
npm run dev
```

Open the project path printed by Astro. The production build includes search and uses `/agent-studio/` as its base path.
