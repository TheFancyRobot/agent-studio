import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { api, type Project } from "./types";
import { Accounts } from "./Accounts";
import { Plugins } from "./Plugins";
import { Modal } from "./editor";
import { ModelPicker } from "./ModelPicker";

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
  const [review, setReview] = useState<string>();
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
  function done(status = "", savedTranscription?: string) {
    edit(undefined);
    report(status);
    setReview(savedTranscription);
  }
  const transcription = (
    <TranscriptionSetup
      key={project.integrations.stt?.revision}
      project={project}
      update={update}
      review={!!review && review === project.integrations.stt?.revision}
    />
  );
  return (
    <Modal title="Settings" close={close} page>
      <div
        role="status"
        aria-label="Configuration warnings"
        className="shrink-0 max-h-[22dvh] overflow-y-auto bg-warning/10 text-sm wrap-anywhere empty:hidden"
      >
        {project.settings_issues.length > 0 && (
          <div className="max-w-5xl mx-auto flex items-start gap-2 px-4 md:px-8 py-2">
            <TriangleAlert className="text-warning mt-0.5" aria-hidden="true" />
            <ul className="space-y-1">
              {project.settings_issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="w-full max-w-5xl mx-auto overflow-y-auto scroll-py-2 grid md:grid-cols-[12rem_minmax(0,1fr)] gap-5 md:gap-12 px-4 md:px-8 py-5 md:py-9">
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
                  setReview(undefined);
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
              {!project.credentials_enabled && transcription}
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
                                        setReview(undefined);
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
              <Accounts project={project} update={update} />
            </>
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
}: Props & {
  role: Role;
  done: (message?: string, savedTranscription?: string) => void;
}) {
  const saved = project.integrations[role];
  const managed = project.managed_roles.includes(role);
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
  const [removing, remove] = useState(managed);
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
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
    lock(true);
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
      lock(false);
      return;
    }
    const ref = { role, revision: saved?.revision ?? "" };
    try {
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
      form.reset();
      if (!form.isConnected) return;
      done(
        roles[role] + (removing ? " removed." : " saved."),
        role === "stt" ? result?.revision : undefined,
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
