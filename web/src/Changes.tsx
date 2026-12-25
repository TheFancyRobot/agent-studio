import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronRight, RefreshCw } from "lucide-react";
import { api, type Percentiles, type Summary } from "./types";
import { recordedTarget } from "./Targets";
import { ChangeReview, decisions, type ReviewDecision } from "./ChangeReview";

type Coverage = {
  total: number;
  tagged: number;
  distinct: number;
  actors: Record<string, number>;
  items: {
    change: string;
    runs: number;
    targets: number;
    scenarios: number;
    judged: number;
    passed: number;
    failed: number;
    inconclusive: number;
    errors: number;
    cancelled: number;
    actors: string[];
    latest: string;
    review?: Exclude<ReviewDecision, "cleared">;
  }[];
};

const metrics = [
  ["fail", "failed", "Failed"],
  ["inconclusive", "inconclusive", "Inconclusive"],
  ["pass", "passed", "Passed"],
  ["error", "errors", "Execution errors"],
  ["cancelled", "cancelled", "Cancelled"],
] as const;

export type Investigation = {
  allRuns: boolean;
  inbox?: boolean;
  search: string;
  offset: number;
  runOffset: number;
  selected?: string;
  metric: string;
  row: string;
  reviewRevision?: number;
  scroll: number;
  trends?: string;
  trendOriginal?: boolean;
};

type TrendRelease = {
  change: string;
  runs: { id: string; has_attempts: boolean }[];
  planned: number;
  missing: number;
  unjudged: number;
  cancelled: number;
  errors: number;
  passed: number;
  failed: number;
  inconclusive: number;
  unstable: boolean;
  reply_ms: Percentiles & { replies: number };
};

type Trend = {
  id: string;
  dataset: string;
  revision: string;
  case: string;
  template: string;
  target: string;
  environment: string | null;
  adapter: string;
  criterion: string;
  graded: boolean;
  releases: TrendRelease[];
};

function ReleaseTrends({
  restore,
  open,
  refresh,
}: {
  restore?: Investigation;
  open: (id: string, cohort: string, scroll: number, original: boolean) => void;
  refresh: number;
}) {
  const [report, setReport] = useState<{
    cohorts: Trend[];
    truncated: boolean;
  }>();
  const [issue, setIssue] = useState("");
  const focus = useRef(restore);
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    setIssue("");
    api<{ cohorts: Trend[]; truncated: boolean }>(
      "release-trends",
      undefined,
      "GET",
      false,
      controller.signal,
    ).then(
      (result) => {
        if (!controller.signal.aborted) setReport(result);
      },
      (error) => {
        if (!controller.signal.aborted) setIssue(error.message);
      },
    );
    return () => controller.abort();
  }, [refresh]);
  useEffect(() => {
    if (!focus.current) return;
    function cancelRestore() {
      focus.current = undefined;
    }
    document.addEventListener("keydown", cancelRestore);
    document.addEventListener("pointerdown", cancelRestore);
    return () => {
      document.removeEventListener("keydown", cancelRestore);
      document.removeEventListener("pointerdown", cancelRestore);
    };
  }, []);
  useEffect(() => {
    if (!report || !focus.current) return;
    const pending = focus.current;
    focus.current = undefined;
    const target = section.current?.querySelector<HTMLButtonElement>(
      '[data-trend-run="' + CSS.escape(pending.row) + '"]',
    );
    if (!target) {
      section.current?.focus();
      return;
    }
    const dialog = target.closest("dialog");
    if (dialog) dialog.scrollTop = pending.scroll;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "nearest" });
  }, [report]);
  return (
    <section
      className="space-y-2"
      aria-label="Release trends"
      ref={section}
      tabIndex={-1}
    >
      <p className="muted">
        Original attempts from the latest 200 finished dataset runs with change
        references. Each group uses the same case revision, target and grading
        setup.
      </p>
      {issue && <p role="alert">{issue}</p>}
      {!report && !issue && <p role="status">Loading release trends…</p>}
      {report?.truncated && (
        <p className="muted">Older runs are outside this view.</p>
      )}
      {report?.cohorts.length === 0 && (
        <p role="status">
          Run a dataset with a change reference to start a trend.
        </p>
      )}
      {report?.cohorts.map((cohort) => (
        <details
          className="cardline p-3 space-y-2 wrap-anywhere"
          key={cohort.id}
          open={restore?.trends === cohort.id || undefined}
        >
          <summary className="cursor-pointer">
            {cohort.case} · {cohort.dataset} · {cohort.target} ·{" "}
            {cohort.releases.length}{" "}
            {cohort.releases.length === 1 ? "change" : "changes"}
            {!cohort.graded && " · No original grade"}
          </summary>
          <p className="muted">
            Dataset {cohort.revision.slice(0, 8)} · {cohort.template}
            {cohort.graded && " · checks " + cohort.criterion.slice(0, 8)} ·
            setup {cohort.id.slice(0, 8)}
            {cohort.environment && " · " + cohort.environment}
          </p>
          <ul className="space-y-2">
            {cohort.releases.map((release) => (
              <li
                key={release.change}
                className="border-t border-base-300 pt-2"
              >
                <p className="font-semibold">{release.change}</p>
                <p className="muted">
                  {release.passed + release.failed
                    ? `${release.passed} of ${release.passed + release.failed} decisive attempts passed`
                    : "No decisive attempts"}{" "}
                  · {release.planned} planned
                  {release.inconclusive > 0 &&
                    " · " + release.inconclusive + " inconclusive"}
                  {release.unjudged > 0 &&
                    " · " + release.unjudged + " unjudged"}
                  {release.missing > 0 && " · " + release.missing + " missing"}
                  {release.unstable && " · Unstable"}
                </p>
                {(release.cancelled > 0 || release.errors > 0) && (
                  <p className="muted">
                    Runs · {release.runs.length} total · {release.errors} with
                    errors · {release.cancelled} cancelled
                  </p>
                )}
                <p className="muted">
                  {release.reply_ms.replies ? (
                    <>
                      Reply time · {release.reply_ms.count} of{" "}
                      {release.reply_ms.replies} measured
                      {release.reply_ms.count > 0 && (
                        <>
                          {" "}
                          · p50 {release.reply_ms.p50} ms · p95{" "}
                          {release.reply_ms.p95} ms
                        </>
                      )}
                    </>
                  ) : (
                    "No agent replies"
                  )}
                </p>
                <div className="flex flex-wrap gap-2">
                  {release.runs.map(({ id, has_attempts }) => (
                    <button
                      key={id}
                      className="btn btn-sm btn-ghost"
                      data-trend-run={id}
                      onClick={(event) =>
                        open(
                          id,
                          cohort.id,
                          event.currentTarget.closest("dialog")?.scrollTop ?? 0,
                          cohort.graded && has_attempts,
                        )
                      }
                    >
                      {cohort.graded ? "Run" : "Latest for run"}{" "}
                      {id.slice(0, 8)}
                      <span className="sr-only"> for {release.change}</span>
                    </button>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </section>
  );
}

export function Changes({
  restore,
  open,
  historySearch,
  inbox = false,
  openInbox,
}: {
  restore?: Investigation;
  open: (id: string, investigation: Investigation) => void;
  historySearch?: string;
  inbox?: boolean;
  openInbox?: () => void;
}) {
  const allRuns = inbox || historySearch !== undefined;
  const [showTrends, toggleTrends] = useState(!!restore?.trends);
  const [search, setSearch] = useState(restore?.search ?? historySearch ?? "");
  const [offset, page] = useState(restore?.offset ?? 0);
  const [selected, select] = useState(restore?.selected);
  const [runOffset, runPage] = useState(restore?.runOffset ?? 0);
  const [metric, filter] = useState(restore?.metric ?? "");
  function show(change: string, value = "") {
    runPage(0);
    filter(value);
    select(change);
  }
  const [result, setResult] = useState<Coverage | Summary[]>();
  const [error, setError] = useState("");
  const [refresh, reload] = useState(0);
  const back = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listing = selected === undefined;
  const start = listing ? offset : runOffset;
  const summary = useRef<HTMLParagraphElement>(null);
  const pending = useRef(restore);
  const [removed, setRemoved] = useState(false);
  useEffect(() => {
    if (!pending.current) return;
    function cancelRestore() {
      pending.current = undefined;
    }
    document.addEventListener("keydown", cancelRestore);
    document.addEventListener("pointerdown", cancelRestore);
    return () => {
      document.removeEventListener("keydown", cancelRestore);
      document.removeEventListener("pointerdown", cancelRestore);
    };
  }, []);
  useEffect(() => {
    if (!result || !pending.current || pending.current.trends) return;
    const snapshot = pending.current;
    pending.current = undefined;
    if (snapshot.reviewRevision !== undefined) return;
    const dialog = summary.current?.closest("dialog");
    const row = dialog?.querySelector<HTMLButtonElement>(
      '[data-run="' + CSS.escape(snapshot.row) + '"]',
    );
    if (dialog && row) {
      dialog.scrollTop = snapshot.scroll;
      row.focus({ preventScroll: true });
      row.scrollIntoView({ block: "nearest" });
    } else {
      setRemoved(true);
      (listing ? input : back).current?.focus();
    }
  }, [result, listing]);
  function move(offset: number) {
    (listing ? page : runPage)(offset);
    summary.current?.focus();
  }
  useEffect(() => {
    queueMicrotask(() => (listing ? input : back).current?.focus());
  }, [listing]);
  useEffect(() => {
    let current = true;
    setRemoved(false);
    setError("");
    setResult(undefined);
    const params = new URLSearchParams({ offset: String(start) });
    if (inbox) params.set("inbox", "true");
    if (selected === undefined) params.set("search", search);
    else {
      params.set("change", selected);
      if (metric) params.set("metric", metric);
    }
    api<Coverage | Summary[]>(
      (listing && !allRuns ? "changes?" : "runs?") + params,
    )
      .then((data) => {
        if (current) setResult(data);
      })
      .catch((err) => {
        if (current) setError(err.message);
      });
    return () => {
      current = false;
    };
  }, [start, search, selected, listing, refresh, metric, allRuns, inbox]);
  const runs = Array.isArray(result) ? result : undefined;
  const coverage = Array.isArray(result) ? undefined : result;
  const count = runs?.length ?? coverage?.items.length;
  let message = "";
  if (!result && !error) message = "Loading…";
  else if (count === 0) {
    if (inbox && !offset) message = "No matching open triage items.";
    else if (allRuns && !offset)
      message = "No matching runs in this workspace.";
    else if (listing && !search && !offset)
      message =
        "Enter a change reference when you run a scenario or suite to group the results here.";
    else message = "No results on this page.";
  } else if (count && (allRuns || start || count === 100)) {
    message = `Showing ${runs ? "runs" : "changes"} ${start + 1}–${start + count}`;
  }
  function openEvidence(id: string, reviewRevision?: number) {
    open(id, {
      allRuns,
      inbox,
      search,
      offset,
      runOffset,
      selected,
      metric,
      row: id,
      reviewRevision,
      scroll: summary.current?.closest("dialog")?.scrollTop ?? 0,
    });
  }
  return (
    <section className="p-[min(4vw,1rem)] space-y-3">
      <div className="flex flex-wrap gap-2 items-center">
        {listing ? (
          <form
            className="contents"
            onSubmit={(event) => {
              event.preventDefault();
              setSearch(input.current?.value.trim() ?? "");
              page(0);
              reload(refresh + 1);
            }}
          >
            <input
              type="search"
              className="input input-sm flex-auto w-auto min-w-[min(100%,7rem)]"
              ref={input}
              defaultValue={search}
              aria-label={
                inbox
                  ? "Search review inbox"
                  : allRuns
                    ? "Search run history"
                    : "Find a change"
              }
              placeholder={allRuns ? "Find a run…" : "Find a change…"}
              maxLength={200}
            />
            <button className="btn btn-sm">Search</button>
          </form>
        ) : (
          <button
            ref={back}
            data-change-back
            className="btn btn-sm btn-ghost"
            onClick={() => select(undefined)}
          >
            <ArrowLeft /> All changes
          </button>
        )}
        <button
          className="btn btn-sm btn-ghost ml-auto"
          aria-label="Refresh results"
          onClick={() => reload(refresh + 1)}
        >
          <RefreshCw />
        </button>
      </div>
      {listing && !allRuns && (
        <>
          <button
            className="btn btn-sm"
            aria-expanded={showTrends}
            onClick={() => toggleTrends(!showTrends)}
          >
            Release trends
          </button>
          {showTrends && (
            <ReleaseTrends
              refresh={refresh}
              restore={restore?.trends ? restore : undefined}
              open={(id, trends, scroll, trendOriginal) =>
                open(id, {
                  allRuns,
                  search,
                  offset,
                  runOffset,
                  selected,
                  metric,
                  row: id,
                  scroll,
                  trends,
                  trendOriginal,
                })
              }
            />
          )}
        </>
      )}
      {openInbox && listing && !allRuns && (
        <button className="btn btn-sm" onClick={openInbox}>
          Review inbox
        </button>
      )}
      {allRuns && (
        <p className="muted">
          {inbox
            ? "Runs marked Investigating or Confirmed in this workspace. Search by owner, change or scenario."
            : "Search all runs by ID, scenario, change, target, status, owner or disposition. Results are shown 100 at a time."}
        </p>
      )}
      {selected !== undefined && (
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h3 className="wrap-anywhere">{selected || "Untagged runs"}</h3>
          <label className="field">
            Run filter
            <select
              className="select select-sm"
              value={metric}
              onChange={(e) => show(selected, e.target.value)}
            >
              <option value="">All runs</option>
              {metrics.map(([value, , label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {selected && (
        <ChangeReview
          key={selected}
          change={selected}
          refresh={refresh}
          restoreRevision={restore?.reviewRevision}
          restoreScroll={restore?.scroll}
          restoreRun={restore?.row}
          open={openEvidence}
        />
      )}
      {removed && (
        <p role="status">
          That run is no longer on this page. Refresh or adjust the filter to
          find it.
        </p>
      )}
      {error && (
        <p role="alert" className="text-error">
          {error}
        </p>
      )}
      {coverage && (
        <div className="flex gap-2 flex-wrap items-center justify-between">
          <div>
            <strong>
              {coverage.tagged} of {coverage.total} runs tagged
            </strong>
            {coverage.total > 0 && (
              <> ({Math.floor((100 * coverage.tagged) / coverage.total)}%)</>
            )}
            <div className="muted">
              Workspace · {coverage.distinct}{" "}
              {coverage.distinct === 1 ? "change" : "changes"}{" "}
              {coverage.total > 0 && " · "}{" "}
              {Object.entries(coverage.actors)
                .map(([name, count]) => name + " " + count)
                .join(" · ")}
            </div>
          </div>
          {coverage.tagged < coverage.total && (
            <button className="btn btn-sm" onClick={() => show("")}>
              Untagged runs
            </button>
          )}
        </div>
      )}
      {(start > 0 || count === 100) && (
        <div className="flex flex-wrap gap-2 items-center justify-between">
          <button
            className="btn btn-sm"
            disabled={!start}
            onClick={() => move(start - 100)}
          >
            Previous
          </button>
          <span role="status">Page {start / 100 + 1}</span>
          <button
            className="btn btn-sm"
            disabled={count !== 100}
            onClick={() => move(start + 100)}
          >
            Next
          </button>
        </div>
      )}
      <p ref={summary} role="status" tabIndex={-1}>
        {message}
      </p>
      <div className="divide-y divide-base-300">
        {coverage?.items.map((c) => (
          <div
            key={c.change}
            role="group"
            aria-label={c.change}
            className="py-1"
          >
            <button className="row" onClick={() => show(c.change)}>
              <span className="min-w-0 grow">
                <strong>{c.change}</strong>
                {c.review && (
                  <span className="block">
                    Human review · {decisions[c.review]}
                  </span>
                )}
                <span className="block muted">
                  {new Date(c.latest).toLocaleString()} · {c.actors.join(", ")}{" "}
                  · Targets {c.targets} · Scenarios {c.scenarios}
                </span>
              </span>
              <span className="shrink-0">
                {c.judged}/{c.runs} judged
              </span>
              <ChevronRight />
            </button>
            <div className="flex gap-1 flex-wrap px-1 pb-1">
              {metrics.map(([value, key, label]) => {
                const count = c[key];
                if (!count && (value === "error" || value === "cancelled"))
                  return null;
                return (
                  <button
                    key={value}
                    disabled={!count}
                    className={
                      "btn btn-sm btn-ghost " +
                      (count
                        ? "underline underline-offset-4 " + value
                        : "muted font-normal")
                    }
                    onClick={() => show(c.change, value)}
                  >
                    {count}{" "}
                    {value === "error" && count === 1
                      ? "execution error"
                      : label.toLowerCase()}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        {runs?.map((r) => (
          <button
            key={r.id}
            data-run={r.id}
            className="row"
            onClick={() => openEvidence(r.id)}
          >
            <span className="grow min-w-0">
              <strong>{r.name}</strong>{" "}
              <code title={r.id}>{r.id.slice(0, 8)}</code>
              {allRuns && r.change && <span className="block">{r.change}</span>}
              <span className="block muted">
                {new Date(r.started).toLocaleString()} · {r.actor} ·{" "}
                {recordedTarget(r)}
              </span>
              <span className="capitalize">{r.execution} · </span>
              <span className={r.busy || r.grading_error ? "" : r.verdict}>
                {r.busy
                  ? "In progress"
                  : r.grading_error
                    ? "Grading interrupted"
                    : r.verdict}
              </span>
              {r.disposition && (
                <span className="block muted">
                  {r.disposition} · {r.owner || "Unassigned"}
                </span>
              )}
            </span>
            <ChevronRight />
          </button>
        ))}
      </div>
    </section>
  );
}
