import { useEffect, useState, type Ref } from "react";
import { FormResult, Modal, Seg } from "./editor";
import { api } from "./types";
import { useWorkspaceDraft, type WorkspaceDraft } from "./useWorkspaceDraft";

type Location = {
  directory: string;
  source: "yaml" | "web" | "default";
  yaml: string;
  revision: string;
};
type Mapping = { path: string; config: string; mapping_revision: string };
type Added = { id: string; name: string };
const directoryUrl = "workspaces/clone-directory";

export function AddWorkspace({
  draftRef,
  close,
  added,
}: {
  draftRef: Ref<WorkspaceDraft>;
  close: () => void;
  added: (result: Added) => void;
}) {
  const [source, choose] = useState("Local repository");
  const [path, setPath] = useState("");
  const [url, setUrl] = useState("");
  const [settings, load] = useState<Location>();
  const [attempt, retry] = useState(0);
  const [directory, edit] = useState("");
  const [mapping, review] = useState<Mapping>();
  const [busy, wait] = useState("");
  const [error, fail] = useState("");
  const [message, report] = useState("");
  const remote = source === "Remote repository";
  const changed = settings && settings.directory !== directory;
  const folder = url.match(/[:/]([\w-][\w.-]*)\/?$/)?.[1].replace(/\.git$/, "");

  function show(result: Location) {
    load(result);
    edit(result.directory);
  }
  useEffect(() => {
    if (!remote) return;
    const abort = new AbortController();
    api<Location>(directoryUrl, undefined, "GET", false, abort.signal)
      .then(show)
      .catch((e) => {
        if (!abort.signal.aborted) fail(e.message);
      });
    return () => abort.abort();
  }, [remote, attempt]);
  const canLeave = useWorkspaceDraft(
    draftRef,
    !!busy,
    !!changed,
    "Discard the unsaved clone directory?",
  );

  function cancel() {
    if (canLeave()) close();
  }

  async function saveDirectory() {
    if (!settings) return;
    wait("Saving directory…");
    fail("");
    report("");
    try {
      show(
        await api<Location>(
          directoryUrl,
          { directory, revision: settings.revision },
          "PUT",
        ),
      );
      report("Clone directory saved for this machine.");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait("");
    }
  }

  async function submit() {
    fail("");
    wait(remote ? "Cloning repository…" : "Checking repository…");
    try {
      let local = path;
      if (remote) {
        if (!settings || changed) return;
        const clone = await api<{ path: string }>("workspaces/clone", {
          url,
          revision: settings.revision,
        });
        local = clone.path;
        setPath(local);
        choose("Local repository");
        report(
          "Cloned to " + local + ". This copy stays on disk if you cancel.",
        );
        wait("Checking repository…");
      }
      const result = await api<Mapping | Added>("workspaces", {
        path: local,
        mapping_revision: mapping?.mapping_revision,
      });
      if ("id" in result) added(result);
      else review(result);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait("");
    }
  }

  return (
    <Modal title="Add workspace" busy={!!busy} close={cancel}>
      <form
        id="add-workspace"
        className="editor-body"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) void submit();
        }}
      >
        <fieldset
          className="min-w-0 p-4 space-y-4 wrap-anywhere"
          disabled={!!busy}
        >
          {mapping ? (
            <>
              <FormResult>Review the proposed studio.config.yml</FormResult>
              <p className="whitespace-pre-wrap">
                Studio found no project definition in {mapping.path}. Save this
                file to connect the repository.
              </p>
              <pre className="rounded-field bg-base-200 p-3 text-sm whitespace-pre-wrap">
                {mapping.config}
              </pre>
            </>
          ) : (
            <>
              <Seg
                values={["Local repository", "Remote repository"]}
                current={source}
                choose={(value) => {
                  if (source === value || !canLeave()) return;
                  choose(value);
                  load(undefined);
                  report("");
                  fail("");
                }}
              />
              <label className="block font-semibold">
                {remote ? "Repository URL" : "Repository path"}
                <input
                  required
                  autoComplete="off"
                  spellCheck={false}
                  className="input w-full mt-1 font-mono font-normal"
                  value={remote ? url : path}
                  onChange={(event) => {
                    (remote ? setUrl : setPath)(event.target.value);
                    if (!remote || settings) fail("");
                    report("");
                  }}
                  placeholder={
                    remote
                      ? "https://github.com/team/project.git"
                      : "~/dev/my-project"
                  }
                />
              </label>
              {remote ? (
                <>
                  <p className="muted">
                    Use a trusted HTTPS or SSH URL. Keep credentials out of the
                    URL.
                  </p>
                  {settings ? (
                    <>
                      <div className="flex flex-wrap gap-2 items-end">
                        <label className="min-w-0 flex-1 basis-64 font-semibold">
                          Clone directory
                          <input
                            className="input w-full mt-1 font-mono font-normal"
                            value={directory}
                            readOnly={settings.source === "yaml"}
                            onChange={(event) => {
                              edit(event.target.value);
                              report("");
                              fail("");
                            }}
                            autoComplete="off"
                            spellCheck={false}
                          />
                        </label>
                        {settings.source !== "yaml" && (
                          <button
                            type="button"
                            className="btn"
                            disabled={!changed || !directory.trim()}
                            onClick={saveDirectory}
                          >
                            Save directory
                          </button>
                        )}
                      </div>
                      <details className="muted">
                        <summary>
                          {settings.source === "yaml"
                            ? "Managed by YAML"
                            : "Configure in YAML"}
                        </summary>
                        Set <code>clone_directory</code> in{" "}
                        <code className="whitespace-pre-wrap">
                          {settings.yaml}
                        </code>
                        . YAML always takes precedence.
                      </details>
                      {changed ? (
                        <p>Save the new directory before cloning.</p>
                      ) : (
                        folder && (
                          <p>
                            Clone to{" "}
                            <code className="whitespace-pre-wrap">
                              {settings.directory.replace(/\/$/, "")}/{folder}
                            </code>
                          </p>
                        )
                      )}
                    </>
                  ) : error ? (
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        fail("");
                        retry(attempt + 1);
                      }}
                    >
                      Retry loading directory
                    </button>
                  ) : (
                    <p role="status">Loading clone directory…</p>
                  )}
                </>
              ) : (
                <p className="muted">
                  Enter the root of a trusted Git checkout on this machine.
                  Studio keeps the files in place.
                </p>
              )}
              <p>
                After adding, choose Open to set up encryption. Each workspace
                keeps its own history and accounts.
              </p>
            </>
          )}
          {message && (
            <p className="whitespace-pre-wrap" role="status">
              {message}
            </p>
          )}
        </fieldset>
      </form>
      <div className="p-4 space-y-3 border-t border-base-300">
        {busy && <p role="status">{busy}</p>}
        {error && <FormResult role="alert">{error}</FormResult>}
        <div className="flex flex-wrap justify-end gap-2">
          <button
            className="btn btn-ghost"
            type="button"
            disabled={!!busy}
            onClick={cancel}
          >
            Cancel
          </button>
          {mapping && (
            <button
              type="button"
              className="btn"
              disabled={!!busy}
              onClick={() => {
                review(undefined);
                fail("");
              }}
            >
              Back
            </button>
          )}
          <button
            form="add-workspace"
            className="btn btn-primary"
            disabled={
              !!busy ||
              (remote ? !settings || !!changed || !url.trim() : !path.trim())
            }
          >
            {mapping
              ? "Save mapping and add"
              : remote
                ? "Clone and add"
                : "Add workspace"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
