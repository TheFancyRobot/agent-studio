---
title: Protect workspace evidence
description: Check encryption, migrate old history, back up a key and recover a workspace.
sidebar:
  order: 5
---

**New workspaces encrypt evidence by default.** Existing SQLite history stays in its original format until you [opt in](#encrypt-an-existing-workspace). Recording itself remains off unless you select **Save call audio** on a two-way speech run.

## Check your workspace

For a [registered Git workspace](/agent-studio/guides/workspaces/#find-and-protect-your-evidence), run `ags workspace list`. References to `.agent-studio/` and `.agent-studio-staging/` below are relative to the listed **private** directory. Legacy histories remain in their original workspace. Always give the checkout path to Studio commands. Keep external keys and backups outside both directories. Backups used for encryption or rotation must be on the same filesystem as the evidence.

For a checkout opened in the browser, match its ID in the folder menu to the entry in `ags workspace list`. Use this JSON listing only to identify the checkout. Never paste a JSON path into a shell. Choose **Close workspace** to release the lock. For maintenance, open a terminal in the verified checkout root and use `.` for the workspace directory. For example, after [backing up your key](#back-up-and-recover), run `agent-studio set-passphrase .` there to change the passphrase.

For a separately started service, find **Opening workspace at** in its terminal. Both `ags serve` and `agent-studio serve` print the resolved directory. Without a local `studio.config.yml` or `studio.yaml`, `ags serve` can open a separate data directory. Check this path before stopping Studio.

In Bash or zsh, copy the entire path after **Opening workspace at** as one argument, keeping every quote exactly as printed. Studio quotes spaces, dollar signs and embedded apostrophes for the shell. For example, use `agent-studio set-passphrase '/work/$HOME lab'` for a literal `$HOME lab` directory. Adding double quotes or removing single quotes can change the path. Use the same directory for [key backup](#back-up-and-recover) and passphrase changes. Keep the terminal output private.

Studio checks encrypted database pages before serving evidence. Large recording libraries can take longer to open. While Studio is running, use `.venv/bin/agent-studio project`. Look for `"encrypted": true` in the top-level result. The same field is available in the MCP `project` tool and `GET /api/project`. A value of `false` means anyone with the files can read the evidence. Only the local operator can change storage or export a key.

| Protected in encrypted history | Outside this protection |
| --- | --- |
| Transcripts, tool arguments and results, run settings, change references, grades, judge evidence, baseline pins, retry keys, [saved provider credentials](/agent-studio/guides/accounts/) and saved call audio | Mapped project files, `studio.config.yml`, `studio.yaml`, Git history, downloaded WAVs, terminal output, provider logs, OS swap and other backups |

Studio decrypts evidence while running. Local clients, processes with key access and trusted plugins can read it. Use a trusted workstation and full-disk encryption. Protect data sent to providers separately. HTTP and Wyoming caller synthesis use memory. macOS `say` needs a temporary caller WAV in a private system temporary directory. Studio removes it before playback on normal completion. A hard crash can leave temporary data behind.

The [local Faster Whisper helper](/agent-studio/guides/speech-profiles/#start-faster-whisper-with-studio) can write temporary, unencrypted reply audio even when **Save call audio** is off. Studio gives its helper a private temporary directory and removes it after stopping the helper on normal shutdown. A hard crash can leave these files behind. Independently started speech services manage their own temporary files.

## Choose where to keep the key

**Startup passphrase** is the default. In a running Studio, [open a registered checkout](/agent-studio/guides/workspaces/#open-and-switch-workspaces) and enter a unique passphrase of at least 12 characters twice. Choose **Encrypt and open**. At `init`, `encrypt` or first serve from the command line, enter it in that terminal instead. Use a password manager. Studio cannot restore a lost passphrase.

Enter the passphrase on subsequent opens unless your system keychain already unlocks the workspace. Opening another tab, refreshing the page and running tests against the same server require no additional prompts. The server starts only after a successful unlock. A failed prompt never creates plaintext history. Opening existing plaintext history keeps it in its [current format](#encrypt-an-existing-workspace).

Open **Settings → Security** to see the storage mode. For an unattended service, use a [private file](#use-a-private-key-file). To store the workspace key directly in macOS Keychain or Linux Secret Service without creating a passphrase, set `STUDIO_KEY_STORE=keyring` when creating or encrypting a workspace. Existing OS-managed workspaces keep using that store automatically. An explicit `STUDIO_KEY_FILE` takes precedence.

### Remember a passphrase

When you create a passphrase or manually unlock Studio in a terminal, the terminal offers to save the passphrase in macOS Keychain or Linux Secret Service. Press Enter to decline. Enter **y** or **yes** only on a trusted computer. Browser opens can use a previously saved entry. They never add a passphrase to the system keychain. Anyone with access to your unlocked keychain could open the workspace. Keep a separate [recovery key](#back-up-and-recover).

On the next start, Studio tries the saved passphrase for that workspace location. Your operating system may ask for permission. If the entry is missing, outdated or unavailable, enter your passphrase manually. Moving or copying the workspace requires a new unlock. If Studio cannot confirm a save, it still opens the workspace.

To stop the offer, turn off **Settings → Security → Ask to save this workspace’s passphrase in the system keychain**. This preference applies to the current workspace. To suppress the offer from the first launch, run `STUDIO_KEYCHAIN_PROMPT=0 ags serve`, or export that variable in your shell configuration. The switch stays off while this override is set. Unset the variable to return to the workspace preference.

Both controls affect only the offer. To stop automatic unlock, remove the **Agent Studio workspace passphrase** entry for this workspace in your system keychain. The account identifier is the SHA-256 digest of the resolved evidence directory path followed by the workspace header bytes. If you have several entries, use the following local command from the private directory or the legacy workspace directory to identify the correct one.

```sh
python3 - <<'PYTHON'
import hashlib, os, pathlib
os.chdir(".agent-studio")
print(hashlib.sha256(os.getcwdb() + pathlib.Path("mlkem1024").read_bytes()).hexdigest())
PYTHON
```

Changing a passphrase and exporting a recovery key still require manual unlock in passphrase mode. Changing the passphrase invalidates the previous entry for the new header. Studio tries to remove the previous saved passphrase before offering to save the new one.

### Change the passphrase or switch from a keychain

Stop Studio, keep a [recovery key](#back-up-and-recover) separately and run `agent-studio set-passphrase ../booking-lab`. Unlock using the existing passphrase, OS store or original private key file, then enter the new passphrase twice. Unset `STUDIO_KEY_FILE` before restarting to test the new passphrase. This replaces the protected key header atomically and leaves the database intact. Older clients cannot open the new header.

The underlying key stays the same. Existing recovery files, OS entries and older header copies can still unlock matching data. To replace a compromised workspace key, [rotate the key](#rotate-the-workspace-key). Keep older copies protected. If you lose both passphrase and recovery key, Studio cannot reset them.

### Linux desktops and servers

Studio talks to the [Secret Service API](https://specifications.freedesktop.org/secret-service/) over your user's D-Bus session. No particular desktop environment is required.

- **KDE** — use KWallet with its Secret Service interface enabled. Unlock the default wallet. On minimal Debian 13 installs, check for `libqca-qt6-plugins` if the service is running but cannot open a session.
- **GNOME or another desktop** — GNOME Keyring is another compatible provider. Unlock its default collection. Run Studio in the same login session as the service.
- **SSH, containers or systems without a session keyring** — use the private file instructions below. A remote shell may have no access to your graphical session's unlocked keyring.

Before changing desktops or providers, [export your recovery key](#back-up-and-recover). A different keyring does not automatically contain your original key.

### Use a private key file

For headless machines or a dedicated external key, run these commands from the source checkout after installation. Choose a new file in a private directory outside your workspaces and repositories.

```sh
mkdir -p -m 700 "$HOME/.studio-keys"
export STUDIO_KEY_FILE="$HOME/.studio-keys/booking.key"
.venv/bin/agent-studio keygen "$STUDIO_KEY_FILE"
.venv/bin/agent-studio init ../booking-lab
.venv/bin/agent-studio serve ../booking-lab
```

`keygen` creates a private binary file with mode 600 and refuses to overwrite it. Keep a separate protected copy. Set the same **path** every time you start Studio. Use a different key per workspace and unset `STUDIO_KEY_FILE` to use the workspace’s own unlock method. The file must belong to you and must be a regular file without group or other access. A key stored beside a database in the same backup defeats their separation.

### Plaintext labs

For a disposable lab with fictional data only, `agent-studio init ../scratch --plaintext` explicitly opts out. This leaves all saved calls and history readable on disk. Existing unencrypted workspaces also remain unencrypted. Saving credentials starts **off** in these workspaces.

In **Settings → Security**, turn on **Allow plaintext credential storage** only if everyone with access to these files and backups may use your test keys. Return to **Integrations** to configure them. The choice persists for this workspace. Before turning it off, use the **Review** links in Security to remove each saved account, key and integration, including models without API keys. Return to Security to turn storage off once the list is empty. To keep your settings, migrate the workspace instead. Studio enables [SQLite secure deletion](https://www.sqlite.org/pragma.html#pragma_secure_delete) to clear removed rows in the current plaintext database. Filesystem copies, snapshots and backups can retain old keys. Revoke exposed keys with each provider. CLI and MCP credential imports require encryption. The local API additionally requires `X-Studio-Storage: plaintext` on each plaintext credential write.

This switch cannot decrypt an encrypted workspace. Create a separate lab to try plaintext without weakening existing recordings. To protect a plaintext workspace, migrate it as described below.

## Encrypt an existing workspace

1. Finish runs and stop all servers and older clients that can write the workspace. Keep your usual independent backup. Allow free space for a full encrypted copy.
2. Choose a new passphrase or configure the optional OS store or private file. Skip `init` for an existing workspace.
3. Choose a **new** backup directory outside the workspace and outside Git, on the same filesystem. Studio rejects paths that point back inside the workspace, including directory links. The backup will contain plaintext. Use a location on a protected volume.
4. From the source checkout, run

```sh
.venv/bin/agent-studio encrypt ../booking-lab --backup ../booking-original
.venv/bin/agent-studio serve ../booking-lab
```

Expect **Encrypted and verified** before restarting. Studio copies history and streams each Studio WAV in chunks, reopens the encrypted copy, checks integrity and compares the original rows and recording bytes. It then moves the original directory to `../booking-original/.agent-studio/` and installs the verified copy. Your YAML stays in place.

In another terminal, check `project`, open an earlier run, check the pinned comparison and play a saved call. **Back up your key** before retiring the originals. The rollback copy still contains plaintext, including any recordings you subsequently delete in Studio. Retain or dispose of it according to your data policy. Migration cannot erase earlier filesystem snapshots or backups.

## Rotate the workspace key

Use `rotate-key` on a stopped, encrypted workspace to give its history and recordings a fresh key. Use [`set-passphrase`](#change-the-passphrase-or-switch-from-a-keychain) to change just the passphrase.

1. Stop Studio, workers and scheduled dispatch. [Back up the original key](#back-up-and-recover) separately. Keep a verified copy of the whole workspace, including all project files. Allow space for a full encrypted copy. Choose a new backup directory outside the workspace and Git on the same filesystem.
2. Unlock the **current** workspace as usual. Keep `STUDIO_KEY_FILE` set to the old key for this command if you use one. Passphrase users must enter the current passphrase manually, even if it was remembered.
3. Choose **one** replacement method. The default prompts for a new passphrase twice. Choose a unique one. To store the new key directly in your OS key store, set `STUDIO_KEY_STORE=keyring` for the command instead.

```sh
.venv/bin/agent-studio rotate-key ../booking-lab --backup ../booking-before-rotation
```

For a new private file, use this alternative. Studio creates the file and refuses to overwrite an existing one. Choose a private location outside workspaces, backups and repositories.

```sh
mkdir -p -m 700 "$HOME/.studio-keys"
.venv/bin/agent-studio rotate-key ../booking-lab --backup ../booking-before-rotation \
  --new-key-file "$HOME/.studio-keys/booking-next.key"
```

If Studio cannot confirm the new key in the OS store, it stops before replacing the original history. Reopen the original with the same unlock settings. Check that your default keyring is unlocked. If the problem persists, stop Studio and retry with `--new-key-file` as shown above. If you already use `STUDIO_KEY_FILE`, keep it pointing to the original key until rotation succeeds. A failed write can leave an unused entry in the keyring. Keep your recovery copy.

Wait for **Key rotated and verified**. Studio authenticates the original and uses [SQLCipher export](https://www.zetetic.net/sqlcipher/sqlcipher-api/#sqlcipher_export) to build a separate encrypted copy. It reopens that copy, checks integrity and compares the rows and recording bytes before installing it. The original evidence moves to `../booking-before-rotation/.agent-studio/`. Your YAML stays in place. If the command fails, preserve both directories and any newly created key file until you have [checked which copy opens](#if-something-goes-wrong).

- For a new key file, run `export STUDIO_KEY_FILE="$HOME/.studio-keys/booking-next.key"` after success. Otherwise run `unset STUDIO_KEY_FILE` to use the new passphrase or OS key store. Update any worker configuration before restarting.
- Back up the new key separately. Reopen a saved run, play an existing recording and check pins. Inspect pending [worker approvals](/agent-studio/reference/team-jobs/#schedule-one-worker-approval) before resuming dispatch. To roll back, restore the entire original evidence directory with its matching YAML and old key.
- The old key still opens the original backup. Studio leaves previous keychain entries and copies alone. Rotation preserves saved provider credentials. If anyone else could have read them, replace those credentials with the providers too.

## Back up and recover

When changing application versions, [rehearse the upgrade and rollback](/agent-studio/guides/upgrade/) with separate copies.

Stop Studio. Save the complete `.agent-studio/` directory, including both `history.sqlite` and `mlkem1024`, together with the matching project definition. Back up the key **separately**. For a passphrase or OS-managed key, export it once to a new file in a private directory, then move that file to secure storage.

```sh
mkdir -p -m 700 "$HOME/.studio-keys"
.venv/bin/agent-studio backup-key ../booking-lab --output "$HOME/.studio-keys/booking-recovery.key"
```

To test recovery, restore the directory and definition into a separate workspace. Set `STUDIO_KEY_FILE` to the recovered private file, then run `.venv/bin/agent-studio serve ../restored-lab`. Check a known run before replacing anything. **Without the original private key and matching header, Studio cannot recover encrypted history.** Generating another key cannot unlock it.

## If something goes wrong

- **Workspace in use** or **interrupted runs** — stop Studio. For unfinished runs or an interrupted audio deletion, start Studio once to recover, then shut it down and retry the migration. If the WAV still exists, Studio keeps it. If the file was removed during a recorded deletion, Studio marks the audio deleted and keeps the run.
- **Restore missing recordings** — An attempt refers to absent audio. Restore the matching WAV for a plaintext lab or recover a complete encrypted backup before rotating.
- **Missing recording** or **unexpected file** — restore the original WAVs first. Inspect unknown files, links and SQLite sidecars. Never discard a journal to force migration.
- **Evidence authentication failed** — Studio stopped before serving damaged evidence. Preserve the files and recover from a known good backup.
- **Cannot open history** — check the selected account and key file. Restore the matching header and database together. Preserve the damaged directory for recovery.
- **New encrypted history installed but directory sync failed** — the replacement moved into place, but the filesystem did not confirm the change. Keep Studio stopped. Preserve both copies and all keys, check the storage device and verify each copy with its matching key and project definition before restarting. Avoid retrying rotation against an unknown copy.
- **Interrupted migration** — stop all writers and preserve both directories. If the original `.agent-studio/` is still present, move `.agent-studio-staging/` to a safe location outside the project. If the original has moved, first restore the backup's entire `.agent-studio/` directory to its original name while Studio is stopped. Move staging aside, verify the original history and retry with a new backup name. Never initialize over a partial restore.

## Related controls

See the [threat model](/agent-studio/reference/threat-model/) for who can access an unlocked workspace and the [inference key guide](/agent-studio/guides/inference-keys/) for role-specific credentials.

## How encryption works

Studio uses [ML-KEM-1024](https://csrc.nist.gov/pubs/fips/203/final) to establish a fresh 256-bit database secret. The `mlkem1024` file holds the public encapsulation ciphertext. In passphrase mode the header also carries the private seed protected by AES-256-GCM. Studio uses [Argon2id, RFC 9106 second recommended profile](https://www.rfc-editor.org/rfc/rfc9106.html#section-7.4) with 64 MiB, three passes, four lanes and a random 16-byte salt. A fresh 12-byte nonce and authenticated header bind the wrapped seed to this workspace. A copied header allows offline passphrase guesses. Choose a strong, unique passphrase. [SQLCipher](https://www.zetetic.net/sqlcipher/design/) encrypts database pages with AES-256 and authenticates them with HMAC-SHA512. Post-quantum protection applies to key establishment. It does not change provider connections or imply FIPS certification.
