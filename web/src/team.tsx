import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createRoot } from "react-dom/client";
import { Fingerprint } from "lucide-react";
import { Copy } from "./Evidence";
import { TraceFields, downloadTrace, type Trace } from "./TraceFiles";
import { decisions, type ReviewDecision } from "./ChangeReview";
import "./style.css";

type Session = {
  context: string;
  org: string;
  label: string;
  catalog: boolean;
  jobs: boolean;
  scopes: [string, string][];
};
async function post(path: string, body: unknown = {}, context?: string) {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(context && { "X-Studio-Context": context }),
    },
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
  state: "queued" | "accepted" | "running" | "finished" | "cancelled";
  selection?: string;
  version?: number;
  has_trace?: boolean;
  trace?: { scenario: string; attempt: number; file: Trace };
  review?: {
    revision: number;
    evidence: string;
    can_review: boolean;
    decision?: ReviewDecision;
    reviewed_at?: string;
    assignment?: {
      can_assign: boolean;
      revision: number;
      state: "mine" | "other" | "unassigned" | "unavailable";
      label: string | null;
    };
  };
  summary?: {
    selection: string;
    target: string;
    revision: string;
    results: { scenario: string; execution: string; verdict: string }[];
  };
};

type Pending = {
  id: string;
  spec: { selection: string; version: number; revision: string };
};
type Scope = {
  path: string;
  send: typeof post;
  pending?: Pending;
  setPending: (request?: Pending) => void;
};

function receiptTitle({ selection, version, state }: Receipt) {
  return [selection, version && "v" + version, "Job " + state]
    .filter(Boolean)
    .join(" · ");
}

function receiptNext({ state, summary }: Receipt) {
  return {
    accepted:
      "Ask the operator to check this ID before approval. Acceptance alone does not start a test.",
    queued:
      "Ask the operator to check for a scheduled approval before starting this job.",
    running: "Worker approved and claimed this job. Check again for results.",
    finished: summary
      ? "Review the shared results in Studio."
      : "No shared summary. Check sharing and retention with your operator.",
    cancelled: "No further action needed.",
  }[state];
}

function ReceiptDetails({
  receipt,
  scope,
  title,
}: {
  receipt: Receipt;
  scope: string;
  title: string;
}) {
  const { id } = receipt;
  const next = receiptNext(receipt);
  const detail = [scope, title, id, next].join(" · ");
  return (
    <>
      <div className="space-y-1">
        <p id="receipt-scope">{scope}</p>
        <p id="receipt-title">{title}</p>
        <code className="select-all">{id}</code>
        <p id="receipt-next">{next}</p>
      </div>
      <Copy key={detail} label="Copy receipt" value={detail} />
    </>
  );
}

function reviewStatus(value: NonNullable<Receipt["review"]>) {
  const { assignment } = value;
  const outcome = value.decision ? decisions[value.decision] : "No decision";
  const reviewer =
    assignment &&
    {
      mine: "Assigned to you",
      other: assignment.label
        ? "Assigned to " + assignment.label
        : "Assigned to another reviewer",
      unassigned: "No reviewer assigned",
      unavailable: "Assigned reviewer unavailable",
    }[assignment.state];
  return ["Human review", outcome, reviewer].filter(Boolean).join(" · ");
}

function JobReview({
  value,
  save,
  assign,
}: {
  value: NonNullable<Receipt["review"]>;
  save: (decision: string) => void;
  assign: (label: string | null) => void;
}) {
  const { assignment } = value;
  return (
    <section
      aria-label="Human review"
      className="space-y-2 border-t border-base-300 pt-3"
    >
      <p id="review-status" className="font-medium wrap-anywhere">
        {reviewStatus(value)}
      </p>
      {value.reviewed_at && (
        <p className="muted">
          Revision {value.revision} ·{" "}
          {new Date(value.reviewed_at).toLocaleString()}
        </p>
      )}
      {assignment?.can_assign && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            assign(String(new FormData(event.currentTarget).get("reviewer")));
          }}
        >
          <label className="block font-medium">
            Reviewer account label
            <input
              name="reviewer"
              required
              autoComplete="off"
              pattern="[a-z][a-z0-9_\-]{0,62}"
              title="Start with a lowercase letter. Use lowercase letters, digits, underscores and hyphens."
              maxLength={63}
              aria-describedby="assignment-help"
              className="input mt-1 w-full"
            />
          </label>
          <p id="assignment-help" className="muted">
            Enter the part before @ for a reviewer in this organization. Send
            them the receipt yourself. Assigning leaves access and decisions
            unchanged.
          </p>
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-sm">
              {assignment.state === "unassigned"
                ? "Assign reviewer"
                : "Change reviewer"}
            </button>
            {assignment.state !== "unassigned" && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => assign(null)}
              >
                Unassign
              </button>
            )}
          </div>
        </form>
      )}
      {value.can_review && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            save(String(new FormData(event.currentTarget).get("decision")));
          }}
        >
          <p className="muted">
            Team members who can read this summary will see the latest decision.
            Saving replaces it and leaves the test results unchanged.
          </p>
          <label className="block font-medium">
            Review outcome
            <select
              name="decision"
              required
              defaultValue=""
              className="select mt-1 w-full"
            >
              <option value="" disabled>
                Choose an outcome
              </option>
              <option value="pass">Pass</option>
              <option value="needs_work">Needs work</option>
              <option value="inconclusive">Inconclusive</option>
              {value.decision && value.decision !== "cleared" && (
                <option value="cleared">Clear decision</option>
              )}
            </select>
          </label>
          <button className="btn btn-sm btn-primary">Save review</button>
        </form>
      )}
    </section>
  );
}

function TeamQueue({
  path,
  send,
  pending,
  setPending,
  catalog,
  refreshCatalog,
  unavailable,
}: Scope & {
  catalog: Catalog;
  refreshCatalog: () => Promise<Catalog>;
  unavailable: () => void;
}) {
  const [queue, setQueue] = useState<Queue>();
  const [selection, setSelection] = useState("");
  const [lookup, setLookup] = useState("");
  const validId =
    /^(?:[a-f0-9]{32}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})$/i.test(
      lookup,
    );
  const confirmation = useRef<HTMLDivElement>(null);
  const notice = useRef<HTMLDivElement>(null);
  const [validate, setValidate] = useState(false);
  const [review, setReview] = useState("");
  const [newRequest, setNewRequest] = useState(false);
  const scope = path.slice("/jobs/".length).split("/").join(" / ");
  const active = useRef(true);
  useLayoutEffect(
    () => () => {
      active.current = false;
    },
    [],
  );
  function clearPending() {
    if (active.current) setPending();
    setSelection("");
  }
  const [receipt, setReceipt] = useState<Receipt>();
  const title = receipt
    ? receiptTitle(receipt)
    : review &&
      `${scope} · Verify this ID with the requester. Job details are private.`;
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const sharedReview = !busy && receipt?.summary && receipt.review;
  const announcement = [
    receipt ? title + ". " + receiptNext(receipt) : title,
    sharedReview && reviewStatus(sharedReview),
  ]
    .filter(Boolean)
    .join(" ");
  useLayoutEffect(() => {
    // Orca can miss a live region mounted with its message.
    if (notice.current)
      notice.current.textContent =
        document.activeElement === document.body ? "" : announcement;
  }, [announcement]);
  useLayoutEffect(() => {
    // Focus the receipt when it appears, unless the user has moved on.
    if (
      (receipt || (!busy && (error || review))) &&
      document.activeElement === document.body
    )
      confirmation.current?.focus();
  }, [busy, receipt, error, review]);
  async function act(
    action:
      | "submit"
      | "status"
      | "trace"
      | "download"
      | "cancel"
      | "recent"
      | "review"
      | "assign",
    id = "",
    refresh = false,
    value?: string | null,
  ) {
    const operation = action === "download" ? "trace" : action;
    let shared: Receipt | undefined;
    let file: Trace | undefined;
    const assigning = action === "assign";
    const outcome = (action === "review" || assigning) && receipt?.review;
    if (outcome) setLookup(id);
    setBusy(true);
    setError("");
    setReview("");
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
          const result: Receipt = await send(
            path + "/" + (request?.id ?? id) + "/" + operation,
            request?.spec ??
              (outcome
                ? {
                    revision: assigning
                      ? outcome.assignment?.revision
                      : outcome.revision,
                    evidence: outcome.evidence,
                    ...(assigning ? { reviewer: value } : { decision: value }),
                  }
                : {}),
          );
          if (!active.current) return;
          if (action === "download") {
            if (
              result.id !== id ||
              !result.trace ||
              JSON.stringify(result.trace) !== JSON.stringify(receipt?.trace)
            )
              throw new Error("unavailable");
            file = result.trace.file;
          }
          if (request)
            setReceipt({ ...result, selection: request.spec.selection });
          else if (action === "cancel")
            setReceipt({ id: result.id, state: result.state });
          else shared = result;
          confirmed = true;
          if (request || result.id === pending?.id) clearPending();
        } catch (e) {
          if (
            !active.current ||
            !(e instanceof Error) ||
            e.message !== "unavailable"
          )
            throw e;
          if (!request) {
            setError(
              assigning
                ? "Assignment unavailable or changed. Check status, the reviewer label and permissions before saving again."
                : outcome
                  ? "Review unavailable or changed. Check status and permissions before saving again."
                  : action === "cancel"
                    ? "Cancellation unconfirmed. The job may be unavailable or already running. Check its status with your operator."
                    : operation === "trace"
                      ? "Trace unavailable. Check status and sharing with your operator."
                      : "Job unavailable. Check the ID, scope and access.",
            );
          } else {
            // A rejection on retry says nothing about the original attempt.
            rejected = !pending;
            if (rejected) clearPending();
            refresh = true;
          }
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
      if (!active.current) return;
      const list: Queue = await send(path + "/recent");
      if (!active.current) return;
      if (!list.can_start && request) setReceipt(undefined);
      // Hold shared evidence until the queue confirms current read access.
      if (list.can_read && shared) {
        setReceipt(shared);
        if (file) downloadTrace(file);
      }
      setQueue(list);
      if (!list.can_start || list.jobs.some((j) => j.id === pending?.id)) {
        clearPending();
      } else if (request && !confirmed) {
        setError(
          rejected
            ? "Test was not queued. Review the current catalog and your access, then choose a test."
            : "Submission unconfirmed. Check the original job ID before creating another request.",
        );
      }
    } catch (e) {
      if (e instanceof Error && ["denied", "unavailable"].includes(e.message)) {
        clearPending();
        unavailable();
        return;
      }
      if (!request || confirmed) setQueue(undefined);
      setError(
        outcome
          ? (assigning ? "Assignment" : "Review") +
              " unconfirmed. Refresh the queue and check status before saving again."
          : rejected
            ? "Test was not queued. Refresh the queue to load the current catalog."
            : request && !confirmed
              ? "Submission unconfirmed. Check the request ID with your operator before retrying."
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
      {pending && queue?.can_start && !busy && (
        <div className="space-y-1 rounded-field bg-base-200 p-3">
          <p>
            {scope} · {pending.spec.selection} · v{pending.spec.version}
          </p>
          <p>
            Unconfirmed · Request ID{" "}
            <code className="select-all">{pending.id}</code>
          </p>
          <Copy
            label="Copy unconfirmed receipt"
            value={[
              scope,
              pending.spec.selection,
              "v" + pending.spec.version,
              "Submission unconfirmed",
              pending.id,
              "Check this ID with the operator before approving or retrying.",
            ].join(" · ")}
          />
        </div>
      )}
      {queue?.can_start && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (busy || (!selection && !pending)) return;
            setNewRequest(false);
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
              aria-required="true"
              value={pending?.spec.selection ?? selection}
              disabled={busy || !!pending}
              onChange={(e) => setSelection(e.target.value)}
            >
              <option value="">Choose a test</option>
              {pending && <option>{pending.spec.selection}</option>}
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
          {pending && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy}
              onClick={() => {
                clearPending();
                setNewRequest(true);
                setError("");
              }}
            >
              New request
            </button>
          )}
          {(pending || newRequest) && (
            <p className="muted" role="note">
              A new request uses a different ID. The original may still be
              queued and the test could run twice.
            </p>
          )}
        </form>
      )}
      {queue && (queue.can_read || queue.can_cancel) && (
        <details>
          <summary className="cursor-pointer py-1 font-medium">
            Find a job by ID
          </summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setValidate(true);
              if (!validId || busy) return;
              if (queue.can_read) void act("status", lookup);
              else {
                setReceipt(undefined);
                setError("");
                setReview(lookup);
              }
            }}
          >
            <label className="block">
              Job ID
              <input
                className="input w-full font-mono"
                value={lookup}
                autoComplete="off"
                disabled={busy}
                aria-invalid={validate && !validId}
                aria-describedby={validate && !validId ? "id-error" : undefined}
                onBlur={() => setValidate(!!lookup)}
                onChange={(e) => {
                  setLookup(e.target.value.trim());
                  setValidate(false);
                  setReview("");
                  setReceipt(undefined);
                }}
              />
            </label>
            {validate && !validId && (
              <p role="alert" id="id-error" className="text-error">
                Enter a full job UUID.
              </p>
            )}
            <button className="btn btn-sm mt-2" disabled={busy || !validId}>
              {queue.can_read ? "Check by ID" : "Review cancellation"}
            </button>
          </form>
        </details>
      )}
      <div
        className="sr-only"
        ref={notice}
        aria-live="polite"
        aria-atomic="true"
      />
      {(error || receipt || review) && (
        <div
          ref={confirmation}
          role={receipt ? "region" : undefined}
          aria-labelledby={receipt ? "receipt-title" : undefined}
          aria-describedby={
            sharedReview
              ? "receipt-scope receipt-next review-status"
              : receipt
                ? "receipt-scope receipt-next"
                : undefined
          }
          tabIndex={-1}
          className="space-y-2 rounded-field bg-base-200 p-3"
        >
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          {review && (
            <p>
              <span id="verify-job">{title}</span>{" "}
              <code className="select-all">{review}</code>
            </p>
          )}
          {receipt && (
            <>
              <ReceiptDetails scope={scope} receipt={receipt} title={title} />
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
                  {receipt.has_trace &&
                    !busy &&
                    (receipt.trace ? (
                      <section
                        className="space-y-2 border-t border-base-300 pt-3"
                        aria-label="Shared trace"
                      >
                        <p className="font-medium">
                          Redacted trace · {receipt.trace.scenario} · attempt{" "}
                          {receipt.trace.attempt}
                        </p>
                        <TraceFields trace={receipt.trace.file} />
                        <button
                          className="btn btn-sm"
                          onClick={() => act("download", receipt.id)}
                        >
                          Download redacted trace
                        </button>
                      </section>
                    ) : (
                      <button
                        className="btn btn-sm"
                        onClick={() => act("trace", receipt.id)}
                      >
                        View shared trace
                      </button>
                    ))}
                  {sharedReview && (
                    <JobReview
                      value={sharedReview}
                      assign={(label) =>
                        void act("assign", receipt.id, false, label)
                      }
                      save={(decision) =>
                        void act("review", receipt.id, false, decision)
                      }
                    />
                  )}
                </>
              )}
            </>
          )}
          {!busy &&
            queue?.can_cancel &&
            (review || receipt?.state === "queued") && (
              <div className="space-y-2">
                <p>
                  Only queued jobs can be cancelled. A running job will
                  continue.
                </p>
                {review || receipt?.selection ? (
                  <button
                    className="btn btn-sm"
                    aria-describedby={review ? "verify-job" : undefined}
                    onClick={() => act("cancel", review || receipt!.id)}
                  >
                    Confirm cancellation
                  </button>
                ) : (
                  <p>
                    Ask your operator to install queue migration 007 to preview
                    the selection.
                  </p>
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
                      aria-label={
                        "Review cancellation for " + j.selection + " " + j.id
                      }
                      onClick={() => act("status", j.id)}
                    >
                      Review cancellation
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

function scopeKey(session: Session, project: string, env: string) {
  return [session.context, session.label, session.org, project, env].join("/");
}

function ProjectDetails({
  path,
  jobs,
  send,
  pending,
  requestKey,
  setRequests,
}: Omit<Scope, "setPending"> & {
  jobs: boolean;
  requestKey: string;
  setRequests: React.Dispatch<
    React.SetStateAction<Record<string, Pending | undefined>>
  >;
}) {
  const setPending = useCallback(
    (request?: Pending) => {
      setRequests((previous) => ({ ...previous, [requestKey]: request }));
    },
    [requestKey, setRequests],
  );
  const [data, setData] = useState<Catalog | null>();
  useEffect(() => {
    let active = true;
    send(path).then(setData, (e) => {
      if (!active) return;
      if (e.message === "unavailable" || e.message === "denied") setPending();
      setData(null);
    });
    return () => {
      active = false;
    };
  }, [path, send, setPending]);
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
          send={send}
          pending={pending}
          setPending={setPending}
          catalog={data}
          unavailable={() => setData(null)}
          refreshCatalog={async () => {
            const latest: Catalog = await send(path);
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
  // Keep a verified sign-out bound to the last account through a connection loss.
  // null requires rechecking after an account change. undefined allows initial recovery.
  const [context, setContext] = useState<string | null>();
  const [requests, setRequests] = useState<Record<string, Pending | undefined>>(
    {},
  );
  const generation = useRef(0);
  const tabs = useRef<BroadcastChannel | null>(null);
  useEffect(() => {
    const channel = (tabs.current = new BroadcastChannel("studio-team"));
    channel.onmessage = () => {
      generation.current++;
      setContext(null);
      setSession(undefined);
      setRequests({});
      setExpanded("");
      setMessage("Sign-in changed in another tab. Check your session again.");
    };
    return () => channel.close();
  }, []);
  const send = useCallback(
    async (path: string, body?: unknown) => {
      const started = generation.current;
      try {
        return await post(path, body, context ?? undefined);
      } catch (e) {
        if (
          started === generation.current &&
          e instanceof Error &&
          e.message === "denied"
        ) {
          setContext(null);
          setSession(undefined);
          setRequests({});
        }
        throw e;
      }
    },
    [context],
  );
  const supported =
    typeof PublicKeyCredential !== "undefined" &&
    !!PublicKeyCredential.parseCreationOptionsFromJSON &&
    !!PublicKeyCredential.parseRequestOptionsFromJSON &&
    !!PublicKeyCredential.prototype.toJSON;

  async function act(
    action: "refresh" | "login" | "register" | "logout",
    code?: string,
  ) {
    const started = ++generation.current;
    setExpanded("");
    if (action !== "refresh") setRequests({});
    setBusy(true);
    setError("");
    setMessage("");
    let created = false;
    try {
      if (action === "logout") {
        if (context === null) return;
        await send("/sign-out");
        if (started !== generation.current) return;
        tabs.current?.postMessage("changed");
        setContext(undefined);
        setSession(null);
        setMessage("Signed out.");
        return;
      }
      if (action === "login" || action === "register") {
        const options = await post("/begin", { code });
        if (started !== generation.current) return;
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
        if (started !== generation.current) return;
        if (!key) throw new Error("cancelled");
        created = action === "register";
        if (action === "login") setSession(undefined);
        await post("/finish", key);
        if (started !== generation.current) return;
        if (action === "login") tabs.current?.postMessage("changed");
        if (action === "register") {
          setInvite(false);
          setMessage("Passkey saved. Sign in to confirm it works.");
          return;
        }
      }
      const current: Session | null = await post("/session");
      if (started !== generation.current) return;
      const allowed = new Set(
        current?.catalog && current.jobs
          ? current.scopes.map(([project, env]) =>
              scopeKey(current, project, env),
            )
          : [],
      );
      setRequests((previous) =>
        Object.fromEntries(
          Object.entries(previous).filter(([key]) => allowed.has(key)),
        ),
      );
      setContext(current?.context);
      setSession(current);
      if (!current && (action === "login" || (session && action === "refresh")))
        setMessage("Session ended. Sign in again.");
    } catch (e) {
      if (started !== generation.current) return;
      if (action === "logout" || action === "refresh") {
        setSession(undefined);
        if (action === "logout") setContext(null);
        setError(
          action === "logout"
            ? "Sign-out unconfirmed. Choose Retry to check the current session before signing out again."
            : "Can’t check your session. Check your connection and choose Retry.",
        );
        return;
      }
      if (action === "login" && e instanceof Error && e.message === "denied")
        setSession(null);
      if (created) {
        setInvite(false);
        setError(
          "Your device created a passkey, but enrollment is unconfirmed. Sign in first. If that fails, ask your operator to verify your access before creating another passkey.",
        );
        return;
      }
      setError(
        (e instanceof DOMException &&
          ["NotAllowedError", "AbortError"].includes(e.name)) ||
          (e instanceof Error && e.message === "cancelled")
          ? "Passkey request cancelled or unavailable. Try again with a compatible device."
          : e instanceof DOMException
            ? "This device couldn’t use the passkey. Check your browser and device or use a backup passkey."
            : e instanceof Error && e.message === "denied"
              ? invite
                ? "Check your invitation code. If it expired or was used, ask your operator for a new one."
                : "Couldn’t verify this passkey. Try another or contact your operator."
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
    <main className="grid min-h-dvh grid-cols-1 place-items-center bg-base-200 p-4 wrap-anywhere">
      <section
        className={`w-full min-w-0 rounded-box border border-base-300 bg-base-100 p-6 sm:p-9 ${session?.jobs ? "max-w-3xl" : "max-w-md"}`}
      >
        <div className="mb-7 flex items-center gap-2 font-semibold">
          <img
            src="/assets/switchback-teal.svg"
            width="20"
            height="20"
            alt=""
          />
          Agent Studio
        </div>
        <h1 ref={heading} tabIndex={-1}>
          {session !== null
            ? "Team access"
            : invite
              ? "Create a passkey"
              : "Sign in to your team"}
        </h1>
        <div
          aria-live="polite"
          aria-atomic="true"
          className="text-primary mt-3 empty:mt-0"
        >
          {message}
        </div>
        <div className="mt-3 space-y-4">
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
                        const key = scopeKey(session, project, env);
                        const open = expanded === path;
                        const label = project + " / " + env;
                        return (
                          <li className="py-2" key={key}>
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
                            {session.catalog && open && (
                              <ProjectDetails
                                pending={requests[key]}
                                requestKey={key}
                                setRequests={setRequests}
                                send={send}
                                path={path}
                                jobs={session.jobs}
                              />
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
                  disabled={busy || context === null}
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
          {session === null && (
            <details>
              <summary className="cursor-pointer py-2 font-medium">
                Can’t use your passkey?
              </summary>
              <p>
                Cancelled the prompt? Try again on a supported device. If you
                lost your device, use a backup passkey. Otherwise contact your
                operator to verify your identity, reset access and issue a new
                invitation.
              </p>
            </details>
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
