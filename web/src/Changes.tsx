import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronRight, RefreshCw } from "lucide-react";
import { api, type Summary } from "./types";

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
  }[];
};

export function Changes({ open }: { open: (id: string) => void }) {
  const [search, setSearch] = useState("");
  const [offset, page] = useState(0);
  const [selected, select] = useState<string>();
  const [runOffset, runPage] = useState(0);
  const [result, setResult] = useState<Coverage | Summary[]>();
  const [error, setError] = useState("");
  const [refresh, reload] = useState(0);
  const back = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listing = selected === undefined;
  const start = listing ? offset : runOffset;
  const move = listing ? page : runPage;
  useEffect(() => {
    queueMicrotask(() => (listing ? input : back).current?.focus());
  }, [listing]);
  useEffect(() => {
    let current = true;
    setError("");
    setResult(undefined);
    const params = new URLSearchParams({ offset: String(start) });
    if (selected === undefined) params.set("search", search);
    else params.set("change", selected);
    api<Coverage | Summary[]>((listing ? "changes?" : "runs?") + params)
      .then((data) => {
        if (current) setResult(data);
      })
      .catch((err) => {
        if (current) setError(err.message);
      });
    return () => {
      current = false;
    };
  }, [start, search, selected, listing, refresh]);
  const runs = Array.isArray(result) ? result : undefined;
  const coverage = Array.isArray(result) ? undefined : result;
  const count = runs?.length ?? coverage?.items.length;
  return (
    <section className="p-4 space-y-3">
      <div className="flex gap-2 items-center">
        {listing ? (
          <form
            className="flex gap-2 flex-1 min-w-0"
            onSubmit={(event) => {
              event.preventDefault();
              setSearch(input.current?.value.trim() ?? "");
              page(0);
              reload(refresh + 1);
            }}
          >
            <input
              type="search"
              className="input input-sm w-full min-w-0"
              ref={input}
              defaultValue={search}
              aria-label="Find a change"
              placeholder="Find a change…"
              maxLength={200}
            />
            <button className="btn btn-sm">Search</button>
          </form>
        ) : (
          <button
            ref={back}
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
      {!listing && (
        <h3 className="wrap-anywhere">{selected || "Untagged runs"}</h3>
      )}
      {error && (
        <p role="alert" className="text-error">
          {error}
        </p>
      )}
      {!error && !result && <p role="status">Loading…</p>}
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
            <button
              className="btn btn-sm"
              onClick={() => {
                runPage(0);
                select("");
              }}
            >
              Untagged runs
            </button>
          )}
        </div>
      )}
      {count === 0 && (
        <p role="status">
          {listing && !search && !offset
            ? "Enter a change reference when you run a scenario or suite to group the results here."
            : "No results on this page."}
        </p>
      )}
      <div className="divide-y divide-base-300">
        {coverage?.items.map((c) => (
          <button
            key={c.change}
            className="row"
            onClick={() => {
              runPage(0);
              select(c.change);
            }}
          >
            <span className="min-w-0 grow">
              <strong>{c.change}</strong>
              <span className="block muted">
                {new Date(c.latest).toLocaleString()} · {c.actors.join(", ")} ·
                Targets {c.targets} · Scenarios {c.scenarios}
              </span>
              <span className="flex gap-x-3 flex-wrap mt-1">
                <span>
                  {c.judged}/{c.runs} judged
                </span>
                <span className={c.failed ? "fail" : ""}>
                  {c.failed} failed
                </span>
                <span className={c.inconclusive ? "inconclusive" : ""}>
                  {c.inconclusive} inconclusive
                </span>
                <span className={c.passed ? "pass" : ""}>
                  {c.passed} passed
                </span>
              </span>
              {(c.errors > 0 || c.cancelled > 0) && (
                <span className="block muted">
                  Execution errors {c.errors} · Cancelled {c.cancelled}
                </span>
              )}
            </span>
            <ChevronRight />
          </button>
        ))}
        {runs?.map((r) => (
          <button key={r.id} className="row" onClick={() => open(r.id)}>
            <span className="grow min-w-0">
              <strong>{r.name}</strong>
              <span className="block muted">
                {new Date(r.started).toLocaleString()} · {r.actor} · {r.target}
              </span>
              <span className="capitalize">{r.execution} · </span>
              <span className={r.busy || r.grading_error ? "" : r.verdict}>
                {r.busy
                  ? "In progress"
                  : r.grading_error
                    ? "Grading interrupted"
                    : r.verdict}
              </span>
            </span>
            <ChevronRight />
          </button>
        ))}
      </div>
      {(start > 0 || count === 100) && (
        <div className="flex gap-2 items-center justify-between">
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
    </section>
  );
}
