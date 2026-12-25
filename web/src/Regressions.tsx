import { useEffect, useRef, useState } from "react";
import { Copy } from "./Evidence";
import { api, type DeploymentCheck, type Run, type Summary } from "./types";
import { AgentVersion, ObservedDeployment } from "./Provenance";
import { ComparedVoiceTiming, type VoiceTimingCohort } from "./VoiceTiming";

type Choice = Pick<Summary, "id" | "started" | "target" | "change">;
type Member = {
  id: string;
  target: string;
  outcome: string;
  project_revision: string;
  provenance: Run["provenance"];
  deployment_checks?: (DeploymentCheck | null)[];
  planned: number;
  attempts: string[] | null;
  case?: { id: string; revision: string };
};
type Report = {
  baseline: string;
  current: string;
  coverage: { comparable: number; total: number };
  voice_timing?: VoiceTimingCohort[];
  rows: {
    scenario: string;
    status: string;
    before: Member | null;
    after: Member | null;
  }[];
};

function scenarioLabel(row: Report["rows"][number]) {
  return row.after?.case?.id ?? row.before?.case?.id ?? row.scenario;
}

const statuses = [
  ["", "All scenarios"],
  ["regressed", "Regressed"],
  ["recovered", "Recovered"],
  ["unchanged", "Unchanged"],
  ["unmatched", "Unmatched"],
  ["setup_changed", "Setup changed"],
  ["incomplete", "Incomplete"],
  ["pending", "Pending"],
  ["interactive", "Interactive"],
] as const;

export type LaunchInvestigation = {
  comparison: true;
  baseline: string;
  status: string;
  search: string;
  sort: string;
  row: string;
  scroll: number;
};

function download(report: Report) {
  const link = document.createElement("a");
  link.download = `regressions-${report.baseline.slice(0, 8)}-${report.current.slice(0, 8)}.json`;
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function attempts({ planned, attempts }: Member) {
  if (!attempts) return "Original grades unavailable";
  const mixed = new Set(attempts).size > 1;
  return (
    <div>
      {mixed && <strong>Mixed · </strong>}
      {attempts.filter((v) => v === "pass").length} of {planned} passed
      {attempts.length < planned && ` · ${planned - attempts.length} missing`}
    </div>
  );
}

export function Regressions({
  id,
  open,
  preview,
  restore,
}: {
  id: string;
  open: (id: string, original: boolean, review: LaunchInvestigation) => void;
  preview: (baseline: string) => void;
  restore?: LaunchInvestigation;
}) {
  const [choices, setChoices] = useState<Choice[]>();
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api<Choice[]>(
      "runs/" + id + "/baselines",
      undefined,
      "GET",
      false,
      controller.signal,
    )
      .then(setChoices)
      .catch(() => {
        if (!controller.signal.aborted) setUnavailable(true);
      });
    return () => controller.abort();
  }, [id]);
  const [query, setQuery] = useState({ baseline: restore?.baseline ?? "" });
  const [baseline, setBaseline] = useState(query.baseline);
  const [status, setStatus] = useState(restore?.status ?? "");
  const [search, setSearch] = useState(restore?.search ?? "");
  const [filtering, setFiltering] = useState(false);
  const [announce, setAnnounce] = useState(false);
  const [sort, setSort] = useState(restore?.sort ?? "regressions");
  const results = useRef<HTMLDivElement>(null);
  const summary = useRef<HTMLHeadingElement>(null);
  const pending = useRef<LaunchInvestigation | "summary" | undefined>(
    restore ?? "summary",
  );
  const changed = baseline.trim() !== query.baseline;
  const [report, show] = useState<Report>();
  const [error, fail] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<Report>(
      "runs/" + id + "/regressions?" + new URLSearchParams(query),
      undefined,
      "GET",
      false,
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) show(data);
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(e.message);
      });
    return () => controller.abort();
  }, [id, query]);
  useEffect(() => {
    if ((!report && !error) || !pending.current) return;
    if (pending.current === "summary") {
      pending.current = undefined;
      summary.current?.focus();
      return;
    }
    const { row, scroll } = pending.current;
    pending.current = undefined;
    const dialog = results.current?.closest("dialog");
    if (!dialog) return;
    const result = dialog.querySelector<HTMLButtonElement>(
      '[data-result="' + CSS.escape(row) + '"]',
    );
    if (result) {
      dialog.scrollTop = scroll;
      result.focus({ preventScroll: true });
      result.scrollIntoView({ block: "nearest" });
    } else dialog.querySelector<HTMLInputElement>("input")?.focus();
  }, [report, error]);
  const total = report?.rows.length ?? 0;
  const unmatchedCount =
    report?.rows.filter((row) => !row.before || !row.after).length ?? 0;
  const counts = report
    ? [
        `${report.rows.filter((row) => row.status === "regressed").length} regressed`,
        `${report.rows.filter((row) => row.status === "recovered").length} recovered`,
        `${report.coverage.comparable} of ${report.coverage.total} comparable`,
        `${unmatchedCount} unmatched`,
      ].join(" · ")
    : "Loading results…";
  const rows = (report?.rows ?? []).filter(
    (row) =>
      (!status ||
        (status === "unmatched"
          ? !row.before || !row.after
          : row.status === status)) &&
      scenarioLabel(row).toLowerCase().includes(search.trim().toLowerCase()),
  );
  if (sort === "scenario")
    rows.sort((a, b) => scenarioLabel(a).localeCompare(scenarioLabel(b)));
  else
    rows.sort(
      (a, b) =>
        Number(b.status === "regressed") - Number(a.status === "regressed"),
    );

  return (
    <div className="p-5 space-y-4 wrap-anywhere" ref={results}>
      <p>
        Compare the original results of two launches. Rejudging and pinned
        grades do not change this report.
      </p>
      {!changed && !error && (
        <div>
          {report && (
            <p>
              Baseline {report.baseline.slice(0, 8)} → Current{" "}
              {report.current.slice(0, 8)}
            </p>
          )}
          <h3 ref={summary} tabIndex={-1}>
            <span className="sr-only">Launch comparison summary&nbsp;</span>
            {/* Orca can skip inline text when Firefox inserts the results table. */}
            <span className="block" aria-live={announce ? "polite" : undefined}>
              {counts}
            </span>
          </h3>
        </div>
      )}
      {report?.voice_timing && !changed && (
        <ComparedVoiceTiming cohorts={report.voice_timing} />
      )}
      <form
        className="flex flex-wrap items-end gap-2"
        onFocus={() => {
          // Do not move focus back to a row after the reviewer starts a new query.
          if (!report && !error) setAnnounce(true);
          pending.current = undefined;
        }}
        onSubmit={(e) => {
          e.preventDefault();
          pending.current = "summary";
          setAnnounce(false);
          setFiltering(false);
          show(undefined);
          fail("");
          setQuery({ baseline: baseline.trim() });
        }}
      >
        {choices?.length ? (
          <label className="field min-w-0 basis-full! grid-cols-1">
            Recent launches
            <select
              className="select w-full"
              value={choices.some((c) => c.id === baseline) ? baseline : ""}
              onChange={(e) => setBaseline(e.target.value)}
            >
              <option value="">Previous launch or paste an ID</option>
              {choices.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.id.slice(0, 8)} · {new Date(c.started).toLocaleString()} ·{" "}
                  {c.change || "Untagged"} · {c.target}
                </option>
              ))}
            </select>
          </label>
        ) : unavailable ? (
          <p className="muted">
            Couldn’t load recent launches. Paste a run ID below.
          </p>
        ) : null}
        <label className="field min-w-0 basis-60! grid-cols-1">
          Baseline run ID (optional)
          <input
            className="input w-full"
            name="baseline"
            value={baseline}
            onChange={(e) => setBaseline(e.target.value)}
            placeholder="Previous launch"
            pattern="[a-f0-9]{32}"
            title="Enter the 32-character ID after # and before any ? in a run URL"
          />
        </label>
        <button
          className="btn"
          aria-busy={!report && !error}
          disabled={!changed && !report && !error}
        >
          Compare
        </button>
      </form>
      {changed && (
        <p className="muted">Choose Compare to apply the new baseline.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {report && !changed && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Copy
              key={report.baseline}
              value={report.baseline}
              label="Copy baseline ID"
            />
            <Copy value={report.current} label="Copy current ID" />
            <button
              className="btn btn-sm"
              onClick={() => preview(report.baseline)}
            >
              Preview rejudging both launches
            </button>
            <button
              className="btn btn-sm"
              aria-describedby="export-details"
              onClick={() => download(report)}
            >
              Export JSON
            </button>
            <p className="muted basis-full" id="export-details">
              Downloads include IDs, target names, agent versions and project
              revisions in plain text.
            </p>
          </div>
          <div
            className="grid gap-2 sm:grid-cols-3"
            onFocus={() => setFiltering(true)}
          >
            <label className="field grid-cols-1 min-w-0">
              Find a scenario
              <input
                className="input w-full"
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            <label className="field grid-cols-1 min-w-0">
              Show results
              <select
                className="select w-full"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                {statuses.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field grid-cols-1 min-w-0">
              Sort results
              <select
                className="select w-full"
                value={sort}
                onChange={(e) => setSort(e.target.value)}
              >
                <option value="regressions">Regressions first</option>
                <option value="scenario">Scenario A–Z</option>
              </select>
            </label>
          </div>
          <p
            aria-live={filtering ? "polite" : "off"}
            aria-atomic="true"
            className="muted"
          >
            Showing {rows.length} of {total} scenarios
          </p>
          {rows.length === 0 && <p>No scenarios match these filters.</p>}
          {[false, true].map((unmatched) => {
            const group = rows.filter(
              (row) => (!row.before || !row.after) === unmatched,
            );
            return (
              group.length > 0 && (
                <section key={String(unmatched)} className="space-y-2">
                  <h3>
                    {unmatched
                      ? "Unmatched scenarios"
                      : "Scenarios in both launches"}
                  </h3>
                  <ol className="space-y-2">
                    {group.map((row) => (
                      <li
                        className="cardline p-3 grid gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]"
                        key={row.scenario}
                      >
                        <div className="flex flex-wrap justify-between items-baseline gap-1 sm:flex-col sm:justify-start">
                          <strong>{scenarioLabel(row)}</strong>
                          <strong
                            className={
                              "capitalize " +
                              (row.status === "regressed"
                                ? "fail"
                                : row.status === "recovered"
                                  ? "pass"
                                  : "muted")
                            }
                          >
                            {row.status.replace("_", " ")}
                          </strong>
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          {(
                            [
                              ["Baseline", row.before],
                              ["Current", row.after],
                            ] as const
                          ).map(([label, member]) => (
                            <div key={label} className="min-w-0">
                              <div className="muted">{label}</div>
                              {member ? (
                                <>
                                  {!member.attempts?.length && (
                                    <div>
                                      {member.target} · {member.outcome}
                                    </div>
                                  )}
                                  <button
                                    className="linkbtn text-left"
                                    aria-label={
                                      member.attempts?.length
                                        ? `${label} for ${scenarioLabel(row)}, ${member.target}, ${member.outcome}`
                                        : `Open latest run for ${label.toLowerCase()} ${scenarioLabel(row)}, ${member.target}`
                                    }
                                    data-result={member.id}
                                    onClick={(event) =>
                                      open(
                                        member.id,
                                        !!member.attempts?.length,
                                        {
                                          comparison: true,
                                          baseline: report.baseline,
                                          status,
                                          search,
                                          sort,
                                          row: member.id,
                                          scroll:
                                            event.currentTarget.closest(
                                              "dialog",
                                            )?.scrollTop ?? 0,
                                        },
                                      )
                                    }
                                  >
                                    {member.attempts?.length
                                      ? `${member.target} · ${member.outcome}`
                                      : "Open latest run"}
                                  </button>
                                  {attempts(member)}
                                  <AgentVersion
                                    value={member.provenance}
                                    short
                                  />
                                  {member.deployment_checks?.map((check, i) => (
                                    <ObservedDeployment
                                      key={i}
                                      check={check}
                                      attempt={i + 1}
                                    />
                                  ))}
                                  <div className="muted">
                                    Project{" "}
                                    {member.project_revision.slice(0, 8)}
                                  </div>
                                </>
                              ) : (
                                <span>Absent</span>
                              )}
                            </div>
                          ))}
                        </div>
                      </li>
                    ))}
                  </ol>
                </section>
              )
            );
          })}
          <p className="muted">
            Select a result to open its evidence. Changes to the scenario,
            speech, caller, tools or grading policy can prevent a direct
            comparison.
          </p>
        </>
      )}
    </div>
  );
}
