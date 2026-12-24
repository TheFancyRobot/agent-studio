---
title: Threat model
description: What Agent Studio protects, who can use credentials and what to check before connecting a real agent.
---

**Scope** — The local preview runs on a workstation controlled by one trusted operator. The operator controls installed software, server settings, client environments, the unlocked key store and the projects they open. The workstation may run untrusted scenarios and receive untrusted model output. Review a project before opening it with real accounts.

:::caution[Local access grants control]
Studio binds to `127.0.0.1`. The local API has no user authentication or per-client permissions. A local process that can reach the port can read transcripts, download recordings, edit tests, change references and use or remove configured credentials. A label like `mcp` or `web` identifies the client’s claim, not a verified person. Keep the service off shared machines, tunnels, reverse proxies and public networks. Stop it when you finish.
:::

## Before enabling a real provider

- Start with a fictional case and a separate, low-privilege test account. Set cost and duration limits with the provider. Check the destination, repetitions, simulated caller and tool integrations.
- Review the URLs, role settings and installed plugins in the **server** environment. Limit the **client** environment separately, especially for MCP. An agent can invoke credential import for accounts available to its process.
- Decide which evidence may leave the machine. The target, speech services, caller and judge can be different organizations. Sending a transcript to a judge can disclose tool results even if recording is disabled.
- Verify [workspace encryption and recovery](/agent-studio/guides/encryption/) before saving credentials. Store the recovery key separately. Keep real customer data, IDs and keys out of Git, logs, screenshots and issue reports.

## Where data crosses boundaries

| From | To | Data and authority |
| --- | --- | --- |
| Browser, CLI or stdio MCP client | Local HTTP service | Definitions, controls, submitted audio, explicit credential imports and evidence. The API can act on behalf of every enabled account. |
| Local service | Workspace and key store | `studio.yaml` is ordinary text. Encrypted history holds transcripts, grades, references, saved provider keys and saved call audio. A passphrase protects the private seed in the header by default. Optional key files and OS-managed keys live separately. |
| Service | Voice worker and speech services | The worker receives selected settings and audio. Typed caller text can go to synthesis. Reply audio can go to [hosted recognition](/agent-studio/guides/speech-profiles/#transcribe-replies-with-a-hosted-service) even when local recording is off. A local endpoint can forward data elsewhere. |
| Service or voice worker | Deployed agent | Caller messages or audio and provider authentication. The deployment controls its own tools, call retention and downstream destinations. [Deepgram](/agent-studio/guides/deepgram/) also receives the full operator-supplied Settings file. Keep that file private. |
| Service | Caller and judge models | The caller receives its persona and events. The judge receives a criterion and matching events. Rejudging can send historical data to a different provider. |
| Git and build jobs | Review services, CI logs and Pages | Committed source, definitions, documentation and test fixtures. The sample gate publishes counts. A custom workflow can expose more. |

## Threats, safeguards and limits

### Someone obtains the history directory

New workspaces use [SQLCipher page protection](https://www.zetetic.net/sqlcipher/design/). Studio checks the encrypted database at startup. A missing key or failed check prevents opening it. An attacker with the private key and a matching copy can read the data. A valid older backup can also restore previously removed credentials. Revoke replaced keys at the provider.

[Vapi structured output previews](/agent-studio/guides/vapi/#preview-structured-outputs) return untrusted call data to the requesting client on demand. Studio checks the saved call, organization and target and excludes the preview from storage and grading. Only give trusted clients access. Extracted values can contain personal information or instructions. An MCP client can send them to a model or retain them in its history.

[Startup passphrases](/agent-studio/guides/encryption/) protect local files while the service is stopped. They do not authenticate individual HTTP clients. After explicit consent in Terminal, Studio can store a passphrase in the operator’s OS keychain. Access to the unlocked keychain may then grant access to the workspace. Any local client can change the save prompt preference. The HTTP setting accepts only a boolean and cannot authorize saving or retrieve a passphrase. Keep recovery keys outside the workspace. A copied header can be used for offline guessing. A previous header or recovery key can remain valid after a passphrase change.

Unencrypted workspaces require [explicit consent](/agent-studio/guides/encryption/#plaintext-labs) to save credentials. Any local client can change that preference. An explicit plaintext request header prevents accidental imports from clients expecting encryption. It provides no access control. Plaintext histories and migration backups can contain readable, reusable keys. Treat the entire workspace directory as trusted input. Review model and speech destinations before running imported tests. Encryption does not cover exported WAVs, process memory, clipboard data, shell output, operating system swap or provider copies. A crash can leave a temporary macOS synthesis file. Removing a recording does not erase the transcript.

### A website or local program tries to drive Studio

The service checks the Host header and browser origin, rejects cross-site requests and requires JSON for writes. These protections reduce unwanted browser requests. A local program can make requests directly. Browser extensions with access to the page and an already compromised account remain trusted by necessity. The server does not distinguish who clicked a button. Use a dedicated OS account or isolated test machine for sensitive work.

### A test tries to redirect a credential or trigger a real action

Scenario files select registered targets. They cannot install Python packages or set server endpoints. A scenario can still select an enabled paid target or send instructions that trigger the deployed agent’s real tools. [Local tool substitution](/agent-studio/guides/mocks/) depends on a cooperating adapter. Cancellation cannot undo a dispatched transaction.

The operator supplies any [custom inference or speech base URL](/agent-studio/guides/settings/#connect-an-openai-compatible-endpoint). A role can send its assigned key and test data to that address, including private network hosts. HTTP leaves requests readable in transit. Studio sends requests directly without following redirects or using proxy settings from the environment. Scenarios cannot supply these URLs.

Settings requests a model list only when you select **Load models**, **Refresh model list** or **Retry model list**. The lookup sends the connection credentials to the catalog endpoint and receives public model IDs and names. It sends no test data and saves no draft connection. Reuse of a saved key requires the same role, provider and stored revision. The configured address and chosen model ID can appear in project metadata. Keep credentials in the key field.

[Provider account discovery](/agent-studio/guides/accounts/) sends the private key to the provider's fixed API. Studio stores the discovered list with the account and exposes display names and target keys to local clients. A Vapi catalog must match one organization. Once known, that organization is checked on refresh and each launch. Discovery never starts a conversation. A saved list can become stale and a visible target can still be rejected at launch.

Studio uses fixed diagnostics for failed HTTP model requests. The isolated audio worker suppresses standard error and sends short failure codes to its parent because raw exceptions can include private URLs. This does not sanitize a provider's logs, model output or evidence intentionally captured in the transcript.

For [Retell web calls](/agent-studio/guides/retell/), the server reads the agent and response engine, requests a web call and checks the call ID, agent, version and type. Before using a returned ID for lookup or saving it for cleanup, Studio rejects IDs containing the account key or a gateway or relay credential from the ticket. The audio worker receives the verified call ID and per-call gateway and relay credentials through standard input. The private Retell API key stays in the parent process. The worker negotiates over HTTPS and uses a Retell TURN relay over TLS on port 443. It offers only relay candidates and accepts only public UDP media addresses from the gateway. Retell can see the caller’s network address and audio. The deployment controls retention, tools and webhooks. Check Retell if startup or hangup is uncertain.

The [LiveKit caller](/agent-studio/guides/livekit/) uses an operator-provided server origin, participant identity and short-lived token. The token travels through worker stdin. The worker disables automatic subscriptions, restricts caller track subscriptions to the configured identity and subscribes only to its microphone. Studio stops on an unexpected visible participant or lost connection. The server controls identity assignment, hidden participants, media routing, ICE servers, dispatch and recording. Use a dedicated room with restricted grants and unique identities. Keep signing secrets off Studio. A second Studio process can evict a caller using the same identity.

The [SIP target](/agent-studio/guides/livekit/#test-an-active-sip-call) attaches only to an existing call with matching server-reported identity, SIP participant kind, active status and call ID. The server and token issuer must authenticate the destination independently. Studio cannot verify the remote number, stop carrier billing or prevent a trusted local client from starting another turn or run. Enforce duration limits and hangup outside Studio. No trunk credentials belong in the workspace.

[Read-only carrier checks](/agent-studio/guides/livekit/#check-the-carrier-before-joining) send operator-supplied call identifiers and credentials to the selected carrier's fixed API endpoint. Keep Telnyx control IDs private because the status URL contains the token. Keep network tracing and `httpcore` debug logging off for carrier checks. Transport debug logs can include a response header such as `Location` containing the control ID, even though Studio refuses redirects. Restrict access to any existing logs. The voice worker receives the required participant attributes, excluding API credentials and control IDs. The carrier result can be stale. Trust only a server that authenticates the SIP leg and controls its attributes. A successful lookup cannot establish who answered.

The [OpenAI Realtime target](/agent-studio/guides/realtime/) receives operator-selected session instructions and caller audio. The API key comes from the server environment and travels to the voice worker over its input pipe. The settings file and key are outside workspace encryption. Restrict access to the server account and the file. The worker uses a fixed provider endpoint, disables automatic turn detection and sets an empty tools list.

The [ElevenLabs agent](/agent-studio/guides/elevenlabs/) key is optional. Without a key, Studio connects to a public agent by ID and the public URL is not a credential. With a key in the server environment, the parent requests a temporary signed connection for the configured ID. Studio checks the WebSocket endpoint and ID before passing the signed URL to the isolated worker. Treat that URL as a credential. Neither the key nor the URL belongs in the scenario or run history. The target can execute remote tools, even if the local test fails.

[Saved inference keys](/agent-studio/guides/inference-keys/) require a server-selected role and matching hosted preset. Speech credentials also require a matching profile name and role. A missing speech key blocks launch. Switching the configured provider leaves the previous key inactive. This binding does not limit which prompts a client sends. A credential sent to the wrong service by an operator, disclosed in a tool response or read by a plugin requires revocation. Saving a key does not verify the provider's access policy.

### A transcript or plugin manipulates an evaluation

Treat instructions inside transcripts, call metadata and tool results as data. A judge must return a valid outcome with citations to observed events. A valid event ID cannot prove that the event supports the answer. Check the cited evidence, use deterministic rules for critical actions and [compare with reference outcomes](/agent-studio/guides/calibration/). Local clients can change those references. A launch gate preserves the original outcome during normal rejudging, but the person controlling the workspace can alter the underlying data.

[Failure drafts](/agent-studio/guides/write-a-test/#create-a-test-from-a-failed-attempt) can move text from encrypted history into a plain text project. Studio excludes caller text by default and never carries over the deployed target or observed tool payloads. Check definitions may already contain sensitive information. Review each change and use fictional data before saving, running or committing it.

A [custom judge, evaluator or simulated caller](/agent-studio/reference/plugins/#run-a-custom-judge-and-simulated-caller) can receive private tool data. Check the selected role at startup and again before historical rejudging. Only the operator can select a package.

[Launch reports](/agent-studio/guides/verification/#preview-and-publish-a-launch-report) can send data outside the workspace when the operator enables an integration. Keep delivery disabled for untrusted clients. Any local client can request a preview and submit its token. The token binds text to a run and limits replay but does not prove human approval. Treat report text as untrusted input, review the integration destination separately and require approval in the MCP client before publication.

The [GitHub Actions check](/agent-studio/guides/verification/#check-an-approved-revision) assumes a trusted runner, workflow, approval source and local Studio service. Its environment checks detect mismatches. A pull request that can change the workflow or runner can forge those values or skip the command. Never use this check to grant untrusted code credentials, access to a persistent runner or permission to contact a deployed agent. The target label cannot attest to deployment contents. Reusing a workflow run ID protects against replay only in the same intact workspace.

[Backend plugins](/agent-studio/reference/plugins/) run with the service’s permissions. A malicious plugin can read secrets, fabricate events and contact external systems. Review packages and their dependencies before installation. Discovery reads installed declarations without importing the plugin. Every client can read manifest data. Requested permissions and setting types are self-reported and grant no isolation. Keep secrets out of all metadata. Only enable code you trust.

### A contributor changes build or publish behavior

Repository checks run on disposable hosted runners. The checked-in workflows pin Actions to commits. Only the Pages deployment job receives deployment permissions, with publication restricted to the main branch. Follow [GitHub’s secure use guidance](https://docs.github.com/en/actions/reference/security/secure-use) when changing these jobs. Review workflow changes, install hooks, generated output and dependencies before running contributor code with access to secrets. A passing automated review cannot establish that a change is safe.

## How to verify the controls

Run the [contributor checks](https://github.com/TheFancyRobot/agent-studio/blob/main/CONTRIBUTING.md) in a disposable checkout. Follow this map when reviewing a change.

| Boundary | Regression coverage |
| --- | --- |
| Requests and untrusted definitions | `tests/test_studio.py` covers request guards, project validation and citation checks. |
| Storage and recovery | `tests/test_storage.py` covers wrong keys, damaged pages, migration interruption and recovery. |
| Provider access | `tests/test_accounts.py` and `tests/test_inference_keys.py` cover replacement, redaction, overrides and removal. |
| Agent side effects | `tests/test_mocks.py` covers refusal of unsupported or partial overrides. `tests/test_pcm.py` checks redirect refusal. |
| Run verification | `tests/test_verification.py` covers launch membership, failures and incomplete verification. |

Revisit this model when a change adds a destination, credential type, evidence export, executable extension or new way to start a run. Before team deployment, define authenticated identities, organization and project isolation, permissions, audit records and retention. The [PostgreSQL permission checks](/agent-studio/reference/team-access/) run separately. The database function trusts the calling service to authenticate the principal and bind the tenant. It cannot secure requests to the local app. Keep the database owner credential out of runtime processes. Service key digests must stay inside the trusted database and service boundary. Never accept a client-supplied digest. The [operator CLI](/agent-studio/reference/team-access/#rotate-a-service-key-with-the-cli) writes service credentials to owner-only files. Protect the directory, database service configuration and SQL logs. Database logs can include the digest. Revocation cannot stop in-flight work. The local app does not accept these keys.

For a suspected compromise, stop Studio, revoke exposed provider keys, preserve evidence privately and follow the [security policy](https://github.com/TheFancyRobot/agent-studio/blob/main/SECURITY.md). Use fictional data in reproductions. This review follows the [OWASP threat modeling questions](https://community.owasp.org/Threat_Modeling).

## Team sign-in preview

The [team server](/agent-studio/reference/passkeys/) binds to loopback over TLS and has no local workspace routes. Its browser view lists readable environments. The [service permission check](/agent-studio/reference/team-access/#check-a-service-over-https) accepts a bearer key and rejects browser cookies. An operator fixes the HTTPS origin, private key file path and optional certificate authority outside the agent’s tool arguments. Anyone controlling that destination receives the service key. Keep authorization headers out of logs. The server derives the credential digest before asking PostgreSQL to evaluate the scoped grant. Use an exclusive hostname and a separate database per deployment. Cookies and WebAuthn relying party IDs span ports. Anyone operating another service on the same hostname could receive cookies. A compromised runtime or database can impersonate users. Keep the runtime database login separate from the owner, restrict TLS key access and protect database logs, configuration and backups.

An invitation permits registering a passkey for the named account. Verify the recipient independently before delivery or reset. An exposed invitation may already have registered another key. Reset the account after suspected misuse. Studio stores random handles, public credential data and digests of invitation and session tokens. Keep digests private. Runtime functions use them directly. The browser verifies with its authenticator and Studio checks user verification, origin, relying party ID, challenge and credential. No device attestation policy is enforced. Synced credentials may exist on multiple devices.

The browser session API requires same-origin JSON requests, denies embedding, and sets host-only Secure, HttpOnly, SameSite=Strict cookies. One process keeps up to 512 pending sign-ins and 512 verified invitations for two minutes. Each pool replaces its oldest challenge when full. A local client flooding sign-in requests can interrupt other sign-ins, but cannot evict a pending enrollment. Stop unwanted clients and start the interrupted request again. Restarting invalidates challenges. Sessions persist in PostgreSQL for eight hours unless revoked. The server rechecks grants on each access request. Changes cannot retract previously displayed data. Restrict this preview to a trusted test machine.

The [operator history](/agent-studio/reference/passkeys/#inspect-sign-in-history) records committed account and session changes in the same transaction. It keeps internal principal and organization IDs, the database login, relation, event, time and sequence number. It omits passkey material, labels, cookies, invitation codes and digests. A privileged owner can change or remove rows. [Request history](/agent-studio/reference/team-access/#inspect-request-decisions) attributes catalog and service permission decisions to a current credential. It keeps only known permission and scope values and excludes unknown and expired credentials. The runtime cannot read the log directly. Authorized clients can generate many entries. Monitor storage and [prune old decisions](/agent-studio/reference/team-access/#limit-request-history). [Rejected sign-in warnings](/agent-studio/reference/passkeys/#monitor-rejected-sign-ins) expose only a fixed stage or header failure. Limit log growth. A configured [retention policy](/agent-studio/reference/team-access/#apply-a-retention-policy) lets the runtime request bounded deletion of eligible rows across organizations. Only the owner controls eligibility. Shared deployment still needs abuse controls, operator alerts, operational recovery and enforcement on all team resources.

## Team project storage

[Project snapshots](/agent-studio/reference/team-projects/) use AES-256-GCM with a random 96-bit nonce for each publication. Authentication binds the encrypted source to its organization, project, environment, format and version. By default the operator holds the external symmetric key. Enabling a [catalog](/agent-studio/reference/team-projects/#show-the-published-catalog) puts the key and decrypted source in the trusted server process. A compromise there can expose source for configured organizations. The runtime database role can request the latest ciphertext through a function that checks the current credential and project read grant in the same transaction snapshot. Clients receive version, revision, scenario IDs and suite membership. IDs can contain private information and matching revisions can reveal identical definitions. This path has no public-key exchange. Scope, database login, version, insertion time and approximate data size are visible in the database. Protect exported plaintext, source files and private key backups independently.

The owner controls this database and can delete rows or restore an older snapshot. Encryption does not prevent rollback or establish which human approved a file. Keep independent records in Git and check the revision before using recovered source. Use a separate key for each deployment and organization. The operator is responsible for choosing that key when creating an environment’s first version.

## Team workers

[Team jobs](/agent-studio/reference/team-jobs/) are disabled by default. The HTTPS server accepts only a published selection and version, its revision and a job ID. A worker is a trusted program with an independent database login mapped to one environment. Its operator chooses a dedicated encrypted workspace and an explicit target. A worker can execute local code and contact providers using its own credentials. Review the exact YAML, dependencies, plugins, provider accounts and tool effects before approval. Keep worker hosts and service files private. A compromised worker can falsify its results or access local evidence. Do not share an organization key with an untrusted worker.

[Scheduled approvals](/agent-studio/reference/team-jobs/#schedule-one-worker-approval) are local to the worker. Protect its clock, encrypted workspace, target configuration and scheduler account. Approvals pin a target name, job, scope and published definition. They do not pin a remote deployment. A scheduler consumes each approval before dispatch. A restored backup may contain old approvals. Review and remove them before enabling dispatch.

The worker stages local history before committing a claim and dispatching the target. A lost connection cannot turn a claimed job back into queued work. Recovery reads local history. There is no guarantee of delivery at an external provider. A new ID, manual database edits or restoring a backup can lead to repeated actions. Reconcile provider records and stop old workers before restoring a deployment.

The server and worker use the organization’s AES-256-GCM key with independent random nonces and distinct bindings for job requests and summaries. Each binding includes scope, job ID and version. The database retains job IDs, times, scope, version, principal and service key IDs, worker login, state and payload sizes in plaintext. It stores encrypted test selections and revisions. [Outcome sharing](/agent-studio/reference/team-jobs/#set-an-organizations-sharing-policy) defaults to off. A positive retention period permits encrypted summary uploads and time-limited reads. Disabling sharing does not erase previously stored ciphertext. Call audio, conversations and full grades remain on the worker. Deleting an account session does not revoke a queued job. Remove its grants or cancel the job before pickup. Revocation does not stop a claimed job.

Job metadata and worker history persist. Expired summary ciphertext persists until manual or [opt-in automatic cleanup](/agent-studio/reference/team-jobs/#clear-expired-summaries). Restrict this preview to disposable data. Protect backups and restrict database and server logging. Capacity limits, worker evidence retention and finer sharing controls require further work.
