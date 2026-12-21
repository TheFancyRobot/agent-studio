import { useRef, useState } from "react";
import { api, type Project } from "./types";

type Saved = Project["accounts"][number];

export function Accounts({
  project,
  update,
}: {
  project: Project;
  update: (p: Project) => void;
}) {
  const [action, setAction] = useState<"add" | "replace" | "remove">();
  const [selected, select] = useState<Saved>();
  const [provider, choose] = useState("vapi");
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
  const [status, report] = useState("");
  const add = useRef<HTMLButtonElement>(null);

  function edit(next?: typeof action, account?: Saved) {
    select(account);
    choose(account?.provider ?? "vapi");
    setAction(next);
    fail("");
    report("");
    if (!next) requestAnimationFrame(() => add.current?.focus());
  }
  async function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    const ref = {
      provider,
      name: selected?.name ?? data.get("name"),
      revision: selected?.revision ?? "",
    };
    lock(true);
    fail("");
    try {
      if (action === "remove") await api("accounts/remove", ref);
      else
        await api(
          "accounts",
          {
            ...Object.fromEntries(data),
            ...ref,
            voice: data.has("voice"),
          },
          "POST",
          !project.encrypted,
        );
      form.reset();
      edit();
      report(
        action === "remove"
          ? "Account removed from this workspace."
          : "Account verified and saved.",
      );
      update(await api<Project>("project"));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <>
      {!action &&
        project.credentials_enabled &&
        Object.entries(project.inference_keys).map(([role, settings]) => (
          <InferenceKey
            key={role + settings.revision}
            encrypted={project.encrypted}
            role={role}
            settings={settings}
            update={update}
          />
        ))}
      <section
        aria-label="Provider accounts"
        className={
          action ? "space-y-3" : "border-t border-base-300 space-y-3 pt-4"
        }
      >
        <div className="flex flex-wrap gap-2 justify-between items-center">
          <h3>Provider accounts</h3>
          {project.credentials_enabled && !action && (
            <button
              ref={add}
              className="btn btn-sm"
              onClick={() => edit("add")}
            >
              Add account
            </button>
          )}
        </div>
        {!project.credentials_enabled ? (
          <p className="muted">
            Encrypt this workspace or review plaintext storage in Security.{" "}
            <a
              className="link"
              href="https://thefancyrobot.github.io/agent-studio/guides/encryption/"
              target="_blank"
              rel="noreferrer"
            >
              Migration guide
            </a>
          </p>
        ) : action ? (
          <form
            autoComplete="off"
            onSubmit={(e) => {
              e.preventDefault();
              void submit(e.currentTarget);
            }}
          >
            <fieldset
              disabled={busy}
              className="space-y-2 sm:space-y-3 min-w-0"
            >
              {selected && (
                <legend className="font-semibold break-all">
                  {action === "remove" ? "Remove" : "Replace"}{" "}
                  {selected.provider}.{selected.name}
                </legend>
              )}
              {action === "remove" ? (
                <p>
                  Remove this saved account? Run history stays here. The
                  provider key remains valid until you revoke it with the
                  provider.
                </p>
              ) : (
                <>
                  {selected ? (
                    <p className="muted">
                      Re-enter the private key and all IDs to keep. This
                      replaces the entire saved account.
                    </p>
                  ) : (
                    <div className="grid sm:grid-cols-2 gap-2 sm:gap-3">
                      <label className="field">
                        Provider
                        <select
                          autoFocus
                          className="select"
                          value={provider}
                          onChange={(e) => choose(e.target.value)}
                        >
                          <option value="vapi">Vapi</option>
                          <option value="retell">Retell</option>
                        </select>
                      </label>
                      <label className="field">
                        Profile name
                        <input
                          className="input"
                          name="name"
                          required
                          pattern="[a-z][a-z0-9_]{0,31}"
                          title="Start with a lowercase letter. Use up to 32 lowercase letters, digits or underscores."
                          placeholder="qa"
                        />
                      </label>
                    </div>
                  )}
                  <div key={provider} className="space-y-2 sm:space-y-3">
                    <label className="field">
                      Private API key
                      <input
                        className="input"
                        name="key"
                        type="password"
                        autoComplete="new-password"
                        autoFocus={!!selected}
                        required
                        maxLength={4096}
                      />
                    </label>
                    {provider === "vapi" ? (
                      <>
                        <label className="field">
                          Organization ID
                          <input className="input" name="org_id" required />
                        </label>
                        <p className="muted">
                          Enter an assistant ID, a squad ID, or both.
                        </p>
                        <div className="grid sm:grid-cols-2 gap-2 sm:gap-3">
                          <label className="field">
                            Assistant ID
                            <input className="input" name="assistant_id" />
                          </label>
                          <label className="field">
                            Squad ID
                            <input className="input" name="squad_id" />
                          </label>
                        </div>
                        <label className="flex gap-2 items-start">
                          <input
                            className="checkbox checkbox-sm"
                            type="checkbox"
                            name="voice"
                            defaultChecked={selected?.voice}
                          />
                          Enable voice calls. Requires TTS and STT. Charges may
                          apply.
                        </label>
                      </>
                    ) : (
                      <label className="field">
                        Chat agent ID
                        <input className="input" name="agent_id" required />
                      </label>
                    )}
                  </div>
                  <p className="muted">
                    Studio verifies access without starting a session.{" "}
                    {project.encrypted
                      ? "Saved credentials are encrypted."
                      : "Credentials will be saved in plaintext."}
                  </p>
                </>
              )}
              <div className="flex gap-2 justify-end">
                <button
                  type="button"
                  autoFocus={action === "remove"}
                  className="btn btn-ghost"
                  onClick={() => edit()}
                >
                  Cancel
                </button>
                <button
                  className={
                    action === "remove" ? "btn btn-error" : "btn btn-primary"
                  }
                >
                  {busy
                    ? "Working…"
                    : action === "remove"
                      ? "Remove account"
                      : "Verify and save"}
                </button>
              </div>
            </fieldset>
          </form>
        ) : (
          <>
            {!project.accounts.length && (
              <p className="muted">
                Save a Vapi or Retell account in this workspace. Environment
                settings take precedence.
              </p>
            )}
            {project.accounts.map((a) => (
              <div
                key={a.provider + "." + a.name}
                className="flex items-center justify-between gap-2 flex-wrap"
              >
                <div className="min-w-0">
                  <strong className="break-all">
                    {a.provider}.{a.name}
                  </strong>
                  <p className="muted">
                    {a.overridden
                      ? "Using environment settings"
                      : "Verified " + new Date(a.checked).toLocaleString()}
                  </p>
                  <p className="muted break-all">{a.targets.join(", ")}</p>
                  {a.voice &&
                    !a.overridden &&
                    !a.targets.some((t) => t.includes("-voice.")) && (
                      <p className="muted">
                        Voice unavailable. Check speech profiles and the voice
                        installation.
                      </p>
                    )}
                </div>
                <div className="flex gap-2">
                  {!a.overridden && (
                    <button
                      className="btn btn-sm"
                      onClick={() => edit("replace", a)}
                    >
                      Replace
                    </button>
                  )}
                  <button
                    className="btn btn-sm btn-ghost text-error"
                    onClick={() => edit("remove", a)}
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </>
        )}
        {error && (
          <p role="alert" className="text-error">
            {error}
          </p>
        )}
        {status && <p role="status">{status}</p>}
      </section>
    </>
  );
}

function InferenceKey({
  encrypted,
  role,
  settings,
  update,
}: {
  encrypted: boolean;
  role: string;
  settings: Project["inference_keys"][string];
  update: (p: Project) => void;
}) {
  const [action, edit] = useState<"save" | "remove">();
  const [changed, markChanged] = useState(false);
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
  const { active, revision, saved_provider, model, provider } = settings;
  const removing = action === "remove";
  const [kind, name] = role.split(".");
  const title = name
    ? (kind === "tts" ? "Caller voice" : "Reply transcription") + " · " + name
    : role === "judge"
      ? "Judge"
      : role === "caller"
        ? "Simulated caller"
        : "Chat target";
  const heading = name ? title : title + " inference key";
  const save = active ? "Replace key" : "Add key";
  async function submit(form: HTMLFormElement) {
    lock(true);
    fail("");
    try {
      if (removing)
        await api("inference-keys/remove", {
          role,
          revision,
          provider: saved_provider,
        });
      else
        await api(
          "inference-keys",
          {
            role,
            revision,
            provider,
            key: new FormData(form).get("key"),
          },
          "POST",
          !encrypted,
        );
      form.reset();
      markChanged(true);
    } catch (e) {
      fail((e as Error).message);
      lock(false);
      return;
    }
    await refresh();
  }
  async function refresh() {
    lock(true);
    fail("");
    try {
      update(await api<Project>("project"));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <section
      className="border-t border-base-300 space-y-2 pt-4 wrap-anywhere"
      aria-label={heading}
    >
      <h3>{heading}</h3>
      {provider && (
        <p>
          {provider} · {model}
        </p>
      )}
      <p className="muted" role="status">
        {changed
          ? removing
            ? "Key removed."
            : "Key saved."
          : active
            ? "Saved · Access not verified"
            : saved_provider
              ? "Inactive key for " + saved_provider
              : "No key saved"}
      </p>
      {changed ? (
        error && (
          <>
            <p role="alert" className="text-error">
              Couldn't refresh the key status.
            </p>
            <button className="btn btn-sm" disabled={busy} onClick={refresh}>
              Refresh status
            </button>
          </>
        )
      ) : action ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void submit(e.currentTarget);
          }}
        >
          {removing ? (
            <p>
              Remove the saved {saved_provider} key from this workspace? The
              provider key stays valid until revoked.
            </p>
          ) : (
            <>
              <label className="block">
                {name
                  ? "New API key for " + name
                  : "New " + title.toLowerCase() + " API key"}
                <input
                  autoFocus
                  required
                  name="key"
                  type="password"
                  autoComplete="new-password"
                  maxLength={4096}
                  className="input w-full mt-1"
                />
              </label>
              <p className="muted">
                {encrypted
                  ? "Saved in this encrypted workspace."
                  : "Saved in plaintext."}{" "}
                Anyone who can run tests here can use this provider. Saving
                makes no provider request.
              </p>
            </>
          )}
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          <div className="flex gap-2 flex-wrap">
            <button
              disabled={busy}
              className={
                "btn btn-sm " + (removing ? "btn-error" : "btn-primary")
              }
            >
              {removing ? "Confirm removal" : "Save key"}
            </button>
            <button
              type="button"
              disabled={busy}
              className="btn btn-sm"
              onClick={() => {
                edit(undefined);
                fail("");
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <div className="flex gap-2 flex-wrap">
          {(!saved_provider || active) && (
            <button className="btn btn-sm" onClick={() => edit("save")}>
              {save}
            </button>
          )}
          {saved_provider && (
            <button className="btn btn-sm" onClick={() => edit("remove")}>
              Remove key
            </button>
          )}
        </div>
      )}
    </section>
  );
}
