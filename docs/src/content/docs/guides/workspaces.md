---
title: Work with Git repositories
description: Create or open a checkout, run separate Studio services and reconnect private history.
sidebar:
  order: 1
---

A Git workspace pairs a local checkout with private storage on this machine. Commit your test definitions. Keep credentials, run history and recordings in the private store. Reviewing and sharing the repository does not share your evidence.

## Create or open a checkout

Install [Studio and Git](/agent-studio/guides/quickstart/). From the Studio source directory, create a sibling repository and open it.

```sh
.venv/bin/ags init ../customer-service
.venv/bin/ags open ../customer-service
```

Choose a passphrase in the terminal. Open the printed loopback URL. A new repository starts empty unless you add `--examples` to `init`. No commit, push or provider call is part of initialization. Review the files before committing them.

- For a trusted checkout with `studio.yaml`, skip initialization. Open the checkout root. A fresh clone gets its own private history.
- For a trusted Git repository without a Studio definition, `init` adds the definition and missing ignore rules. It refuses to overwrite a definition or history. Review the resulting Git diff.
- For an existing non-Git workspace, use `serve` as before. Studio keeps the existing evidence in place. Use `init --legacy` only when creating a separate non-Git project for an older installation.
- For a directory that already contains files but no Git repository, use your Git client to review and initialize it yourself. Studio creates Git repositories only in empty directories outside other checkouts. New workspaces must open at the checkout root. A nested legacy project with untracked history can still open in place.

Review both the repository and your shell settings before enabling credentials. Only open trusted local checkouts. Never accept a checkout with tracked evidence. Git commands can use local configuration. Do not use a shared account or open an untrusted copy of a Git directory.

## Work side by side

Run `ags open` in a separate terminal for each checkout. With `STUDIO_PORT` unset, the OS picks a free loopback port. For example, if the printed port is 52140, use `STUDIO_PORT=52140 .venv/bin/ags project` in your CLI terminal. Use the same port for that checkout's MCP process or REST client. The port can change on restart. For a fixed port, use `STUDIO_PORT=8766 .venv/bin/ags serve ../customer-service`. The existing `serve` default is 8765.

Two services cannot open the same evidence at once. Each service has separate stored accounts, settings and runs. Shell environment overrides apply to every child that inherits them. Start each service from the intended account environment. Switching Git branches keeps the private history. A second clone or linked worktree has a separate history. Save drafts before changing branches.

## Find and protect your evidence

Run `.venv/bin/ags workspace list` locally. Keep its output private. Each registration has an `id`, a checkout `path` and a `private` directory. New evidence lives inside that private directory in `.agent-studio/`. The default parent is `~/.local/share/agent-studio/workspaces`. An absolute `XDG_DATA_HOME` replaces `~/.local/share`. Use the same data home for every operation, including team workers. Keep it outside Git. Changing the data home selects a different registry.

Legacy histories still live in the workspace's own `.agent-studio/`. An untracked legacy history takes precedence on a previously unregistered checkout. If both histories exist, Studio stops. Preserve both copies before deciding which to restore.

For [backup, passphrase changes and key rotation](/agent-studio/guides/encryption/), give Studio the checkout path. Choose an external key and backup location outside both directories. Stop all writers before copying the complete private directory and the matching checkout to protected storage. Keep a separate copy of the recovery key.

## Move or restore a checkout

1. Stop the server and any team workers. Note the ID and both paths from `ags workspace list`. Back up the checkout and private directory.
2. Move the checkout or restore its trusted replacement. Preserve the registration and history in the data home. When restoring on another machine, restore the complete private directory with its original ID under that machine's private registry. Keep the directory accessible only to your account.
3. Verify the new location and its contents. Run `.venv/bin/ags workspace relink WORKSPACE_ID ../moved-checkout` with the ID from step 1. This deliberately gives the replacement checkout access to the original history and saved accounts. It does not move files.
4. Open the new checkout and check a known run and pin. If the original key is unavailable, use the matching [recovery key](/agent-studio/guides/encryption/#back-up-and-recover).

A missing or replaced checkout, missing history or interrupted migration needs investigation. Do not create a new history over a backup. Stop all writers and [check the recovery guidance](/agent-studio/guides/encryption/#if-something-goes-wrong) first.
