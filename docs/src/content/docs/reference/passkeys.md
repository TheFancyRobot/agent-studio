---
title: Test team sign-in with passkeys
description: Enroll a team user, check which environments they can see, and recover from a lost passkey.
---

Use this optional preview to verify a team member’s identity and see their project access. The regular `agent-studio serve` command stays login-free. Team sign-in runs separately on loopback. Operators can opt into a separate [team queue](/agent-studio/reference/team-jobs/) for worker-approved runs. The sign-in server cannot open workstation evidence. Keep both servers private. SSO is deferred.

## Try it without a personal passkey

From the repository root with Docker, OpenSSL, uv, Python 3.14 and Node 26 available, run

```sh
uv sync --locked --extra team
npm ci --prefix web
npm run build --prefix web
(cd web && npx playwright install chromium --only-shell)
./scripts/test-passkeys.sh
```

Expect **10 passed**. The script uses a disposable PostgreSQL 19 cluster with a random loopback port and Chromium with a virtual authenticator. It tests enrollment, invalid signatures, sign-in, sign-out, access changes, revocation, account recovery, fixed rejection messages, opt-in cleanup, [assigning a reviewer](/agent-studio/reference/team-jobs/#assign-a-reviewer), [review between two users](/agent-studio/reference/team-jobs/#review-a-shared-result), [trace sharing and expiry](/agent-studio/reference/team-jobs/#share-a-redacted-trace) and [workflow retries across workspaces](/agent-studio/guides/verification/#reuse-a-check-across-runners). Only this test context accepts the temporary certificate. No system certificate or personal passkey is installed. If startup fails, check Docker and port 18788, rebuild the web app and retry. A skipped test does not confirm browser support.

## Prepare a test team

1. Complete [Try a grant](/agent-studio/reference/team-access/#try-a-grant) to create the fictional clinic database. Keep the database. As its administrator, provision a separate login named `studio_runtime` with no privileged memberships, schema ownership or database creation rights.
2. In `psql` as the original schema owner, run the following once from the checkout. The user receives access only to the booking sandbox.

```sql
\set ON_ERROR_STOP on
\i team/002_passkeys.sql
\i team/003_access_history.sql
\set runtime studio_runtime
\i team/runtime.sql
INSERT INTO studio.principals (org, id, kind)
  VALUES ('clinic', '00000000-0000-0000-0000-000000000003', 'user');
INSERT INTO studio.grants VALUES
  ('clinic', '00000000-0000-0000-0000-000000000003', 'viewer', 'booking', 'sandbox');
```

3. Use separate private [PostgreSQL service files](/agent-studio/reference/team-access/#rotate-a-service-key-with-the-cli) for the operator and server. The operator needs `[agent-studio]` as schema owner. Give the server only `[agent-studio-team]` as `studio_runtime` with the same database and socket path. Use a private password file or local peer authentication. Never run the server with operator credentials.
4. Use a dedicated HTTPS hostname resolving to loopback, with a trusted TLS certificate and private key. Reserve that hostname for one team server across all ports. The example assumes `studio.test` already resolves to `127.0.0.1`. Substitute your own hostname and files. Keep the origin lowercase with no trailing slash. Changing the hostname can require fresh enrollment.

```sh
PGSERVICEFILE="$HOME/.studio-runtime.conf" .venv/bin/agent-studio team serve \
  --origin https://studio.test:8766 --cert "$HOME/studio.crt" --key "$HOME/studio.key"
```

Open the configured origin in a current browser with WebAuthn JSON support. Stop if the browser reports a certificate error. Use the automated exercise if you lack a trusted test hostname.

## Invite a user

In a second terminal as the operator, use an owner-only directory outside workspaces and Git. The account label must start with a lowercase letter and contain at most 63 lowercase letters, digits, underscores or hyphens. The label and organization appear in the passkey picker. Use fictional identifiers for tests.

```sh
export PGSERVICEFILE="$HOME/.studio-operator.conf"
person=00000000-0000-0000-0000-000000000003
private=$(mktemp -d)
.venv/bin/agent-studio team invite clinic "$person" alice --output "$private/invite"
```

The command confirms issuance without printing the code. Deliver the file privately to the verified recipient. Anyone with the code can register a credential within 15 minutes. Remove the file after use. A new invitation for the same user and label replaces an unused code and preserves enrolled keys. Use a fresh output path. If issuance is uncertain, issue a replacement before handing out any code.

1. Choose **Use an invitation code**, enter the private code, and choose **Create passkey**. Check that the device prompt identifies the expected site and `alice@clinic`. Complete device verification within two minutes.
2. After **Passkey saved**, choose **Sign in with a passkey**. Expect **Team access** with only `booking / sandbox`. Choose **Refresh access** after a grant changes. A user without project read permission sees no environments. Operators can enable [Details for published projects](/agent-studio/reference/team-projects/#show-the-published-catalog) separately.
3. Choose **Sign out**. Wait for **Signed out** and reload to confirm the session ended. Sign-in times out after eight hours. To add a backup, issue another invitation with the same label and enroll a different authenticator.

Open **Can’t use your passkey?** before starting if you lost a device. Try a backup passkey or ask your operator for [verified recovery](#recover-a-lost-or-exposed-passkey). For an expired or used invitation, ask for a fresh code. A sign-in change in another tab clears open team details.

If Studio cannot confirm the session, choose **Retry** or **Sign out**. After a sign-in change in another tab or an unconfirmed sign-out, **Sign out** stays disabled until you choose **Retry** and Studio identifies the current account. Check the displayed name before signing out again. A lost connection alone does not end a session. If a prompt is cancelled, start again. Use one tab for enrollment. Starting a second request replaces the pending challenge. If the browser saved a key but Studio never confirmed it, try signing in first. Check the hostname and operator account before requesting another invitation.

## Inspect sign-in history

If the test database already has the passkey schema, stop the team server and apply `team/003_access_history.sql` once as the schema owner. In the same `psql` session, run `\set runtime studio_runtime` and then `\i team/runtime.sql` on its own line to grant the service check. Confirm both transactions committed before restarting. Earlier events cannot be reconstructed.

In the operator terminal, use the organization and principal ID from the invitation.

```sh
.venv/bin/agent-studio team history clinic "$person"
```

Expect JSON containing up to 100 events in descending database ID order. After the exercise above, expect `session_removed`, `signed_in`, `enrolled` and `invited` in that display order. Each entry includes its database ID, time, event and database login. A shared runtime login identifies the service. The organization and principal you supplied identify the affected account.

- A new code records another `invited` event. The history does not show whether anyone received it.
- `session_removed` records deletion, including sign-out, session replacement, account suspension or cleanup of expired sessions at a later sign-in. Its timestamp need not match expiry.
- `reset` covers the entire account, including its passkeys and sessions. Previous events remain searchable after reset. See [permission changes](/agent-studio/reference/team-access/#inspect-permission-changes) for suspension and grant changes.
- An empty list can mean no matching events. Check the migration, organization and internal ID. A database error exits with code 2. Check operator privileges and connection settings.

Failed sign-ins and rolled-back changes have no entry. Inspect [request decisions](/agent-studio/reference/team-access/#inspect-request-decisions) separately. The command limits output only. The database retains history until the operator removes it. Keep history private and protect backups.

## Monitor rejected sign-ins

Capture warnings from the team server’s standard error in a private, size-limited log. Count these fixed messages by time window. Check for an increase after a certificate change or a spike in retries. Keep request logging off.

- `Team sign-in rejected at begin.` covers a malformed request or an invalid or expired invitation.
- `Team sign-in rejected at finish.` covers an invalid, missing, reused or expired ceremony or a rejected passkey response.
- `Team service credential headers rejected.` covers missing, malformed or conflicting service authentication headers.

In the disposable exercise, submit an invalid invitation. Expect a single begin warning with no code, account, IP address, URL or cookie. A database outage produces HTTP 503. A wrong origin can be rejected before sign-in. Neither counts as a failed ceremony. A correctly formatted service key can still be unknown or expired. Its access denial is indistinguishable to the caller from missing permissions.

To rehearse a local alert, configure a test collector to count only the exact begin message. In one minute, submit five fictional invalid invitations over HTTPS. Have the collector flag the third rejection once for that window. Expect five events and one alert. Keep [cleanup failures](/agent-studio/reference/team-access/#apply-a-retention-policy) in a separate counter. Verify that a successful ceremony and a wrong origin add nothing to the begin count. Choose thresholds and delivery separately for your installation.

Check the receiving end too. A test collector on macOS sent only `{"event":"begin","count":3}` to a separate HTTPS receiver in a disposable Linux container. The receiver confirmed a single alert after five rejections, including a check after the team server restarted. This verifies the lab collector. Check delivery and access controls separately at your own destination.

The warnings cannot identify a person. Do not collect raw requests for diagnosis. Check the server clock, TLS origin and invitation validity, then start a new ceremony. Limit the warning rate and storage in your log collector. The server provides no external alerts or lockouts.

## Recover a lost or exposed passkey

Verify the person independently. The following operator command invalidates **all** their passkeys, unredeemed invitations and sessions in this organization. It retains the principal, grants and saved review decisions. It clears any [reviewer assignments](/agent-studio/reference/team-jobs/#assign-a-reviewer) to this account. A fresh invitation does not restore those assignments. Check the organization and principal before proceeding.

```sh
.venv/bin/agent-studio team reset clinic "$person" --revoke-all
```

Issue a fresh invitation and confirm sign-in again. Remove obsolete passkeys from the device or password manager. To suspend access temporarily, [disable the principal](/agent-studio/reference/team-access/#try-a-grant) using the user’s ID. This ends sessions and cancels invitations. Re-enabling allows existing passkeys to sign in again. Reset compromised credentials before re-enabling.

Optionally [store encrypted project versions](/agent-studio/reference/team-projects/) with the same operator account. Stop the server and drop the disposable database after testing. See the [team threat model](/agent-studio/reference/threat-model/#team-sign-in-preview) for trust assumptions and deployment limits.
