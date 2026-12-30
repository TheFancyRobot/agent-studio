import { useState } from "react";
import { accountProviders, api, type Project } from "./types";
import { ModelPicker } from "./ModelPicker";
import {
  accountName,
  keyEdit,
  keyName,
  roles,
  type Account,
  type Editor,
  type Role,
} from "./settingsEdit";

const voiceOnly = (provider: string) =>
  provider === "elevenlabs" || provider === "openai-realtime";

const voiceGuides: Record<string, string> = {
  vapi: "vapi/#enable-a-test-account",
  retell: "retell/",
  elevenlabs: "elevenlabs/",
  "openai-realtime": "realtime/",
};

function AccountFields({
  provider,
  selected,
  markDirty,
}: {
  provider: string;
  selected?: Account;
  markDirty: Editor["markDirty"];
}) {
  const [key, setKey] = useState("");
  const realtime = provider === "openai-realtime";
  const keepKey = !!selected && !key;
  return (
    <div className="space-y-2 sm:space-y-3">
      <label className="field">
        Private API key
        <input
          className="input"
          name="key"
          type="password"
          autoComplete="new-password"
          autoFocus={!!selected}
          required={!selected}
          maxLength={4096}
          onChange={realtime ? (e) => setKey(e.currentTarget.value) : undefined}
        />
      </label>
      {realtime ? (
        <>
          <p id="lookup-help" className="muted">
            Load available Realtime models from OpenAI or enter a model ID.
            Saving checks model access without opening a session.
            {selected &&
              " If you change the model or voice, select the new target in any saved tests that use this profile."}
          </p>
          <ModelPicker
            onSelect={markDirty}
            accountName={selected?.name}
            provider={provider}
            apiKey={key}
            keepKey={keepKey}
            revision={selected?.revision ?? ""}
            initial={selected?.model}
            ready={!!key || keepKey}
            azure={false}
          />
          <label className="field">
            Model voice
            <select
              className="select"
              name="output_voice"
              defaultValue={selected?.output_voice ?? "marin"}
            >
              {[
                "alloy",
                "ash",
                "ballad",
                "cedar",
                "coral",
                "echo",
                "marin",
                "sage",
                "shimmer",
                "verse",
              ].map((v) => (
                <option key={v} value={v}>
                  {v[0].toUpperCase() + v.slice(1)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Session instructions
            <textarea
              name="instructions"
              className="textarea w-full"
              rows={4}
              maxLength={65536}
              required={!selected}
              aria-describedby="instruction-help"
              spellCheck={false}
              placeholder={
                selected
                  ? "Leave blank to keep the saved instructions"
                  : "You are a fictional booking assistant. The appointment is Thursday at 10 AM."
              }
            />
          </label>
          <p id="instruction-help" className="muted">
            {selected &&
              "Leave blank to keep the saved instructions, even if you replace the key. Use a separate profile for a different OpenAI project. "}
            Each test sends these instructions and caller audio to OpenAI. The
            caller speaks first. Sessions can incur charges. App tools are
            disabled. Instructions can use up to 64 KiB of UTF-8 text.
          </p>
        </>
      ) : provider === "elevenlabs" ? (
        <p className="muted">
          Use a key with agent read access. Choose an agent in Test setup.
          Studio checks who speaks first. Set both audio formats to 16 kHz PCM
          and enable the <code>audio</code> and{" "}
          <code className="wrap-anywhere">agent_response_complete</code> client
          events. Web calls can incur charges and trigger agent tools.
        </p>
      ) : (
        <label className="flex gap-2 items-start">
          <input
            className="checkbox checkbox-sm"
            type="checkbox"
            name="voice"
            defaultChecked={selected?.voice}
          />
          {provider === "retell"
            ? "Enable voice calls. Web calls can incur charges and trigger agent tools."
            : "Enable voice calls. Calls may incur charges."}
        </label>
      )}
    </div>
  );
}

function Removal({ project, account }: { project: Project; account: Account }) {
  const affected = project.definition.scenarios.filter((s) =>
    account.targets.includes(s.target),
  );
  const suites = Object.entries(project.definition.suites).filter(
    ([, members]) => affected.some((s) => members.includes(s.id)),
  );
  return (
    <>
      {account.overridden ? (
        <p id="removal-impact">
          Only the inactive saved copy will be removed. The server connection
          stays active. Ask the server operator to disconnect it.
        </p>
      ) : (
        <>
          <p id="removal-impact">
            Removing this account makes its targets unavailable. Saved scenarios
            and run history stay here.
            <span className="sr-only">
              Affected scenario defaults: {affected.length}. Affected suites:{" "}
              {suites.length}.
            </span>
          </p>
          {affected.length ? (
            <div className="space-y-1 wrap-anywhere">
              <strong>Defaults that will stop working</strong>
              <ul className="list-disc pl-5">
                {affected.map((s) => (
                  <li key={s.id}>
                    {s.name} · {s.id}
                  </li>
                ))}
              </ul>
              {suites.length > 0 && (
                <p>
                  Affected suites: {suites.map(([name]) => name).join(", ")}
                </p>
              )}
              <p>Choose another target before running these tests.</p>
            </div>
          ) : (
            <p>No scenario defaults use this account.</p>
          )}
        </>
      )}
      <p className="muted" id="removal-key">
        The provider key remains valid until you revoke it with the provider.
      </p>
    </>
  );
}

function Readiness({
  account,
  project,
  configure,
  editor,
}: {
  editor: Editor;
  account: Account;
  project: Project;
  configure: (role: Role) => void;
}) {
  if (account.overridden)
    return (
      <p className="muted">Server connection active · Saved copy inactive</p>
    );
  const chat = account.targets.some(
    (key) => project.targets[key]?.mode === "text",
  );
  const voice = account.targets
    .map((key) => project.targets[key])
    .find((target) => target?.mode === "audio");
  const needsKey = (["tts", "stt"] as const).flatMap((role) => {
    const profile = voice?.speech[role]?.[0];
    const id = role + "." + profile?.name;
    const slot = project.inference_keys[id];
    return profile && slot?.provider && !slot.active ? [id] : [];
  });
  const transcription = voice?.speech.stt?.[0]?.provider;
  const appleIssue = voice?.speech.stt?.[0]?.launch_issue;
  const setup = project.transcription_setup?.find(
    ({ port }) =>
      transcription?.startsWith("wyoming://") &&
      transcription.endsWith(":" + port),
  );
  const missing = (["tts", "stt"] as const).filter(
    (role) =>
      !project.integrations[role] && !project.managed_roles.includes(role),
  );
  return (
    <>
      <p className="muted">
        {account.catalog_loaded ? "Catalog checked" : "Target access checked"}{" "}
        {new Date(account.checked).toLocaleString()}
      </p>
      {account.model && (
        <p className="wrap-anywhere">
          {account.model} · {account.output_voice}
        </p>
      )}
      {account.catalog_loaded && !account.model && (
        <p className="muted">
          {account.catalog_count}{" "}
          {account.catalog_count === 1 ? "target" : "targets"} discovered
        </p>
      )}
      <p>
        {!voiceOnly(account.provider) &&
          (chat ? "Chat available" : "No chat targets")}
        {!voiceOnly(account.provider) && account.voice && " · "}
        {account.voice &&
          (!voice
            ? "Voice unavailable"
            : needsKey.length || setup || appleIssue
              ? "Default voice setup incomplete"
              : "Voice targets available")}
      </p>
      {needsKey.map((role) => {
        const slot = project.inference_keys[role];
        return (
          <button
            key={role}
            className="link mr-3"
            onClick={() => editor.open(keyEdit(role, slot))}
          >
            {slot.saved_provider ? "Review inactive key for" : "Add key for"}{" "}
            {keyName(role)}
          </button>
        );
      })}
      {!setup && (appleIssue || transcription?.startsWith("wyoming://")) && (
        <a
          className="link"
          target="_blank"
          rel="noreferrer"
          href={
            "https://thefancyrobot.github.io/agent-studio/guides/speech-profiles/#" +
            (appleIssue
              ? "helper-cache-and-troubleshooting"
              : "use-local-wyoming-services")
          }
        >
          {appleIssue
            ? "Troubleshoot Apple recognition"
            : "Check Wyoming transcription"}
        </a>
      )}
      {setup && setup.action !== "busy" && (
        <button
          className="link"
          onClick={() =>
            editor.leave(() =>
              requestAnimationFrame(() =>
                document.getElementById("setup-" + setup.port)?.focus(),
              ),
            )
          }
        >
          Review local transcription setup
        </button>
      )}
      {account.voice &&
        !voice &&
        missing.map((role) => (
          <button
            key={role}
            className="link mr-3"
            onClick={() => configure(role)}
          >
            Configure {roles[role]}
          </button>
        ))}
      {account.voice && !voice && !missing.length && (
        <a
          className="link"
          href={
            "https://thefancyrobot.github.io/agent-studio/guides/" +
            (voiceGuides[account.provider] ?? "accounts/")
          }
          target="_blank"
          rel="noreferrer"
        >
          Check voice prerequisites
        </a>
      )}
    </>
  );
}

export function Accounts({
  project,
  editor,
  configure,
}: {
  project: Project;
  editor: Editor;
  configure: (role: Role) => void;
}) {
  const { active, busy, error } = editor;
  const draft = active?.kind === "account" ? active : undefined;
  const selected = draft?.account;
  const action = draft?.remove
    ? "remove"
    : selected
      ? "replace"
      : draft
        ? "add"
        : undefined;
  const [choice, choose] = useState("vapi");
  const provider = selected?.provider ?? choice;
  const [invalid, markInvalid] = useState(false);
  function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    const name = selected?.name ?? data.get("name");
    if (!selected && name === "default") {
      markInvalid(true);
      form.querySelector<HTMLInputElement>("[name=name]")?.focus();
      return;
    }
    const ref = { provider, name, revision: selected?.revision ?? "" };
    void editor.save(async () => {
      if (action === "remove") await api("accounts/remove", ref);
      else
        await api(
          "accounts",
          {
            ...Object.fromEntries(data),
            ...ref,
            voice: voiceOnly(provider) || data.has("voice"),
          },
          "POST",
          !project.encrypted,
        );
      return {
        message:
          action === "remove"
            ? "Account removed from this workspace."
            : "Account verified and saved.",
      };
    });
  }
  return (
    <>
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
              id="add-account"
              className="btn btn-sm"
              onClick={() => {
                choose("vapi");
                markInvalid(false);
                editor.open({ kind: "account" });
              }}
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
                <Removal account={selected!} project={project} />
              ) : (
                <>
                  {selected ? (
                    <p className="muted">
                      Leave the key blank to keep the current one.
                    </p>
                  ) : (
                    <div className="grid items-start sm:grid-cols-2 gap-2 sm:gap-3">
                      <label className="field">
                        Provider
                        <select
                          autoFocus
                          className="select"
                          value={provider}
                          onChange={(e) => choose(e.target.value)}
                        >
                          {Object.entries(accountProviders).map(
                            ([id, name]) => (
                              <option key={id} value={id}>
                                {name}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                      <div className="field grid gap-1.5">
                        <label htmlFor="profile-name">Profile name</label>
                        <input
                          id="profile-name"
                          className="input"
                          name="name"
                          aria-describedby="profile-rules"
                          aria-invalid={invalid}
                          onChange={() => markInvalid(false)}
                          required
                          pattern="[a-z][a-z0-9_]{0,31}"
                          title="Start with a lowercase letter. Use up to 32 lowercase letters, digits or underscores."
                          placeholder="qa"
                        />
                        <span
                          id="profile-rules"
                          role={invalid ? "alert" : undefined}
                          className={invalid ? "text-error" : "muted"}
                        >
                          “default” is reserved. Start with a lowercase letter.
                          Use up to 32 lowercase letters, digits or underscores.
                        </span>
                      </div>
                    </div>
                  )}
                  <AccountFields
                    key={provider}
                    provider={provider}
                    selected={selected}
                    markDirty={editor.markDirty}
                  />
                  <p className="muted">
                    {provider !== "openai-realtime" &&
                      "Studio finds the targets you can choose in Test setup without starting a session. "}
                    {provider === "openai-realtime"
                      ? project.encrypted
                        ? "Studio encrypts the key and instructions in this workspace."
                        : "The key and instructions will be saved in plaintext."
                      : project.encrypted
                        ? "Saved credentials are encrypted."
                        : "Credentials will be saved in plaintext."}
                  </p>
                </>
              )}
              <div className="flex gap-2 justify-end">
                <button
                  type="button"
                  autoFocus={action === "remove"}
                  aria-describedby={
                    action === "remove" ? "removal-impact" : undefined
                  }
                  className="btn btn-ghost"
                  onClick={editor.finish}
                >
                  Cancel
                </button>
                <button
                  aria-describedby={
                    action === "remove"
                      ? "removal-impact removal-key"
                      : undefined
                  }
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
                Add Vapi, Retell, ElevenLabs Agents or OpenAI Realtime.
                Environment settings take precedence.
              </p>
            )}
            {project.accounts.map((a) => (
              <div
                key={accountName(a)}
                role="group"
                aria-label={accountName(a)}
                className="flex items-center justify-between gap-2 flex-wrap"
              >
                <div className="min-w-0">
                  <strong className="break-all">
                    {a.provider}.{a.name}
                  </strong>
                  <Readiness
                    account={a}
                    editor={editor}
                    project={project}
                    configure={configure}
                  />
                </div>
                <div className="flex gap-2">
                  {!a.overridden && (
                    <button
                      className="btn btn-sm"
                      id={"manage-" + accountName(a)}
                      aria-label={"Manage " + accountName(a)}
                      onClick={() =>
                        editor.open({
                          kind: "account",
                          account: a,
                          remove: false,
                        })
                      }
                    >
                      Manage
                    </button>
                  )}
                  <button
                    className="btn btn-sm btn-ghost enabled:text-error"
                    id={"remove-" + accountName(a)}
                    aria-label={"Remove " + accountName(a)}
                    onClick={() =>
                      editor.open({ kind: "account", account: a, remove: true })
                    }
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </>
        )}
        {action && error && (
          <p
            role="alert"
            id="settings-edit-error"
            tabIndex={-1}
            className="text-error"
          >
            {error}
          </p>
        )}
      </section>
    </>
  );
}

export function InferenceKey({
  encrypted,
  role,
  settings,
  editor,
}: {
  encrypted: boolean;
  role: string;
  settings: Project["inference_keys"][string];
  editor: Editor;
}) {
  const { active: draft, busy, error } = editor;
  const action =
    draft?.kind === "key" && draft.role === role ? draft : undefined;
  const { active, revision, saved_provider, model, provider } =
    action?.slot ?? settings;
  const removing = action?.remove;
  const [kind, name] = role.split(".");
  const heading = keyName(role);
  const title = roles[kind as Role];
  function submit(form: HTMLFormElement) {
    void editor.save(async () => {
      if (removing)
        await api("inference-keys/remove", {
          role,
          revision,
          provider: saved_provider,
        });
      else
        await api(
          "inference-keys",
          { role, revision, provider, key: new FormData(form).get("key") },
          "POST",
          !encrypted,
        );
      return { message: heading + (removing ? " removed." : " saved.") };
    });
  }
  return (
    <section className="space-y-2 wrap-anywhere" aria-label={heading}>
      <h4 className="font-medium" tabIndex={-1} id={"key-heading-" + role}>
        {heading}
      </h4>
      {provider && name && (
        <p>
          {provider} · {model}
        </p>
      )}
      <p className={active ? "muted" : "text-warning"} role="status">
        {active
          ? "Saved · Access not verified"
          : saved_provider
            ? "Inactive key for " + saved_provider
            : "No key saved"}
      </p>
      {action ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void submit(e.currentTarget);
          }}
        >
          {removing ? (
            <p>
              Remove the saved {saved_provider} key from this workspace?{" "}
              {active
                ? "This server preset will need a replacement key. "
                : "The server configuration stays unchanged. "}
              The provider key stays valid until revoked.
            </p>
          ) : (
            <>
              <label className="block">
                {name
                  ? "New API key for " + name
                  : "New " + title.toLowerCase() + " API key"}
                <input
                  autoFocus
                  id={"key-field-" + role}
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
            <p
              role="alert"
              id="settings-edit-error"
              tabIndex={-1}
              className="text-error"
            >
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
              onClick={editor.finish}
              id={removing ? "key-field-" + role : undefined}
              autoFocus={!!removing}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <div className="flex gap-2 flex-wrap">
          {(!saved_provider || active) && (
            <button
              className="btn btn-sm"
              id={"key-" + role}
              onClick={() => editor.open(keyEdit(role, settings))}
            >
              {active ? "Replace key" : "Add key"}
            </button>
          )}
          {saved_provider && (
            <button
              className="btn btn-sm"
              id={active ? undefined : "key-" + role}
              onClick={() =>
                editor.open({ kind: "key", role, slot: settings, remove: true })
              }
            >
              Remove key
            </button>
          )}
        </div>
      )}
    </section>
  );
}
