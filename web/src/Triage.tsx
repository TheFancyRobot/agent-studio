import { useLayoutEffect, useRef, useState } from "react";
import type { Run } from "./types";

export function Triage({
  run,
  version,
  loading,
  save,
  onEditing,
}: {
  run: Run;
  onEditing: (active: boolean) => void;
  version: number;
  loading: boolean;
  save: (entry: object, done: () => void) => void;
}) {
  const entries = run.triage ?? [];
  const latest = entries.at(-1);
  const current = {
    revision: entries.length,
    grade: run.grades.length,
    owner: latest?.owner ?? "",
    disposition: latest?.disposition ?? "investigating",
  };
  const [draft, edit] = useState<typeof current>();
  // Removing the focused trigger can leave Orca in browse mode on Owner.
  const toggle = useRef<HTMLButtonElement>(null);
  const owner = useRef<HTMLInputElement>(null);
  const wasEditing = useRef(false);
  const editing = !!draft;
  useLayoutEffect(() => {
    if (loading) return;
    if (
      wasEditing.current &&
      !editing &&
      document.activeElement === document.body
    )
      toggle.current?.focus();
    wasEditing.current = editing;
    if (editing) {
      // Expose the form before focusing its input. Respect any intervening Tab.
      let frame = requestAnimationFrame(() => {
        frame = requestAnimationFrame(() => {
          if (document.activeElement === toggle.current?.form)
            owner.current?.focus();
        });
      });
      return () => cancelAnimationFrame(frame);
    }
  }, [editing, loading]);
  useLayoutEffect(() => {
    onEditing(editing);
    return () => onEditing(false);
  }, [editing, onEditing]);
  const stale =
    draft &&
    (draft.revision !== current.revision || draft.grade !== current.grade);
  const historical = version !== current.grade;
  return (
    <section
      className="mt-5 pt-4 border-t border-base-300 space-y-3 text-sm wrap-anywhere"
      aria-label="Run triage"
    >
      <h3>Run triage</h3>
      {latest && (
        <p>
          <strong className="capitalize">{latest.disposition}</strong> ·{" "}
          {latest.owner || "Unassigned"}
        </p>
      )}
      {entries.length > 0 && (
        <details>
          <summary className="linkbtn cursor-pointer">
            Triage notes ({entries.length})
          </summary>
          <ol className="space-y-3 mt-2">
            {entries
              .slice()
              .reverse()
              .map((entry, i) => (
                <li key={entries.length - i}>
                  <p>
                    {entry.disposition} · {entry.owner || "Unassigned"}
                  </p>
                  <p className="muted">
                    {new Date(entry.at).toLocaleString()} · {entry.client} ·{" "}
                    {entry.grade ? "Grade " + entry.grade : "No grade"}
                  </p>
                  <p className="whitespace-pre-wrap">{entry.note}</p>
                </li>
              ))}
          </ol>
        </details>
      )}
      {historical && (
        <p className="muted">
          Select the latest grading version to add a note.
        </p>
      )}
      {(draft || (!run.busy && !historical)) && (
        <form
          tabIndex={-1}
          className="space-y-2"
          onKeyDown={(event) => {
            // Early typing should land in Owner even before the next paint.
            if (event.target === event.currentTarget && event.key.length === 1)
              owner.current?.focus();
          }}
          onSubmit={(e) => {
            e.preventDefault();
            if (!draft || stale || historical || run.busy || loading) return;
            save(
              { ...draft, note: new FormData(e.currentTarget).get("note") },
              () => edit(undefined),
            );
          }}
        >
          {draft && (
            <>
              <label className="field">
                Owner (optional)
                <input
                  ref={owner}
                  disabled={loading}
                  className="input input-sm"
                  value={draft.owner}
                  onChange={(e) => edit({ ...draft, owner: e.target.value })}
                  maxLength={80}
                  placeholder="Unassigned"
                />
              </label>
              <label className="field">
                Disposition
                <select
                  disabled={loading}
                  className="select select-sm"
                  value={draft.disposition}
                  onChange={(e) =>
                    edit({ ...draft, disposition: e.target.value })
                  }
                >
                  <option value="investigating">Investigating</option>
                  <option value="confirmed">Confirmed</option>
                  <option value="expected">Expected</option>
                  <option value="resolved">Resolved</option>
                </select>
              </label>
              <label className="field">
                Triage note
                <textarea
                  disabled={loading}
                  name="note"
                  className="textarea"
                  required
                  maxLength={8000}
                  rows={3}
                />
              </label>
              <p className="muted">
                Saved in run history. Grades and gates stay unchanged.
              </p>
              {stale && (
                <div role="alert">
                  <p>
                    Review the latest grade and notes. Keep your draft note and
                    reload the current owner and disposition.
                  </p>
                  <button
                    type="button"
                    disabled={loading}
                    className="linkbtn"
                    onClick={() => {
                      edit(current);
                      owner.current?.focus();
                    }}
                  >
                    Use latest values
                  </button>
                </div>
              )}
            </>
          )}
          <div className="flex flex-wrap gap-2">
            {draft && (
              <button
                type="submit"
                className="btn btn-sm"
                disabled={stale || historical || run.busy || loading}
              >
                Save note
              </button>
            )}
            <button
              ref={toggle}
              type="button"
              className={draft ? "btn btn-sm btn-ghost" : "btn btn-sm"}
              disabled={loading}
              onClick={(event) => {
                // Avoid announcing Cancel as the user enters the form.
                if (!draft)
                  event.currentTarget.form?.focus({ preventScroll: true });
                edit(draft ? undefined : current);
              }}
            >
              {draft ? "Cancel" : "Add triage note"}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
