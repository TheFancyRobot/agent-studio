import { useState } from "react";
import { api } from "./types";
import { Modal } from "./editor";

export type Gate = {
  decision: "block" | "warn" | "pending" | "pass";
  policy: "block" | "warn";
  passed: number;
  failed: number;
  incomplete: number;
  pending: number;
};

export function GateSummary({ gate }: { gate: Gate }) {
  return (
    <>
      <strong
        className={
          {
            block: "fail",
            warn: "inconclusive",
            pass: "pass",
            pending: "muted",
          }[gate.decision]
        }
      >
        {
          {
            block: "Blocked",
            warn: "Allowed with warning",
            pass: "Passed",
            pending: "Pending",
          }[gate.decision]
        }
      </strong>
      <p>
        {gate.passed} passed · {gate.failed} failed · {gate.incomplete}{" "}
        incomplete · {gate.pending} pending
      </p>
      <p className="muted mt-1">
        Original results only. Incomplete runs{" "}
        {gate.policy === "block" ? "block merging" : "trigger a warning"}.
      </p>
    </>
  );
}

type Plugin = { plugin: string; version: string };
type Preview = {
  gate: Gate;
  text: string;
  reporter: Plugin | null;
  integration: Plugin | null;
  destination?: string;
  token?: string;
  request_id?: string;
};

export function LaunchReport({
  id,
  selection,
}: {
  id: string;
  selection: string;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
  const [sent, delivered] = useState(false);
  const path = "runs/" + id + "/";
  async function render() {
    if (busy) return;
    lock(true);
    fail("");
    delivered(false);
    try {
      setPreview(await api<Preview>(path + "report-preview", {}));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  async function publish() {
    if (!preview?.token || busy || sent || error) return;
    lock(true);
    try {
      await api(path + "publish-report", { token: preview.token });
      delivered(true);
    } catch (e) {
      const message = (e as Error).message;
      fail(
        message.startsWith("Preview ") || message.startsWith("This report ")
          ? message
          : "Delivery unconfirmed. Check the destination before retrying.",
      );
    } finally {
      lock(false);
    }
  }
  return (
    <>
      <button
        className="linkbtn"
        aria-disabled={busy}
        aria-busy={busy}
        onClick={render}
      >
        {busy && !preview ? "Preparing preview…" : "Preview report"}
      </button>
      {!preview && error && (
        <p role="alert" className="text-error">
          {error}
        </p>
      )}
      {preview && (
        <Modal
          title={"Launch report · " + selection}
          busy={busy}
          close={() => {
            setPreview(undefined);
            fail("");
          }}
        >
          <div className="space-y-3 p-5 wrap-anywhere">
            <div aria-label="Studio merge gate" role="group">
              <h3>Official decision</h3>
              <GateSummary gate={preview.gate} />
            </div>
            {preview.integration && (
              <section className="cardline p-3">
                <h3>
                  {preview.destination
                    ? "Destination · " + preview.destination
                    : "Destination unknown"}
                </h3>
                <p>
                  Integration ·{" "}
                  <strong>
                    {preview.integration.plugin} {preview.integration.version}
                  </strong>
                </p>
                <p className="muted text-sm">
                  {preview.destination
                    ? "The server operator supplied this label. Confirm the recipient before sending."
                    : "Ask the server operator to confirm the recipient for this integration before publishing."}
                </p>
              </section>
            )}
            <div>
              <h3>
                {preview.integration ? "Exact outgoing text" : "Preview text"}
              </h3>
              {preview.reporter ? (
                <p>
                  Reporter text · {preview.reporter.plugin}{" "}
                  {preview.reporter.version}
                  <span className="block text-sm text-warning">
                    Reporter wording can differ from the official decision.
                    Check the counts above before sharing.
                  </span>
                </p>
              ) : (
                <p>Original gate counts · Built-in report</p>
              )}
            </div>
            <pre
              className="cardline p-3 text-sm"
              role="group"
              aria-label="Report text"
            >
              {preview.text}
            </pre>
            {preview.integration ? (
              <>
                <p className="muted text-sm">
                  Request ID · <code>{preview.request_id}</code>
                </p>
                {sent ? (
                  <p role="status">The integration accepted this report.</p>
                ) : error ? (
                  <p role="alert" className="text-error">
                    {error}
                  </p>
                ) : (
                  <>
                    <p>
                      Publishing sends the exact text above and its request ID.
                    </p>
                    <div className="flex flex-wrap justify-end gap-2">
                      <button
                        className="btn"
                        disabled={busy}
                        onClick={() => setPreview(undefined)}
                      >
                        Cancel
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={busy}
                        onClick={publish}
                      >
                        {busy ? "Publishing…" : "Publish report"}
                      </button>
                    </div>
                  </>
                )}
              </>
            ) : (
              <p className="muted">Preview only. No integration configured.</p>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
