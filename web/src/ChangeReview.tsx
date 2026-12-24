import { useEffect, useRef, useState } from "react";
import { Copy } from "./Evidence";
import { api } from "./types";

export const decisions = {
  accepted: "Accepted",
  changes_requested: "Changes requested",
  cleared: "Cleared",
} as const;

export type ReviewDecision = keyof typeof decisions;

type ReviewEntry = {
  revision: number;
  decision: ReviewDecision;
  note: string;
  run_id: string;
  client: string;
  at: string;
};

type Review = { change: string; revision: number; entries: ReviewEntry[] };

export function ChangeReview({
  change,
  refresh,
  restoreRevision,
  restoreScroll,
  open,
}: {
  change: string;
  refresh: number;
  restoreRevision?: number;
  restoreScroll?: number;
  open: (id: string, revision: number) => void;
}) {
  const [review, setReview] = useState<Review>();
  const [refreshing, setRefreshing] = useState(true);
  const details = useRef<HTMLDetailsElement>(null);
  const pending = useRef(restoreRevision);
  const [decision, choose] = useState<ReviewDecision | "">("");
  const [note, setNote] = useState("");
  const [run, setRun] = useState("");
  const [shareNote, includeNote] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  const [status, report] = useState("");
  const path = "change-review";
  const query = path + "?" + new URLSearchParams({ change });
  function apply(next: Review) {
    setReview((current) =>
      !current || next.revision >= current.revision ? next : current,
    );
  }
  useEffect(() => {
    const controller = new AbortController();
    setRefreshing(true);
    api<Review>(query, undefined, "GET", false, controller.signal)
      .then(
        (data) => {
          if (!controller.signal.aborted) {
            apply(data);
            includeNote(false);
            fail("");
          }
        },
        (error) => {
          if (!controller.signal.aborted) fail(error.message);
        },
      )
      .finally(() => {
        if (!controller.signal.aborted) setRefreshing(false);
      });
    return () => controller.abort();
  }, [query, refresh]);
  useEffect(() => {
    if (!review || pending.current === undefined || !details.current) return;
    const revision = pending.current;
    pending.current = undefined;
    const root = details.current;
    root.open = true;
    const dialog = root.closest("dialog");
    const active = document.activeElement;
    if (
      dialog?.contains(active) &&
      active !== dialog &&
      !active?.matches("[data-change-back]")
    )
      return;
    if (dialog && restoreScroll !== undefined) dialog.scrollTop = restoreScroll;
    const link =
      root.querySelector<HTMLElement>(`[data-review-link="${revision}"]`) ??
      root.querySelector<HTMLElement>("summary");
    link?.focus({ preventScroll: true });
    link?.scrollIntoView({ block: "nearest" });
  }, [review, restoreScroll]);
  async function save(reload = false) {
    setBusy(true);
    fail("");
    report("");
    try {
      const next = reload
        ? await api<Review>(query)
        : await api<Review>(path, {
            change,
            revision: review?.revision ?? 0,
            decision,
            note: note.trim(),
            run_id: run.trim(),
          });
      apply(next);
      includeNote(false);
      if (!reload) {
        setNote("");
        setRun("");
        choose("");
        report("Review outcome recorded.");
      } else report("Latest review loaded. Your draft is still here.");
    } catch (error) {
      fail((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const latest = review?.entries[0];
  const recorded = latest && latest.decision !== "cleared";
  return (
    <details ref={details} className="cardline p-3 space-y-3">
      <summary className="cursor-pointer font-semibold">
        Human review{recorded ? " · " + decisions[latest.decision] : ""}
      </summary>
      <p className="muted">
        Record an outcome when it fits your release process. Automated verdicts
        and release gates use their existing rules.
      </p>
      <form
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <fieldset
          disabled={busy || refreshing || !review}
          className="space-y-2"
        >
          <legend className="sr-only">Record a review outcome</legend>
          <label className="field grid-cols-1">
            Review outcome
            <select
              className="select"
              value={decision}
              required
              onChange={(event) =>
                choose(event.target.value as ReviewDecision | "")
              }
            >
              <option value="">Choose an outcome</option>
              <option value="accepted">Accepted</option>
              <option value="changes_requested">Changes requested</option>
              {recorded && !refreshing && (
                <option value="cleared">Clear current outcome</option>
              )}
            </select>
          </label>
          <label className="field grid-cols-1">
            Evidence run ID (optional)
            <input
              className="input font-mono"
              maxLength={32}
              pattern="[a-f0-9]{32}"
              value={run}
              onChange={(event) => setRun(event.target.value)}
            />
          </label>
          <label className="field grid-cols-1">
            Review note (optional)
            <textarea
              className="textarea w-full"
              maxLength={2000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <button className="btn btn-sm btn-primary" disabled={!decision}>
            Save review outcome
          </button>
        </fieldset>
      </form>
      {error && (
        <div className="space-y-2">
          <p role="alert">{error}</p>
          <button
            className="btn btn-sm"
            disabled={busy}
            onClick={() => void save(true)}
          >
            Load latest review
          </button>
        </div>
      )}
      {status && <p role="status">{status}</p>}
      {recorded && (
        <div className="space-y-2">
          {latest.note && (
            <label className="flex items-start gap-2">
              <input
                className="checkbox checkbox-sm"
                type="checkbox"
                checked={shareNote}
                onChange={(event) => includeNote(event.target.checked)}
              />
              Include review note in copied summary
            </label>
          )}
          <Copy
            label="Copy review summary"
            value={[
              change,
              "Human review · " + decisions[latest.decision],
              "Recorded " + latest.at,
              ...(shareNote && latest.note ? [latest.note] : []),
            ].join("\n")}
          />
        </div>
      )}
      {review?.entries.length ? (
        <section className="space-y-2">
          <h4>Recent review history</h4>
          <ol className="divide-y divide-base-300">
            {review.entries.map((entry) => (
              <li key={entry.revision} className="py-2">
                <strong>{decisions[entry.decision]}</strong>
                <p className="muted">
                  {new Date(entry.at).toLocaleString()} · {entry.client}
                </p>
                {entry.note && (
                  <p className="whitespace-pre-wrap wrap-anywhere">
                    {entry.note}
                  </p>
                )}
                {entry.run_id && (
                  <button
                    className="linkbtn"
                    data-review-link={entry.revision}
                    onClick={() => open(entry.run_id, entry.revision)}
                  >
                    Open evidence run {entry.run_id.slice(0, 8)}
                  </button>
                )}
              </li>
            ))}
          </ol>
        </section>
      ) : null}
    </details>
  );
}
