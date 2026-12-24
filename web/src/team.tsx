import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Fingerprint } from "lucide-react";
import "./style.css";

type Session = {
  org: string;
  label: string;
  catalog: boolean;
  jobs: boolean;
  scopes: [string, string][];
};
async function post(path: string, body: unknown = {}) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    redirect: "error",
  });
  if (!response.ok)
    throw new Error(
      response.status === 401
        ? "denied"
        : response.status === 404
          ? "unavailable"
          : "offline",
    );
  return response.json();
}

type Catalog = {
  version: number;
  revision: string;
  scenarios: string[];
  suites: Record<string, string[]>;
};

type Job = {
  id: string;
  selection: string;
  version: number;
  state: string;
  submitted: string;
};
type Queue = {
  can_read: boolean;
  can_start: boolean;
  can_cancel: boolean;
  jobs: Job[];
};
type Receipt = {
  id: string;
  state: string;
  summary?: {
    selection: string;
    target: string;
    revision: string;
    results: { scenario: string; execution: string; verdict: string }[];
  };
};

function TeamQueue({
  path,
  catalog,
  refreshCatalog,
}: {
  path: string;
  catalog: Catalog;
  refreshCatalog: () => Promise<Catalog>;
}) {
  const [queue, setQueue] = useState<Queue>();
  const [selection, setSelection] = useState("");
  const [lookup, setLookup] = useState("");
  const validId =
    /^(?:[a-f0-9]{32}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$/i.test(
      lookup,
    );
  const confirmation = useRef<HTMLDivElement>(null);
  const [pending, setPending] = useState<{
    id: string;
    spec: { selection: string; version: number; revision: string };
  }>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    // A slow refresh must not steal focus from the user's next control.
    if (!busy && (receipt || error) && document.activeElement === document.body)
      confirmation.current?.focus();
  }, [busy, receipt, error]);
  async function act(
    action: "submit" | "status" | "cancel" | "recent",
    id = "",
    refresh = false,
  ) {
    setBusy(true);
    setError("");
    setReceipt(undefined);
    const request =
      action === "submit"
        ? (pending ?? {
            id,
            spec: {
              selection,
              version: catalog.version,
              revision: catalog.revision,
            },
          })
        : undefined;
    let confirmed = false;
    let rejected = false;
    try {
      if (action !== "recent") {
        if (request) setPending(request);
        try {
          const result: Receipt = await post(
            path + "/" + (request?.id ?? id) + "/" + action,
            request?.spec ?? {},
          );
          setReceipt(result);
          confirmed = true;
          if (request || result.id === pending?.id) {
            setPending(undefined);
            setSelection("");
          }
        } catch (e) {
          if (!request || !(e instanceof Error) || e.message !== "unavailable")
            throw e;
          // A rejection on retry says nothing about the original attempt.
          rejected = !pending;
          if (rejected) {
            setPending(undefined);
            setSelection("");
          }
          refresh = true;
        }
      }
      if (refresh) {
        const latest = await refreshCatalog();
        if (
          !pending &&
          (latest.version !== catalog.version ||
            latest.revision !== catalog.revision)
        )
          setSelection("");
      }
      const list: Queue = await post(path + "/recent");
      setQueue(list);
      if (list.jobs.some((j) => j.id === pending?.id)) {
        setPending(undefined);
        setSelection("");
      } else if (request && !confirmed) {
        setError(
          rejected
            ? "Test was not queued. Review the current catalog and your access, then choose a test."
            : "Submission unconfirmed. Check the original job ID before creating another request.",
        );
      }
    } catch {
      setQueue(undefined);
      setError(
        rejected
          ? "Test was not queued. Refresh the queue to load the current catalog."
          : request && !confirmed
            ? "Submission unconfirmed. Refresh the queue before retrying."
            : "Can’t confirm job status. Check your connection and refresh access.",
      );
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void act("recent");
  }, [path]);
  return (
    <section
      aria-label="Team queue"
      className="mt-4 space-y-3 border-t border-base-300 pt-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3>Team queue</h3>
        <button
          className="btn btn-sm"
          disabled={busy}
          onClick={() => act("recent", "", true)}
        >
          Refresh queue
        </button>
      </div>
      {pending && (
        <p>
          Request ID <code className="select-all">{pending.id}</code> ·{" "}
          {pending.spec.selection} · v{pending.spec.version}
        </p>
      )}
      {queue?.can_start && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void act(
              "submit",
              pending?.id ?? crypto.randomUUID().replaceAll("-", ""),
            );
          }}
        >
          <label className="block font-medium">
            Scenario or suite
            <select
              className="select mt-1 w-full"
              required
              value={selection}
              disabled={busy || !!pending}
              onChange={(e) => setSelection(e.target.value)}
            >
              <option value="">Choose a test</option>
              <optgroup label="Suites">
                {Object.keys(catalog.suites).map((id) => (
                  <option key={id}>{id}</option>
                ))}
              </optgroup>
              <optgroup label="Scenarios">
                {catalog.scenarios.map((id) => (
                  <option key={id}>{id}</option>
                ))}
              </optgroup>
            </select>
          </label>
          <p className="muted">
            An operator reviews version{" "}
            {pending?.spec.version ?? catalog.version} and chooses the target
            before execution.
          </p>
          <button
            className="btn btn-primary btn-sm"
            disabled={(!selection && !pending) || busy}
          >
            {pending ? "Retry same request" : "Queue test"}
          </button>
        </form>
      )}
      {queue && (queue.can_read || queue.can_cancel) && (
        <details>
          <summary className="cursor-pointer py-1 font-medium">
            Find a job by ID
          </summary>
          <label className="block">
            Job ID
            <input
              className="input w-full font-mono"
              value={lookup}
              autoComplete="off"
              onChange={(e) => setLookup(e.target.value.trim())}
            />
          </label>
          {lookup && !validId && (
            <p className="text-error">Enter a full job UUID.</p>
          )}
          <div className="mt-2 flex flex-wrap gap-2">
            {queue.can_read && (
              <button
                className="btn btn-sm"
                disabled={busy || !validId}
                onClick={() => act("status", lookup)}
              >
                Check by ID
              </button>
            )}
            {queue.can_cancel && (
              <button
                className="btn btn-ghost btn-sm"
                disabled={busy || !validId}
                onClick={() => act("cancel", lookup)}
              >
                Cancel queued job by ID
              </button>
            )}
          </div>
        </details>
      )}
      {(error || receipt) && (
        <div
          ref={confirmation}
          tabIndex={-1}
          className="rounded-field bg-base-200 p-3"
        >
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          {receipt && (
            <div className="space-y-1" role="status">
              <p>
                Job {receipt.state} ·{" "}
                <code className="select-all">{receipt.id}</code>
              </p>
              {receipt.state === "finished" && !receipt.summary && (
                <p>
                  No shared summary. Check your organization’s sharing and
                  retention settings.
                </p>
              )}
              {receipt.summary && (
                <>
                  <p>
                    {receipt.summary.selection} on {receipt.summary.target}
                  </p>
                  <p>
                    Revision{" "}
                    <code className="select-all">
                      {receipt.summary.revision}
                    </code>
                  </p>
                  {receipt.summary.results.map((r) => (
                    <p key={r.scenario}>
                      {r.scenario} · {r.execution} · {r.verdict}
                    </p>
                  ))}
                </>
              )}
            </div>
          )}
        </div>
      )}
      {queue?.can_read ? (
        <div className="divide-y divide-base-300">
          <h4 className="py-2 font-medium">Recent jobs</h4>
          {queue.jobs.length === 0 ? (
            <p>No recent jobs.</p>
          ) : (
            queue.jobs.map((j) => (
              <div
                className="grid items-center gap-x-3 gap-y-1 py-3 sm:grid-cols-[minmax(0,1fr)_auto]"
                key={j.id}
              >
                <p>
                  <strong>{j.selection}</strong> · v{j.version} · {j.state}
                </p>
                <p className="muted">
                  {new Date(j.submitted).toLocaleString()}
                </p>
                <code className="block select-all">{j.id}</code>
                <div className="flex flex-wrap gap-2 sm:col-start-2 sm:row-start-1 sm:row-span-3 sm:flex-col lg:flex-row">
                  <button
                    className="btn btn-sm"
                    disabled={busy}
                    aria-label={"Check status for " + j.selection + " " + j.id}
                    onClick={() => act("status", j.id)}
                  >
                    Check status
                  </button>
                  {queue.can_cancel && j.state === "queued" && (
                    <button
                      className="btn btn-sm btn-ghost"
                      disabled={busy}
                      aria-label={"Cancel queued " + j.selection + " " + j.id}
                      onClick={() => act("cancel", j.id)}
                    >
                      Cancel queued
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      ) : (
        queue && (
          <p>Ask your operator for evidence access to see recent jobs.</p>
        )
      )}
    </section>
  );
}

function ProjectDetails({ path, jobs }: { path: string; jobs: boolean }) {
  const [data, setData] = useState<Catalog | null>();
  useEffect(() => {
    post(path).then(setData, () => setData(null));
  }, [path]);
  if (data === undefined) return <p role="status">Loading project…</p>;
  if (!data)
    return (
      <p role="alert">
        Project unavailable. Refresh access or ask your operator to check the
        published version.
      </p>
    );
  return (
    <div className="space-y-2 py-2 text-sm wrap-anywhere">
      <p role="status">
        Version {data.version} · Scenarios ({data.scenarios.length})
      </p>
      <p className="font-mono">{data.scenarios.join(", ")}</p>
      <h3>Suites ({Object.keys(data.suites).length})</h3>
      <dl>
        {Object.entries(data.suites).map(([suite, members]) => (
          <div key={suite}>
            <dt className="font-medium">{suite}</dt>
            <dd className="font-mono muted">{members.join(", ")}</dd>
          </div>
        ))}
      </dl>
      <p>
        Revision <code className="select-all">{data.revision}</code>
      </p>
      {jobs && (
        <TeamQueue
          path={path.replace("/catalog/", "/jobs/")}
          catalog={data}
          refreshCatalog={async () => {
            const latest: Catalog = await post(path);
            setData(latest);
            return latest;
          }}
        />
      )}
    </div>
  );
}

function Team() {
  const heading = useRef<HTMLHeadingElement>(null);
  const [session, setSession] = useState<Session | null>();
  const [expanded, setExpanded] = useState("");
  const [busy, setBusy] = useState(true);
  const [invite, setInvite] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const supported =
    typeof PublicKeyCredential !== "undefined" &&
    !!PublicKeyCredential.parseCreationOptionsFromJSON &&
    !!PublicKeyCredential.parseRequestOptionsFromJSON &&
    !!PublicKeyCredential.prototype.toJSON;

  async function act(
    action: "refresh" | "login" | "register" | "logout",
    code?: string,
  ) {
    setExpanded("");
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (action === "logout") {
        await post("/sign-out");
        setSession(null);
        return;
      }
      if (action === "login" || action === "register") {
        const options = await post("/begin", { code });
        const key =
          action === "register"
            ? await navigator.credentials.create({
                publicKey:
                  PublicKeyCredential.parseCreationOptionsFromJSON(options),
              })
            : await navigator.credentials.get({
                publicKey:
                  PublicKeyCredential.parseRequestOptionsFromJSON(options),
              });
        if (!key) throw new Error("cancelled");
        if (action === "login") setSession(undefined);
        await post("/finish", key);
        if (action === "register") {
          setInvite(false);
          setMessage("Passkey saved. Sign in to confirm it works.");
          return;
        }
      }
      const current = await post("/session");
      setSession(current);
      if (!current && (action === "login" || (session && action === "refresh")))
        setMessage("Session ended. Sign in again.");
    } catch (e) {
      if (action === "refresh" || action === "logout") setSession(undefined);
      if (action === "login" && e instanceof Error && e.message === "denied")
        setSession(null);
      setError(
        e instanceof DOMException ||
          (e instanceof Error && e.message === "cancelled")
          ? "Passkey request cancelled or unavailable. Try again with a compatible device."
          : e instanceof Error && e.message === "denied"
            ? invite
              ? "Check your invitation code or ask your operator for a new one."
              : "Couldn’t verify this passkey. Try another or contact your operator."
            : action === "logout"
              ? "Sign-out unconfirmed. Check your connection and try again."
              : "Can’t reach the team server. Check your connection and try again.",
      );
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void act("refresh");
  }, []);
  useEffect(() => {
    if (invite || session) heading.current?.focus();
  }, [invite, session]);
  return (
    <main className="grid min-h-dvh place-items-center bg-base-200 p-4">
      <section
        className={`w-full min-w-0 rounded-box border border-base-300 bg-base-100 p-6 sm:p-9 ${session?.jobs ? "max-w-3xl" : "max-w-md"}`}
      >
        <div className="mb-7 flex items-center gap-2 font-semibold">
          <img src="/assets/switchback-teal.svg" width="20" height="20" alt="" />
          Agent Studio
        </div>
        <h1 ref={heading} tabIndex={-1}>
          {session !== null
            ? "Team access"
            : invite
              ? "Create a passkey"
              : "Sign in to your team"}
        </h1>
        <div className="mt-3 space-y-4">
          {message && (
            <p role="status" className="text-primary">
              {message}
            </p>
          )}
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          {session !== null ? (
            <>
              {session ? (
                <>
                  <p className="wrap-anywhere">
                    Signed in as{" "}
                    <strong>
                      {session.label}@{session.org}
                    </strong>
                  </p>
                  <h2>Environments you can view</h2>
                  {session.scopes.length ? (
                    <ul className="divide-y divide-base-300">
                      {session.scopes.map(([project, env]) => {
                        const path =
                          "/catalog/" + session.org + "/" + project + "/" + env;
                        const open = expanded === path;
                        const label = project + " / " + env;
                        return (
                          <li className="py-2" key={path}>
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-mono wrap-anywhere">
                                {label}
                              </span>
                              {session.catalog && (
                                <button
                                  className="btn btn-sm"
                                  disabled={busy}
                                  aria-expanded={open}
                                  aria-label={"Details for " + label}
                                  onClick={() => setExpanded(open ? "" : path)}
                                >
                                  Details
                                </button>
                              )}
                            </div>
                            {open && (
                              <ProjectDetails path={path} jobs={session.jobs} />
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  ) : (
                    <p>Ask your operator to grant project access.</p>
                  )}
                </>
              ) : (
                <p role="status">
                  {busy ? "Checking your session…" : "Session status unknown."}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => act("refresh")}
                >
                  {session ? "Refresh access" : "Retry"}
                </button>
                <button
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => act("logout")}
                >
                  Sign out
                </button>
              </div>
            </>
          ) : !supported ? (
            <p>Open this address in a current browser with passkey support.</p>
          ) : (
            <>
              {invite ? (
                <form
                  className="space-y-4"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void act(
                      "register",
                      String(new FormData(e.currentTarget).get("code")).trim(),
                    );
                  }}
                >
                  <label className="block font-medium">
                    Invitation code
                    <input
                      name="code"
                      className="input mt-2 w-full"
                      required
                      autoComplete="off"
                      type="password"
                      aria-describedby="hint"
                    />
                  </label>
                  <p className="muted" id="hint">
                    Use the private code from your operator within 15 minutes.
                    Your device will ask you to confirm.
                  </p>
                  <button className="btn btn-primary w-full" disabled={busy}>
                    Create passkey
                  </button>
                </form>
              ) : (
                <>
                  <p>
                    Use your device, password manager or security key to confirm
                    your identity.
                  </p>
                  <button
                    className="btn btn-primary w-full"
                    disabled={busy}
                    onClick={() => act("login")}
                  >
                    <Fingerprint aria-hidden />
                    Sign in with a passkey
                  </button>
                </>
              )}
              <button
                className="btn btn-ghost w-full"
                disabled={busy}
                onClick={() => {
                  setInvite(!invite);
                  setError("");
                  setMessage("");
                }}
              >
                {invite ? "Back to sign-in" : "Use an invitation code"}
              </button>
            </>
          )}
        </div>
      </section>
    </main>
  );
}
if (location.protocol === "https:" && location.pathname === "/") {
  const scheme = matchMedia("(prefers-color-scheme: dark)");
  const theme = () => {
    document.documentElement.dataset.theme = scheme.matches ? "night" : "day";
  };
  theme();
  scheme.addEventListener("change", theme);
  createRoot(document.getElementById("root")!).render(<Team />);
}
