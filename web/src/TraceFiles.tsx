import { useState } from "react";
import { FormResult, Modal } from "./editor";
import { api } from "./types";

export type Trace = {
  version: number;
  scope: "workspace";
  trace: string;
  events: { id: number; parent: number | null; turn: number; kind: string }[];
};

type Preview = { file: Trace; revision: string; duplicate: boolean };

export type TraceSource = {
  trace: string;
  revision: string;
  event: Trace["events"][number];
};

function eventLabel(event: TraceSource["event"], withParent = true) {
  const parent =
    withParent && event.parent !== null ? " · parent #" + event.parent : "";
  return `#${event.id} · turn ${event.turn} · ${event.kind}${parent}`;
}

export function TraceCitation({ source }: { source: TraceSource }) {
  return (
    <p className="muted wrap-anywhere">
      Imported trace <code>{source.trace}</code> · {eventLabel(source.event)}
    </p>
  );
}

export function TraceFields({ trace }: { trace: Trace }) {
  return (
    <>
      <p className="muted">
        Workspace trace · version {trace.version} · {trace.events.length} events
      </p>
      <p className="muted">
        The file contains event types, turn numbers and links between events.
      </p>
      <details>
        <summary>Inspect events</summary>
        <ul className="space-y-1 mt-2">
          {trace.events.map((event) => (
            <li key={event.id}>{eventLabel(event)}</li>
          ))}
        </ul>
      </details>
    </>
  );
}

export function downloadTrace(trace: Trace) {
  const link = document.createElement("a");
  link.download = "redacted-trace-" + trace.trace.slice(0, 8) + ".json";
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(trace, null, 2)], { type: "application/json" }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

export function TraceFiles({
  close,
  stage,
}: {
  close: () => void;
  stage?: (source: TraceSource) => void;
}) {
  const [file, select] = useState<File>();
  const [preview, show] = useState<Preview>();
  const [status, setStatus] = useState("");
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(commit: boolean) {
    if (!file || busy || (commit && !preview)) return;
    if (file.size > 65536) {
      fail("Trace files must be 64 KiB or smaller.");
      return;
    }
    setBusy(true);
    fail("");
    setStatus("");
    if (!commit) show(undefined);
    try {
      const result = await api<Preview>(
        commit
          ? "trace-files?revision=" + preview!.revision
          : "trace-files/preview",
        file,
        commit ? "PUT" : "POST",
      );
      show(result);
      if (commit || result.duplicate) {
        setStatus(
          result.duplicate
            ? "Trace already in this workspace."
            : "Trace saved.",
        );
      }
    } catch (error) {
      fail((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title="Import trace file" close={close}>
      <div className="p-4 space-y-3">
        <label className="field">
          Redacted JSON file
          <input
            className="file-input w-full"
            type="file"
            accept=".json,application/json"
            disabled={busy}
            onChange={(event) => {
              select(event.currentTarget.files?.[0]);
              show(undefined);
              setStatus("");
              fail("");
            }}
          />
        </label>
        {!busy && (error || status || preview) && (
          <FormResult role={error ? "alert" : "status"}>
            <p>{error || status || "Trace preview ready."}</p>
          </FormResult>
        )}
        {preview && <TraceFields trace={preview.file} />}
        <div className="flex flex-wrap gap-2">
          <button
            className="btn"
            disabled={!file || busy}
            onClick={() => submit(false)}
          >
            Preview trace
          </button>
          {preview && !status && (
            <button
              className="btn btn-primary"
              disabled={busy}
              onClick={() => submit(true)}
            >
              Import trace
            </button>
          )}
          {preview && status && (
            <button className="btn" onClick={() => downloadTrace(preview.file)}>
              Download redacted trace
            </button>
          )}
        </div>
        {preview &&
          status &&
          (stage ? (
            <form
              className="space-y-2 border-t border-base-300 pt-3"
              onSubmit={(e) => {
                e.preventDefault();
                const id = Number(new FormData(e.currentTarget).get("event"));
                const event = preview.file.events.find(
                  (item) => item.id === id,
                );
                if (event)
                  stage({
                    trace: preview.file.trace,
                    revision: preview.revision,
                    event,
                  });
              }}
            >
              <label className="field">
                Event to cite privately
                <select
                  className="select w-full"
                  name="event"
                  required
                  defaultValue=""
                >
                  <option value="" disabled>
                    Choose an event
                  </option>
                  {preview.file.events.map((event) => (
                    <option key={event.id} value={event.id}>
                      {eventLabel(event, false)}
                    </option>
                  ))}
                </select>
              </label>
              <p className="muted">
                This trace has no grade. Choose an event for reference, then
                write fictional inputs and expectations before saving.
              </p>
              <button className="btn btn-sm">Stage dataset case</button>
            </form>
          ) : (
            <p>
              20 cases staged. Save or remove a case in Curate failures first.
            </p>
          ))}
      </div>
    </Modal>
  );
}

export function TraceExport({ id, attempt }: { id: string; attempt: number }) {
  const [trace, show] = useState<Trace>();
  const [error, fail] = useState("");
  const [busy, setBusy] = useState(false);
  async function preview() {
    fail("");
    setBusy(true);
    try {
      show(await api<Trace>("runs/" + id + "/trace-files/" + attempt));
    } catch (error) {
      fail((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button className="linkbtn" disabled={busy} onClick={preview}>
        Preview trace export
      </button>
      {error && <p role="alert">{error}</p>}
      {trace && (
        <Modal title="Trace export" close={() => show(undefined)}>
          <div className="p-4 space-y-3">
            <TraceFields trace={trace} />
            <button
              className="btn btn-primary"
              onClick={() => downloadTrace(trace)}
            >
              Download redacted trace
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
