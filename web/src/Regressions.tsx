import { useEffect, useState } from "react";
import { api } from "./types";

type Member = { id: string; target: string; outcome: string };
type Report = {
  baseline: string;
  current: string;
  rows: {
    scenario: string;
    status: string;
    before: Member | null;
    after: Member | null;
  }[];
};

export function Regressions({
  id,
  open,
}: {
  id: string;
  open: (id: string) => void;
}) {
  const [query, setQuery] = useState({ baseline: "" });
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
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          show(undefined);
          fail("");
          setQuery({
            baseline: String(
              new FormData(e.currentTarget).get("baseline"),
            ).trim(),
          });
        }}
      >
        <label className="field min-w-0 flex-1 basis-60">
          Baseline run ID (optional)
          <input
            className="input w-full"
            name="baseline"
            placeholder="Previous launch"
            pattern="[a-f0-9]{32}"
            title="Enter the 32-character ID after # in a run URL"
          />
        </label>
        <button className="btn" disabled={!report && !error}>
          Compare
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {!report && !error && <p role="status">Loading results…</p>}
      {report && (
        <>
          <p role="status" className="muted">
            Baseline {report.baseline.slice(0, 8)} → Current{" "}
            {report.current.slice(0, 8)}
            <span className="block">
              {report.rows.filter((row) => row.status === "regressed").length}{" "}
              regressed ·{" "}
              {report.rows.filter((row) => row.status === "recovered").length}{" "}
              recovered · {report.rows.length} total
            </span>
          </p>
          <ol className="space-y-2">
            {report.rows.map((row) => (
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
                        <button
                          className="linkbtn text-left"
                          aria-label={`${label} for ${row.scenario}, ${member.target}, ${member.outcome}`}
                          onClick={() => open(member.id)}
                        >
                          {member.target} · {member.outcome}
                        </button>
                      ) : (
                        "Absent"
                      )}
                    </div>
                  ))}
                </div>
              </li>
            ))}
          </ol>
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
