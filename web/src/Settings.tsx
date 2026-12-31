import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { api, type Project } from "./types";
import { Accounts, InferenceKey } from "./Accounts";
import { Plugins } from "./Plugins";
import { Modal } from "./editor";
import { ModelPicker } from "./ModelPicker";

import {
  accountName,
  keyEdit,
  keyName,
  roles,
  useSettingsEdit,
  type Edit,
  type Editor,
  type Role,
} from "./settingsEdit";
type Props = { project: Project; update: (p: Project) => void };

function serverSource(project: Project, role: Role) {
  const model =
    role === "judge" || role === "caller" ? project[role] : undefined;
  const preset = project.inference_keys[role];
  if (preset?.provider)
    return [
      preset.provider,
      preset.model,
      preset.active ? "Workspace key" : "Key required",
    ]
      .filter(Boolean)
      .join(" · ");
  if (model)
    return [model.host, model.plugin, model.model].filter(Boolean).join(" · ");
  if (role === "target") {
    const version = project.targets.chat?.version;
    if (!version) return;
    // Built-in chat stores the public model identity as its adapter version.
    try {
      const { model, host, plugin } = JSON.parse(version);
      if (typeof model === "string")
        return [host, plugin, model].filter(Boolean).join(" · ");
    } catch {
      // Plugin versions can be plain text.
    }
    return "Chat adapter · " + version;
  }
  if (role === "tts" || role === "stt") {
    const profiles = Object.values(project.targets).find(
      (t) => t.speech?.[role]?.length,
    )?.speech[role];
    return profiles
      ?.map((p) => [p.name, p.provider, p.model].filter(Boolean).join(" · "))
      .join(", ");
  }
}

function roleEdit(project: Project, role: Role): Edit {
  return {
    kind: "role",
    role,
    saved: project.integrations[role],
    managed: project.managed_roles.includes(role),
  };
}

export function Settings({
  project,
  update,
  close,
  children,
  initialKey,
  refreshSettings,
}: Props & {
  refreshSettings: () => Promise<void>;
  close: () => void;
  children: ReactNode;
  initialKey?: string;
}) {
  const [section, select] = useState(
    initialKey && !project.credentials_enabled ? "Security" : "Integrations",
  );
  const editor = useSettingsEdit(project, refreshSettings, initialKey);
  const { active, receipt, busy, stale, discard } = editor;
  const editing = active?.kind === "role" ? active.role : undefined;
  const review = receipt?.transcription;
  // Each role shows its own missing or inactive key next to the fix.
  const shownInRole =
    project.credentials_enabled && section === "Integrations"
      ? Object.entries(project.inference_keys)
          .filter(([, slot]) => !slot.active)
          .map(([id]) => {
            const [kind, name] = id.split(".");
            return roles[kind as Role] + (name ? " · " + name : "");
          })
      : [];
  const warnings = project.settings_issues.filter(
    (issue) =>
      !shownInRole.some(
        (title) =>
          issue.startsWith(title + " needs an API key.") ||
          issue.startsWith(title + " has an inactive key."),
      ),
  );
  function navigate(name: string) {
    editor.leave(() => select(name));
  }
  function configure(role: Role) {
    if (editing === role) {
      document.getElementById("role-provider-" + role)?.focus();
      return;
    }
    editor.open(roleEdit(project, role));
  }
  const storage = {
    file: "Private key file",
    passphrase: "Startup passphrase",
    keyring: "OS key store",
    plaintext: "Plaintext",
  }[project.unlock_mode];
  const transcription = (
    <TranscriptionSetup
      key={project.integrations.stt?.revision}
      project={project}
      update={update}
      review={!!review && review === project.integrations.stt?.revision}
    />
  );
  return (
    <Modal title="Settings" close={() => editor.leave(close)} busy={busy} page>
      {discard && (
        <Modal
          title="Discard unsaved changes?"
          close={() => editor.setDiscard(undefined)}
        >
          <div className="p-5 space-y-4">
            <p>
              Leaving this form clears your edits, including any key you
              entered.
            </p>
            <div className="flex flex-wrap gap-2 justify-end">
              <button
                className="btn"
                autoFocus
                onClick={() => editor.setDiscard(undefined)}
              >
                Stay
              </button>
              <button
                className="btn btn-error"
                onClick={() => {
                  editor.setDiscard(undefined);
                  discard();
                }}
              >
                Discard changes
              </button>
            </div>
          </div>
        </Modal>
      )}
      {receipt && (
        <div
          role="status"
          className="shrink-0 px-4 py-2 text-sm bg-base-200 wrap-anywhere"
        >
          <div className="max-w-5xl mx-auto flex flex-wrap items-center gap-2">
            <span>{receipt.message}</span>
            {stale && (
              <>
                <span>
                  Couldn’t refresh settings and targets. The list may be out of
                  date.
                </span>
                <button
                  className="btn btn-sm"
                  id="refresh-settings"
                  disabled={busy}
                  onClick={() => void editor.refresh()}
                >
                  {busy ? "Refreshing…" : "Refresh status"}
                </button>
              </>
            )}
          </div>
        </div>
      )}
      <div
        role="status"
        aria-label="Configuration warnings"
        className="shrink-0 max-h-[22dvh] overflow-y-auto bg-warning/10 text-sm wrap-anywhere empty:hidden"
      >
        {warnings.length > 0 && (
          <div className="max-w-5xl mx-auto flex items-start gap-2 px-4 md:px-8 py-2">
            <TriangleAlert className="text-warning mt-0.5" aria-hidden="true" />
            <ul className="space-y-1">
              {warnings.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="w-full max-w-5xl mx-auto overflow-y-auto scroll-py-2 grid md:grid-cols-[12rem_minmax(0,1fr)] gap-5 md:gap-12 px-4 md:px-8 py-5 md:py-9">
        <nav
          aria-label="Settings"
          className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,8rem),1fr))] md:flex md:flex-col gap-1"
        >
          {["Integrations", "Security", "Preferences", "Plugins"].map(
            (name) => (
              <button
                key={name}
                aria-current={section === name ? "page" : undefined}
                className={
                  "btn btn-sm justify-start " +
                  "btn-ghost" +
                  (section === name ? " selected" : "")
                }
                disabled={busy || stale}
                onClick={() => navigate(name)}
              >
                {name}
              </button>
            ),
          )}
        </nav>
        <div className="min-w-0 space-y-5 pb-8">
          {section === "Preferences" ? (
            children
          ) : section === "Plugins" ? (
            <Plugins />
          ) : section === "Security" ? (
            <Security
              project={project}
              editor={editor}
              storage={storage}
              open={(draft) => editor.open(draft, () => select("Integrations"))}
            />
          ) : (
            <fieldset
              disabled={busy || stale}
              className="min-w-0 space-y-5"
              onChangeCapture={({ target }) => {
                if (
                  target instanceof HTMLInputElement &&
                  target.role === "combobox"
                )
                  return;
                editor.markDirty(target);
              }}
            >
              <div className="flex flex-wrap justify-between gap-2 items-center">
                <h2>Integrations</h2>
                <button
                  className={
                    "btn btn-sm " +
                    (project.encrypted ? "btn-ghost" : "btn-warning")
                  }
                  onClick={() => navigate("Security")}
                >
                  {project.encrypted ? "Encrypted · " : ""}
                  {storage}
                </button>
              </div>
              {!project.encrypted && (
                <p className="text-warning">
                  Anyone with the workspace files can read its history and saved
                  credentials.{" "}
                  {!project.credentials_enabled && (
                    <button
                      className="link"
                      onClick={() => navigate("Security")}
                    >
                      Review storage options
                    </button>
                  )}
                </p>
              )}
              {!project.credentials_enabled && transcription}
              {project.credentials_enabled && (
                <>
                  <p className="muted">
                    Configure each role separately. Environment settings take
                    precedence.
                  </p>

                  {(["Models", "Speech"] as const).map((group, i) => (
                    <section
                      key={group}
                      aria-label={group}
                      className="space-y-2"
                    >
                      <h3>{group}</h3>
                      <div className="border border-base-300 rounded-box divide-y divide-base-300">
                        {(Object.keys(roles) as Role[])
                          .filter(
                            (role) =>
                              ["tts", "stt"].includes(role) === Boolean(i),
                          )
                          .map((role) => {
                            const saved = project.integrations[role];
                            const managed =
                              project.managed_roles.includes(role);
                            return (
                              <div
                                key={role}
                                className="p-3 sm:p-4 space-y-3 wrap-anywhere"
                              >
                                <div className="flex flex-wrap items-center gap-3 justify-between">
                                  <div className="min-w-0">
                                    <strong
                                      tabIndex={-1}
                                      id={"role-heading-" + role}
                                    >
                                      {roles[role]}
                                    </strong>
                                    {managed && (
                                      <p className="muted">
                                        Managed by server ·{" "}
                                        {serverSource(project, role) ||
                                          "Contact the server operator for connection details"}
                                      </p>
                                    )}
                                    {saved ? (
                                      <>
                                        <p className="muted">
                                          {managed
                                            ? "Inactive saved settings · "
                                            : ""}
                                          {[
                                            saved.provider,
                                            saved.model,
                                            saved.voice,
                                          ]
                                            .filter(Boolean)
                                            .join(" · ")}
                                        </p>
                                        {!managed && (
                                          <p className="muted text-sm">
                                            Saved ·{" "}
                                            {i ? "Service access" : "Inference"}{" "}
                                            not verified by saving
                                          </p>
                                        )}
                                      </>
                                    ) : (
                                      !managed && (
                                        <p className="muted">Not configured</p>
                                      )
                                    )}
                                  </div>
                                  {(!managed || saved) && editing !== role && (
                                    <button
                                      id={"role-" + role}
                                      className="btn btn-sm h-auto min-h-8"
                                      aria-label={
                                        (managed
                                          ? "Remove inactive settings for "
                                          : saved
                                            ? "Manage "
                                            : "Configure ") + roles[role]
                                      }
                                      onClick={() => configure(role)}
                                    >
                                      {managed
                                        ? "Remove inactive settings"
                                        : saved
                                          ? "Manage"
                                          : "Configure"}
                                    </button>
                                  )}
                                </div>
                                {active?.kind === "role" &&
                                  editing === role && (
                                    <IntegrationForm
                                      key={
                                        role + (active.remove ? "-remove" : "")
                                      }
                                      project={project}
                                      editor={editor}
                                      draft={active}
                                    />
                                  )}
                                {Object.entries(project.inference_keys)
                                  .filter(([id]) => id.split(".")[0] === role)
                                  .map(([id, slot]) => (
                                    <InferenceKey
                                      key={id}
                                      encrypted={project.encrypted}
                                      role={id}
                                      settings={slot}
                                      editor={editor}
                                    />
                                  ))}
                                {role === "stt" &&
                                  editing !== role &&
                                  transcription}
                              </div>
                            );
                          })}
                      </div>
                    </section>
                  ))}
                </>
              )}
              <Accounts
                project={project}
                editor={editor}
                configure={configure}
              />
            </fieldset>
          )}
        </div>
      </div>
    </Modal>
  );
}

type Setup = NonNullable<Project["transcription_setup"]>[number];

function TranscriptionSetup({
  project,
  update,
  review,
}: Props & { review: boolean }) {
  const [pending, setPending] = useState<Setup>();
  const [error, fail] = useState("");
  const [started, setStarted] = useState<number>();
  const notice = useRef<HTMLElement>(null);
  const offers = project.transcription_setup ?? [];
  const busy = pending ?? offers.find((offer) => offer.action === "busy");
  useLayoutEffect(() => {
    if (review && notice.current) {
      notice.current.focus({ preventScroll: true });
      notice.current.closest("details")?.scrollIntoView({ block: "center" });
    }
  }, [review]);

  async function approve({ action, port }: Setup) {
    setPending({ action, port });
    fail("");
    try {
      update(
        await api<Project>("integrations/transcription", {
          integration_revision: project.integration_revision,
          port,
          action,
          approved: true,
        }),
      );
      setStarted(port);
    } catch (e) {
      fail((e as Error).message);
      // A component may have finished installing before the request failed.
      await api<Project>("project?settings=true").then(update, () => {});
    } finally {
      setPending(undefined);
    }
  }

  if (busy)
    return (
      <p role="status">
        {busy.action === "install"
          ? "Installing Faster Whisper and downloading missing model files"
          : busy.action === "start"
            ? "Starting Faster Whisper"
            : "Setting up Faster Whisper"}{" "}
        on port {busy.port}…
      </p>
    );
  if (!offers.length && !started && !error) return null;
  return (
    <div className="space-y-2">
      {started && !offers.some(({ port }) => port === started) && (
        <p role="status" className="text-success">
          Wyoming transcription is ready on port {started}.
        </p>
      )}
      {error && (
        <p role="alert" tabIndex={-1} autoFocus className="text-error">
          {error}
        </p>
      )}
      {offers.map(({ port, action }) => (
        <details
          key={port + action}
          open
          aria-labelledby={"setup-" + port}
          className="bg-base-200 rounded-box p-3 space-y-2"
        >
          <summary
            ref={notice}
            id={"setup-" + port}
            className="cursor-pointer font-semibold"
            aria-describedby={"disclosure-" + port}
          >
            Use Faster Whisper on port {port}?
          </summary>
          <p id={"disclosure-" + port}>
            {action === "install" &&
              "If needed, Studio uses uv to install Faster Whisper and its dependencies from PyPI and downloads Systran’s base model from Hugging Face (148 MB plus packages). "}
            Studio starts English transcription locally on your CPU now and at
            startup. Faster Whisper may create temporary WAV files.
            {action === "start" &&
              " Not now defers this start until you restart Studio."}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              className="btn btn-sm"
              onClick={(event) => {
                const details = event.currentTarget.closest("details")!;
                details.open = false;
                details.querySelector("summary")?.focus();
                fail("");
              }}
            >
              Not now
            </button>
            <button
              className="btn btn-sm btn-primary"
              aria-describedby={`setup-${port} disclosure-${port}`}
              onClick={() => void approve({ action, port })}
            >
              {action === "install"
                ? "Install and start"
                : "Start Faster Whisper"}
            </button>
          </div>
        </details>
      ))}
    </div>
  );
}

function Security({
  project,
  editor,
  storage,
  open,
}: {
  project: Project;
  editor: Editor;
  storage: string;
  open: (item: Edit) => void;
}) {
  const records = [
    ...Object.keys(project.integrations).map((name) => ({
      label: roles[name as Role] + " settings",
      draft: roleEdit(project, name as Role),
    })),
    ...Object.entries(project.inference_keys)
      .filter(([, slot]) => !!slot.revision)
      .map(([role, slot]) => ({
        label: keyName(role) + " · saved key",
        draft: { ...keyEdit(role, slot), remove: true } as Edit,
      })),
    ...project.accounts.map((account) => ({
      label: accountName(account) + " account",
      draft: { kind: "account", account, remove: true } as Edit,
    })),
  ];
  const blocked = project.credentials_enabled && records.length > 0;
  const { busy, stale, error } = editor;
  function change(setting: "plaintext" | "keychain-prompt", enabled: boolean) {
    void editor.save(async () => {
      await api("settings/" + setting, { enabled });
      const name =
        setting === "plaintext" ? "Plaintext storage" : "Keychain prompt";
      return { message: name + (enabled ? " enabled." : " disabled.") };
    });
  }
  return (
    <>
      <h2>Security</h2>
      <div className="space-y-3">
        <h3>Workspace storage</h3>
        <p>
          {storage} · {project.encrypted ? "Encrypted" : "Unencrypted"}
        </p>
        {project.encrypted ? (
          <>
            <p className="muted">
              Credentials, history and recordings are encrypted together.
            </p>
            <h4 className="font-medium">
              {project.unlock_mode === "passphrase"
                ? "Change the startup passphrase"
                : "Set a startup passphrase"}
            </h4>
            <ol className="list-decimal pl-5 space-y-2">
              <li>
                {project.unlock_mode === "file"
                  ? "Keep STUDIO_KEY_FILE set to the original key."
                  : project.unlock_mode === "keyring"
                    ? "Use the same OS account with its key store unlocked."
                    : "Have your current passphrase ready, even if Studio unlocks automatically."}
              </li>
              <li>
                For a browser-opened workspace, match its ID in{" "}
                <code>ags workspace list</code> to identify the checkout. Never
                paste a JSON path into a shell.
              </li>
              <li>
                Choose Close workspace or stop its service, then{" "}
                <a
                  className="link"
                  href="https://thefancyrobot.github.io/agent-studio/guides/encryption/#back-up-and-recover"
                  rel="noreferrer"
                  target="_blank"
                >
                  back up the recovery key
                </a>
                .
              </li>
              <li>
                Run <code>agent-studio set-passphrase .</code> from the verified
                workspace folder. In Bash or zsh you can replace the final dot
                with the path after “Opening workspace at” in the startup
                terminal, including all quotes.
              </li>
              {project.unlock_mode === "file" && (
                <li>
                  Unset STUDIO_KEY_FILE before restarting to test the
                  passphrase.
                </li>
              )}
            </ol>
          </>
        ) : (
          <>
            <p className="text-warning" id="plain-risk">
              Anyone with these files or backups can read and use saved API
              keys. Use disposable test credentials. Turning storage off stops
              future credential writes. It does not encrypt existing files,
              erase backups or revoke provider keys.
            </p>
            {blocked && (
              <div className="space-y-2">
                <p id="cleanup">
                  Remove these saved records before turning storage off. Migrate
                  to an encrypted workspace to keep them.
                </p>
                <ul aria-label="Saved records" className="space-y-2">
                  {records.map(({ label, draft }) => (
                    <li key={label}>
                      <button
                        className="link text-left wrap-anywhere"
                        onClick={() => open(draft)}
                      >
                        Review {label}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <label className="flex items-center gap-3 cursor-pointer">
              <input
                id="storage-preference"
                type="checkbox"
                className="toggle toggle-warning"
                checked={project.credentials_enabled}
                disabled={busy || stale || blocked}
                aria-describedby={blocked ? "plain-risk cleanup" : "plain-risk"}
                onChange={(e) => change("plaintext", e.target.checked)}
              />
              Allow plaintext credential storage
            </label>
          </>
        )}
        {project.unlock_mode === "passphrase" && (
          <div className="space-y-2">
            <label className="flex items-start gap-3 cursor-pointer">
              <input
                id="storage-preference"
                type="checkbox"
                className="toggle toggle-primary shrink-0"
                checked={project.keychain_prompt === true}
                disabled={busy || stale || project.keychain_prompt === null}
                aria-describedby="keychain-help"
                onChange={(e) => change("keychain-prompt", e.target.checked)}
              />
              Ask to save this workspace’s passphrase in the system keychain
            </label>
            <p id="keychain-help" className="muted">
              {project.keychain_prompt === null
                ? "The server disabled this prompt with STUDIO_KEYCHAIN_PROMPT."
                : "Only the terminal offers to save a passphrase. The browser can use a saved one."}{" "}
              Turning this off keeps any saved passphrase and automatic unlock.
            </p>
          </div>
        )}
        {error && (
          <p
            role="alert"
            id="settings-edit-error"
            tabIndex={-1}
            className="text-error"
          >
            {error}
          </p>
        )}
        <a
          className="link inline-block"
          href="https://thefancyrobot.github.io/agent-studio/guides/encryption/"
          rel="noreferrer"
          target="_blank"
        >
          Storage options, migration and recovery
        </a>
      </div>
    </>
  );
}

const models = {
  ollama: "Ollama",
  local: "OpenAI-compatible endpoint",
  openai: "OpenAI",
  anthropic: "Anthropic",
  gemini: "Gemini",
  synthetic: "Synthetic",
  azure: "Azure OpenAI",
  bedrock: "Amazon Bedrock",
};
const speech = {
  apple: "Apple (macOS)",
  local: "OpenAI-compatible endpoint",
  wyoming: "Wyoming",
  deepgram: "Deepgram",
  elevenlabs: "ElevenLabs",
};

const httpEndpoint = /^https?:\/\//i;

function IntegrationForm({
  project,
  editor,
  draft,
}: {
  project: Project;
  editor: Editor;
  draft: Extract<Edit, { kind: "role" }>;
}) {
  const { role, saved, managed } = draft;
  const { error, fail, busy } = editor;
  const tts = role === "tts";
  const audio = tts || role === "stt";
  const options: Record<string, string> = tts
    ? speech
    : audio
      ? { ...speech, openai: "OpenAI" }
      : models;
  const original = saved?.provider ?? "";
  const initial = httpEndpoint.test(original)
    ? "local"
    : original.split(":")[0];
  const [provider, choose] = useState(initial || (audio ? "local" : "ollama"));
  const [endpoint, setEndpoint] = useState(
    initial === "local" || initial === "wyoming" ? original : "",
  );
  const [location, setLocation] = useState(original.split(":")[1] ?? "");
  const [key, setKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const removing = managed || draft.remove;
  const device = provider === "apple" || provider === "wyoming";
  const custom = provider === "local";
  const azure = provider === "azure";
  const regional = azure || provider === "bedrock";
  const base = endpoint.trim();
  const httpOrigin =
    httpEndpoint.test(base) && URL.canParse(base) ? new URL(base).origin : "";
  const lookupTarget = custom
    ? httpOrigin || "the base URL above"
    : options[provider];
  const destination = regional
    ? `${provider}:${location.trim()}`
    : custom || provider === "wyoming"
      ? base
      : provider;
  const originalValues = destination === original ? saved : undefined;
  const hasSavedKey = !!originalValues?.has_key;
  const keepKey = hasSavedKey && !clearKey && !key;
  const ready =
    !removing &&
    !device &&
    (!custom || !!httpOrigin) &&
    (!regional || !!location.trim()) &&
    (custom || provider === "ollama" || !!key || keepKey);

  function changeProvider(value: string) {
    choose(value);
    setEndpoint(
      value === initial && (value === "local" || value === "wyoming")
        ? original
        : value === "wyoming"
          ? "wyoming://127.0.0.1:10300"
          : "",
    );
    setLocation(value === initial ? (original.split(":")[1] ?? "") : "");
    setKey("");
    setClearKey(false);
    fail("");
  }
  async function save(form: HTMLFormElement) {
    fail("");
    const data = new FormData(form);
    if (
      !removing &&
      ((custom && !httpOrigin) ||
        (provider === "wyoming" && !base.startsWith("wyoming://")))
    ) {
      fail(
        custom
          ? "Enter a base URL starting with http:// or https://."
          : "Enter a loopback wyoming:// address.",
      );

      return;
    }
    const ref = { role, revision: saved?.revision ?? "" };
    await editor.save(async () => {
      let result;
      if (removing) await api("integrations/remove", ref);
      else
        result = await api<{ revision: string }>(
          "integrations",
          {
            ...ref,
            provider: destination,
            model: data.get("model") ?? "",
            voice: data.get("voice") ?? "",
            key,
            use_saved_key: keepKey,
          },
          "POST",
          !project.encrypted,
        );
      return {
        message: roles[role] + (removing ? " removed." : " saved."),
        transcription: role === "stt" ? result?.revision : undefined,
      };
    });
  }
  return (
    <form
      autoComplete="off"
      onSubmit={(e) => {
        e.preventDefault();
        void save(e.currentTarget);
      }}
    >
      <fieldset className="space-y-3 min-w-0" disabled={busy}>
        {removing ? (
          <p>
            {managed ? (
              <>
                {roles[role]} will keep using the server connection. Only the
                inactive saved settings for {saved?.provider} will be removed.
                Ask the server operator to change the active connection.
              </>
            ) : (
              <>
                Remove {saved?.provider} from this role? This can disable
                dependent tests.
              </>
            )}{" "}
            Revoke any old key with the provider.
          </p>
        ) : (
          <>
            <label className="field">
              Provider
              <select
                id={"role-provider-" + role}
                autoFocus
                className="select"
                value={provider}
                onChange={(e) => changeProvider(e.target.value)}
              >
                {Object.entries(options).map(([id, title]) => (
                  <option value={id} key={id}>
                    {title}
                  </option>
                ))}
              </select>
            </label>
            <div key={provider} className="space-y-3">
              {regional && (
                <label className="field">
                  {azure ? "Resource name" : "AWS region"}
                  <input
                    name="location"
                    className="input"
                    required
                    value={location}
                    onChange={(e) => {
                      setLocation(e.target.value);
                      setKey("");
                      setClearKey(false);
                    }}
                  />
                </label>
              )}
              {(custom || provider === "wyoming") && (
                <label className="field">
                  {custom ? "Base URL" : "Wyoming address"}
                  <input
                    name="endpoint"
                    className="input"
                    required
                    aria-describedby={custom ? "endpoint-help" : undefined}
                    placeholder={
                      custom ? "http://127.0.0.1:8080/v1" : undefined
                    }
                    value={endpoint}
                    onChange={(e) => {
                      setEndpoint(e.target.value);
                      setKey("");
                      setClearKey(false);
                    }}
                  />
                </label>
              )}
              {custom && (
                <p id="endpoint-help" className="muted">
                  HTTP sends API keys and test data without transport
                  encryption.
                </p>
              )}
              {!device && (
                <p id="lookup-help" className="muted">
                  {azure ? (
                    "This key can’t list Azure deployments. Enter the deployment name."
                  ) : (
                    <>
                      Load models contacts <strong>{lookupTarget}</strong>
                      {keepKey
                        ? " with your saved API key"
                        : provider !== "ollama" &&
                          " with any API key you enter"}
                      . It saves nothing. You can also enter a model ID
                      directly.
                    </>
                  )}
                </p>
              )}
              {!device && provider !== "ollama" && (
                <label className="field">
                  API key{custom ? " (optional)" : ""}
                  <input
                    type="password"
                    className="input"
                    name="key"
                    aria-describedby="lookup-help"
                    required={!custom && !keepKey}
                    maxLength={4096}
                    autoComplete="new-password"
                    placeholder={keepKey ? "Saved API key" : undefined}
                    value={key}
                    onChange={(e) => setKey(e.target.value)}
                  />
                </label>
              )}
              {custom && hasSavedKey && !key && (
                <label className="flex gap-2 items-start">
                  <input
                    className="checkbox checkbox-sm"
                    type="checkbox"
                    checked={clearKey}
                    onChange={(e) => setClearKey(e.target.checked)}
                  />
                  Remove saved API key
                </label>
              )}
              {device ? (
                !tts && (
                  <label className="field">
                    {provider === "wyoming"
                      ? "Model name (optional)"
                      : "Locale (optional)"}
                    <input
                      key={destination}
                      name="model"
                      className="input"
                      defaultValue={originalValues?.model}
                      placeholder={provider === "apple" ? "en-US" : undefined}
                    />
                    {provider === "wyoming" && (
                      <span className="muted">
                        Leave blank for local Faster Whisper (English). Only
                        enter a name if your Wyoming server needs one.
                      </span>
                    )}
                  </label>
                )
              ) : (
                <ModelPicker
                  onSelect={editor.markDirty}
                  key={destination}
                  role={role}
                  provider={destination}
                  revision={saved?.revision ?? ""}
                  apiKey={key}
                  keepKey={keepKey}
                  ready={ready}
                  initial={originalValues?.model}
                  azure={azure}
                />
              )}
              {tts && provider !== "deepgram" && (
                <label className="field">
                  Voice ID{device ? " (optional)" : ""}
                  <input
                    key={destination}
                    name="voice"
                    className="input"
                    required={!device}
                    defaultValue={originalValues?.voice}
                  />
                </label>
              )}
            </div>
            <p className="muted">
              Anyone who can run tests here can use this integration.
            </p>
            {!project.encrypted && (
              <p className="text-warning">Saved in plaintext.</p>
            )}
          </>
        )}
        {error && (
          <p
            role="alert"
            id="settings-edit-error"
            tabIndex={-1}
            className="text-error"
          >
            <strong>{roles[role]} · </strong>
            {error}
          </p>
        )}
        <div className="flex gap-2 flex-wrap">
          <button
            type="button"
            autoFocus={removing}
            className="btn btn-sm"
            onClick={editor.finish}
          >
            Cancel
          </button>
          <button
            className={"btn btn-sm " + (removing ? "btn-error" : "btn-primary")}
          >
            {busy
              ? removing
                ? "Removing…"
                : "Saving…"
              : removing
                ? "Confirm removal"
                : "Save integration"}
          </button>
          {saved && !removing && (
            <button
              type="button"
              className="btn btn-ghost btn-sm enabled:text-error ml-auto"
              onClick={() => {
                editor.open({ ...draft, remove: true });
              }}
            >
              Remove
            </button>
          )}
        </div>
      </fieldset>
    </form>
  );
}
