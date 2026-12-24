import { useEffect, useState } from "react";
import { Copy } from "./Evidence";
import { api, type Run, type Summary } from "./types";
import { AgentVersion } from "./Provenance";
import { ComparedVoiceTiming, type VoiceTimingCohort } from "./VoiceTiming";

type Choice = Pick<Summary, "id" | "started" | "target" | "change">;
type Member = {
  id: string;
  target: string;
  outcome: string;
  project_revision: string;
  provenance: Run["provenance"];
  planned: number;
  attempts: string[] | null;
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
  if (planned === 1 && attempts.length === 1) return null;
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
}: {
  id: string;
  open: (id: string, original: boolean) => void;
  preview: (baseline: string) => void;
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
  const [query, setQuery] = useState({ baseline: "" });
  const [baseline, setBaseline] = useState("");
  const changed = baseline.trim() !== query.baseline;
  const [report, show] = useState<Report>();
  const [error, fail] = useState("");
  useEffect(() => {
    let active = true;
    api<Report>("runs/" + id + "/regressions?" + new URLSearchParams(query))
      .then((data) => {
        if (active) show(data);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [id, query]);
  return (
    <div className="p-5 space-y-4 wrap-anywhere">
      <p>
        Compare the original results of two launches. Rejudging and pinned
        grades do not change this report.
      </p>
      {report?.voice_timing && !changed && (
        <ComparedVoiceTiming cohorts={report.voice_timing} />
      )}
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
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
        <button className="btn" disabled={!changed && !report && !error}>
          Compare
        </button>
      </form>
      {changed && (
        <p className="muted">Choose Compare to apply the new baseline.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {!report && !error && <p role="status">Loading results…</p>}
      {report && !changed && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p role="status">
              Baseline {report.baseline.slice(0, 8)} → Current{" "}
              {report.current.slice(0, 8)}
              <span className="block">
                {report.rows.filter((row) => row.status === "regressed").length}{" "}
                regressed ·{" "}
                {report.rows.filter((row) => row.status === "recovered").length}{" "}
                recovered · {report.coverage.comparable} of{" "}
                {report.coverage.total} comparable
              </span>
            </p>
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
          {[false, true].map((unmatched) => {
            const rows = report.rows.filter(
              (row) => (!row.before || !row.after) === unmatched,
            );
            return (
              rows.length > 0 && (
                <section key={String(unmatched)} className="space-y-2">
                  <h3>
                    {unmatched
                      ? "Unmatched scenarios"
                      : "Scenarios in both launches"}
                  </h3>
                  <ol className="space-y-2">
                    {rows.map((row) => (
                      <li className="cardline p-3" key={row.scenario}>
                        <div className="flex flex-wrap justify-between gap-1">
                          <strong>{row.scenario}</strong>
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
                        <div className="grid grid-cols-2 gap-2 mt-2">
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
                                  <button
                                    className="linkbtn text-left"
                                    aria-label={`${label} for ${row.scenario}, ${member.target}, ${member.outcome}`}
                                    onClick={() =>
                                      open(member.id, !!member.attempts?.length)
                                    }
                                  >
                                    {member.target} · {member.outcome}
                                  </button>
                                  {attempts(member)}
                                  <AgentVersion
                                    value={member.provenance}
                                    short
                                  />
                                  <div className="muted">
                                    Project{" "}
                                    {member.project_revision.slice(0, 8)}
                                  </div>
                                </>
                              ) : (
                                "Absent"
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
