import { useState } from "react";
import { api } from "./types";
import { Modal } from "./editor";

type Plugin = { plugin: string; version: string };
type Preview = {
  text: string;
  reporter: Plugin | null;
  integration: Plugin | null;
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
      <button className="linkbtn" disabled={busy} onClick={render}>
        Preview report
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
            <p>
              Original gate counts ·{" "}
              {preview.reporter
                ? preview.reporter.plugin + " " + preview.reporter.version
                : "Built-in report"}
            </p>
            <pre className="cardline p-3 text-sm" aria-label="Report text">
              {preview.text}
            </pre>
            {preview.integration ? (
              <>
                <p>
                  Integration ·{" "}
                  <strong>
                    {preview.integration.plugin} {preview.integration.version}
                  </strong>
                </p>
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
                      Publishing sends the text above to the integration
                      configured on this server. Verify its destination before
                      sending.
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
