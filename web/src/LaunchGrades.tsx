import { useEffect, useState } from "react";
import { Modal } from "./editor";
import { api, type Summary } from "./types";

type Preview = {
  revision: string;
  judge: { model: string; host?: string; plugin?: string } | null;
  evaluator_checks: number;
  evaluator: { model: string; version: string } | null;
  judge_checks: number;
  rows: (Pick<
    Summary,
    "id" | "scenario" | "busy" | "verdict" | "grading_error"
  > & {
    grade: number;
    launch: string;
    missing: boolean;
  })[];
};

export function LaunchGrades({
  id,
  baseline,
  selection,
  open,
  close,
}: {
  id: string;
  baseline: string;
  selection: string;
  open: (id: string) => void;
  close: () => void;
}) {
  const [report, show] = useState<Preview>();
  const [error, fail] = useState("");
  const [phase, setPhase] = useState<"preview" | "sending" | "accepted">(
    "preview",
  );
  const path = "runs/" + id;
  useEffect(() => {
    if (phase === "sending") return;
    let active = true;
    let timer: number;
    async function refresh() {
      try {
        const data = await api<Preview>(
          path +
            "/launch-grades" +
            (baseline ? "?baseline=" + encodeURIComponent(baseline) : ""),
        );
        if (!active) return;
        show(data);
        if (data.rows.some((row) => row.busy))
          timer = window.setTimeout(refresh, 1200);
      } catch (e) {
        if (active) fail((e as Error).message);
      }
    }
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [path, phase, baseline]);

  async function submit(revision: string) {
    setPhase("sending");
    try {
      await api(path + "/rejudge-launch", { revision, baseline });
      show(undefined);
      setPhase("accepted");
    } catch (e) {
      fail((e as Error).message);
    }
  }
  const busy = report?.rows.filter((r) => r.busy).length;
  const provider = report?.judge?.plugin ?? report?.judge?.host;
  const missing = report?.rows.some((r) => r.missing);
  return (
    <Modal
      title={
        (baseline ? "Rejudge both launches · " : "Rejudge launch · ") +
        selection
      }
      close={close}
    >
      <div className="p-5 space-y-4 wrap-anywhere">
        {error ? (
          <p role="alert">
            {error} Close and reopen to check the latest grades.
          </p>
        ) : !report ? (
          <p role="status">Loading grades…</p>
        ) : (
          <>
            {phase !== "accepted" && (
              <>
                <p>
                  Apply current checks to the saved attempts below. Targets stay
                  idle. Earlier grades and the original merge gate stay
                  unchanged.
                </p>
                {report.evaluator_checks > 0 && (
                  <p className="font-medium wrap-anywhere">
                    {report.evaluator ? (
                      <>
                        Evaluator · {report.evaluator.model} ·{" "}
                        {report.evaluator.version}. Up to{" "}
                        {report.evaluator_checks} checks may share saved events
                        and tool data with this plugin.
                      </>
                    ) : (
                      "No evaluator configured. Plugin checks will be inconclusive."
                    )}
                  </p>
                )}
                {report.judge_checks > 0 && (
                  <p className="font-medium">
                    {report.judge ? (
                      <>
                        Judge · {report.judge.model}
                        {provider && " · " + provider}
                        <span className="block">
                          Up to {report.judge_checks}{" "}
                          {report.judge_checks === 1 ? "request" : "requests"}{" "}
                          may send saved messages and tool data and incur
                          charges.
                        </span>
                      </>
                    ) : (
                      "No judge configured. LLM judge checks will be inconclusive."
                    )}
                  </p>
                )}
                {missing && (
                  <p role="alert">
                    Restore the missing scenario IDs before rejudging this
                    launch.
                  </p>
                )}
              </>
            )}
            <p role="status">
              {busy
                ? `${busy} of ${report.rows.length} runs busy`
                : phase === "accepted"
                  ? "Rejudging finished"
                  : "Latest grades"}
            </p>
            <ul className="space-y-2">
              {report.rows.map((row) => (
                <li
                  className="cardline p-3 flex flex-wrap items-center justify-between gap-2"
                  key={row.id}
                >
                  <button
                    className="linkbtn text-left min-w-0"
                    onClick={() => {
                      close();
                      open(row.id);
                    }}
                  >
                    {baseline &&
                      `${row.launch === baseline ? "Baseline" : "Current"} ${row.launch.slice(0, 8)} · `}
                    {row.scenario}
                  </button>
                  <span
                    className={
                      row.busy || row.grading_error ? "muted" : row.verdict
                    }
                  >
                    {row.busy
                      ? "Busy"
                      : row.grading_error
                        ? "Grading interrupted"
                        : row.grade
                          ? `v${row.grade} · ${row.verdict}`
                          : "No grade"}
                  </span>
                  {row.missing && phase !== "accepted" && (
                    <span>Missing scenario</span>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div className="sticky bottom-0 p-4 bg-base-100 border-t border-base-300 flex flex-wrap justify-end gap-2">
        <button className="btn" onClick={close}>
          {phase === "preview" && !error ? "Cancel" : "Close"}
        </button>
        {report && !error && phase !== "accepted" && (
          <button
            className="btn btn-primary"
            disabled={!!busy || missing || phase === "sending"}
            onClick={() => submit(report.revision)}
          >
            Rejudge {report.rows.length} runs
          </button>
        )}
      </div>
    </Modal>
  );
}
