import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { api, type Project } from "./types";
import { Accounts } from "./Accounts";
import { Plugins } from "./Plugins";
import { Modal } from "./editor";

const roles = {
  target: "Chat target",
  caller: "Simulated caller",
  judge: "Judge",
  tts: "Caller voice",
  stt: "Reply transcription",
};
type Role = keyof typeof roles;
type Props = { project: Project; update: (p: Project) => void };

export function Settings({
  project,
  update,
  close,
  children,
}: Props & { close: () => void; children: ReactNode }) {
  const [section, select] = useState("Integrations");
  const [editing, edit] = useState<Role>();
  const [message, report] = useState("");
  const opener = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (editing === undefined) opener.current?.focus();
  }, [editing]);
  const storage = {
    file: "Private key file",
    passphrase: "Startup passphrase",
    keyring: "OS key store",
    plaintext: "Plaintext",
  }[project.unlock_mode];
  function done(status = "") {
    edit(undefined);
    report(status);
  }
  return (
    <Modal title="Settings" close={close} page>
      <div className="max-w-5xl mx-auto grid md:grid-cols-[12rem_minmax(0,1fr)] gap-5 md:gap-12 px-4 md:px-8 py-5 md:py-9">
        <nav
          aria-label="Settings"
          className="grid grid-cols-2 md:flex md:flex-col gap-1"
        >
          {["Integrations", "Security", "Preferences", "Plugins"].map(
            (name) => (
              <button
                key={name}
                aria-current={section === name ? "page" : undefined}
                className={
                  "btn btn-sm justify-start " +
                  (section === name ? "btn-primary" : "btn-ghost")
                }
                onClick={() => {
                  opener.current = null;
                  select(name);
                  edit(undefined);
                  report("");
                }}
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
            <Security project={project} update={update} storage={storage} />
          ) : (
            <>
              <div className="flex flex-wrap justify-between gap-2 items-center">
                <h2>Integrations</h2>
                <button
                  className={
                    "btn btn-sm " +
                    (project.encrypted ? "btn-ghost" : "btn-warning")
                  }
                  onClick={() => select("Security")}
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
                    <button className="link" onClick={() => select("Security")}>
                      Review storage options
                    </button>
                  )}
                </p>
              )}
              {project.speech_issue && (
                <p role="alert" className="text-warning">
                  {project.speech_issue}
                </p>
              )}
              {project.credentials_enabled && (
                <>
                  <p className="muted">
                    Configure each role separately. Environment settings take
                    precedence.
                  </p>
                  {message && <p role="status">{message}</p>}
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
                                <div className="flex items-center gap-3 justify-between">
                                  <div className="min-w-0">
                                    <strong>{roles[role]}</strong>
                                    <p className="muted">
                                      {managed
                                        ? "Managed by server" +
                                          (saved
                                            ? " · Saved settings inactive"
                                            : "")
                                        : saved
                                          ? [
                                              saved.provider,
                                              saved.model,
                                              saved.voice,
                                            ]
                                              .filter(Boolean)
                                              .join(" · ")
                                          : "Not configured"}
                                    </p>
                                  </div>
                                  {(!managed || saved) && (
                                    <button
                                      className={
                                        editing === role
                                          ? "hidden"
                                          : "btn btn-sm"
                                      }
                                      aria-expanded={editing === role}
                                      aria-label={
                                        (saved ? "Manage " : "Configure ") +
                                        roles[role]
                                      }
                                      onClick={(e) => {
                                        opener.current = e.currentTarget;
                                        report("");
                                        edit(role);
                                      }}
                                    >
                                      {saved ? "Manage" : "Configure"}
                                    </button>
                                  )}
                                </div>
                                {editing === role && (
                                  <IntegrationForm
                                    key={saved?.revision ?? ""}
                                    role={role}
                                    project={project}
                                    update={update}
                                    done={done}
                                  />
                                )}
                              </div>
                            );
                          })}
                      </div>
                    </section>
                  ))}
                </>
              )}
              <Accounts project={project} update={update} />
            </>
          )}
        </div>
      </div>
    </Modal>
  );
}

function Security({ project, update, storage }: Props & { storage: string }) {
  const [error, fail] = useState("");
  const [busy, lock] = useState(false);
  async function change(enabled: boolean) {
    lock(true);
    fail("");
    try {
      await api("settings/plaintext", { enabled });
      update(await api<Project>("project"));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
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
          <p className="muted">
            Credentials, history and recordings are encrypted together. To set
            or change the startup passphrase, stop Studio and run{" "}
            <code>agent-studio set-passphrase</code> in your workspace.
          </p>
        ) : (
          <>
            <p className="text-warning" id="plain-risk">
              Anyone with these files or backups can read and use saved API
              keys. Only use disposable test credentials. Turning this off does
              not erase previous copies.
            </p>
            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                className="toggle toggle-warning"
                checked={project.credentials_enabled}
                disabled={busy}
                aria-describedby="plain-risk"
                onChange={(e) => void change(e.target.checked)}
              />
              Allow plaintext credential storage
            </label>
            {error && (
              <p role="alert" className="text-error">
                {error}
              </p>
            )}
          </>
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
  update,
  role,
  done,
}: Props & { role: Role; done: (message?: string) => void }) {
  const saved = project.integrations[role];
  const managed = project.managed_roles.includes(role);
  const tts = role === "tts";
  const audio = tts || role === "stt";
  const options = tts
    ? speech
    : audio
      ? { ...speech, openai: "OpenAI" }
      : models;
  const original = saved?.provider ?? "";
  const initial = httpEndpoint.test(original)
    ? "local"
    : original.split(":")[0];
  const [provider, choose] = useState(initial || (audio ? "local" : "ollama"));
  const [removing, remove] = useState(managed);
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
  const device = provider === "apple" || provider === "wyoming";
  const custom = provider === "local";
  const azure = provider === "azure";
  const regional = azure || provider === "bedrock";
  const originalValues = provider === initial ? saved : undefined;
  async function save(form: HTMLFormElement) {
    lock(true);
    fail("");
    const data = new FormData(form);
    const endpoint = String(data.get("endpoint")).trim();
    if (
      !removing &&
      ((custom && !httpEndpoint.test(endpoint)) ||
        (provider === "wyoming" && !endpoint.startsWith("wyoming://")))
    ) {
      fail(
        custom
          ? "Enter a base URL starting with http:// or https://."
          : "Enter a loopback wyoming:// address.",
      );
      lock(false);
      return;
    }
    const ref = { role, revision: saved?.revision ?? "" };
    try {
      if (removing) await api("integrations/remove", ref);
      else
        await api(
          "integrations",
          {
            ...ref,
            provider: regional
              ? provider + ":" + data.get("location")
              : custom || provider === "wyoming"
                ? endpoint
                : provider,
            model: data.get("model") ?? "",
            voice: data.get("voice") ?? "",
            key: data.get("key") ?? "",
          },
          "POST",
          !project.encrypted,
        );
      form.reset();
      if (!form.isConnected) return;
      done(
        roles[role] +
          (removing ? " removed." : " saved. Access has not been verified."),
      );
      update(await api<Project>("project"));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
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
            Remove {saved?.provider} from this role? This can disable dependent
            tests. Revoke any old key with the provider.
          </p>
        ) : (
          <>
            <label className="field">
              Provider
              <select
                autoFocus
                className="select"
                value={provider}
                onChange={(e) => {
                  choose(e.target.value);
                  fail("");
                }}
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
                    defaultValue={originalValues?.provider.split(":")[1]}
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
                    defaultValue={
                      originalValues?.provider ??
                      (custom
                        ? "http://127.0.0.1:8080/v1"
                        : "wyoming://127.0.0.1:10300")
                    }
                  />
                </label>
              )}
              {custom && (
                <p id="endpoint-help" className="muted">
                  HTTP sends API keys and test data without transport
                  encryption.
                </p>
              )}
              {!(tts && device) && (
                <label className="field">
                  {device
                    ? "Locale (optional)"
                    : azure
                      ? "Deployment name"
                      : "Model ID"}
                  <input
                    name="model"
                    className="input"
                    required={!device}
                    defaultValue={originalValues?.model}
                    placeholder={
                      device
                        ? "en-US"
                        : provider === "synthetic"
                          ? "hf:organization/model"
                          : undefined
                    }
                  />
                </label>
              )}
              {tts && provider !== "deepgram" && (
                <label className="field">
                  Voice ID{device ? " (optional)" : ""}
                  <input
                    name="voice"
                    className="input"
                    required={!device}
                    defaultValue={originalValues?.voice}
                  />
                </label>
              )}
              {!device && provider !== "ollama" && (
                <label className="field">
                  API key{custom ? " (optional)" : ""}
                  <input
                    type="password"
                    className="input"
                    name="key"
                    required={!custom}
                    maxLength={4096}
                    autoComplete="new-password"
                  />
                </label>
              )}
            </div>
            <p className="muted">
              {saved ? "Re-enter any key you want to keep. " : ""}Saving
              replaces this role without contacting the provider. Anyone who can
              run tests here can use it.
            </p>
            {!project.encrypted && (
              <p className="text-warning">Saved in plaintext.</p>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="text-error">
            {error}
          </p>
        )}
        <div className="flex gap-2 flex-wrap">
          <button
            type="button"
            autoFocus={removing}
            className="btn btn-sm"
            onClick={() => done()}
          >
            Cancel
          </button>
          <button
            className={"btn btn-sm " + (removing ? "btn-error" : "btn-primary")}
          >
            {removing ? "Confirm removal" : "Save integration"}
          </button>
          {saved && !removing && (
            <button
              type="button"
              className="btn btn-ghost btn-sm text-error ml-auto"
              onClick={() => {
                fail("");
                remove(true);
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
