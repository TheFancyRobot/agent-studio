import { useEffect, useRef, useState, type ReactNode } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { api, type Scenario, type Project, type Check } from "./types";

export function Seg({
  values,
  current,
  choose,
}: {
  values: string[];
  current: string;
  choose: (v: string) => void;
}) {
  return (
    <div className="seg">
      {values.map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={current === v}
          onClick={() => choose(v)}
        >
          {v}
        </button>
      ))}
    </div>
  );
}
export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={close}>
      <div className="sticky top-0 z-10 bg-base-100 flex justify-between items-center px-5 py-3 border-b border-base-300">
        <h2>{title}</h2>
        <button
          className="btn btn-sm btn-ghost"
          aria-label="Close"
          onClick={close}
        >
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function Editor({
  project: initialProject,
  scenario,
  close,
  saved,
}: {
  project: Project;
  scenario?: Scenario;
  close: () => void;
  saved: (p: Project, id: string) => void;
}) {
  const [project] = useState(initialProject);
  const [s, set] = useState<Scenario>(
    scenario ?? { id: "", name: "", target: "demo", turns: [""], checks: [] },
  );
  const [source, write] = useState(project.source);
  const [mode, modeSet] = useState("Form");
  const [error, fail] = useState("");
  const [busy, lock] = useState(false);
  function update(i: number, changes: Partial<Check>) {
    set({
      ...s,
      checks: s.checks.map((c, j) => (j === i ? { ...c, ...changes } : c)),
    });
  }
  async function save() {
    lock(true);
    const d = project.definition;
    const scenarios = scenario
      ? d.scenarios.map((v) => (v.id === scenario.id ? s : v))
      : [...d.scenarios, s];
    try {
      const p = await api<Project>(
        "project",
        {
          revision: project.revision,
          ...(mode === "Form"
            ? { definition: { ...d, scenarios } }
            : { source }),
        },
        "PUT",
      );
      saved(p, s.id);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <Modal title={scenario ? "Edit scenario" : "New scenario"} close={close}>
      <div className="p-5 space-y-4">
        <Seg
          values={["Form", "Project YAML"]}
          current={mode}
          choose={modeSet}
        />
        {mode === "Form" ? (
          <>
            <div className="flex flex-wrap gap-3">
              <label className="field">
                Name
                <input
                  className="input"
                  value={s.name}
                  onChange={(e) => set({ ...s, name: e.target.value })}
                />
              </label>
              <label className="field">
                Scenario ID
                <input
                  className="input"
                  disabled={!!scenario}
                  placeholder="move-booking"
                  value={s.id}
                  onChange={(e) => set({ ...s, id: e.target.value })}
                />
              </label>
            </div>
            <label className="field">
              Default target
              <select
                className="select"
                value={s.target}
                onChange={(e) => set({ ...s, target: e.target.value })}
              >
                {Object.keys(project.targets).map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <h3>Caller turns</h3>
            {s.turns.map((line, i) => (
              <div className="flex gap-2 items-center" key={i}>
                <span className="muted">{i + 1}</span>
                <input
                  aria-label={"Turn " + (i + 1)}
                  className="input w-full"
                  value={line}
                  onChange={(e) =>
                    set({
                      ...s,
                      turns: s.turns.map((v, j) =>
                        i === j ? e.target.value : v,
                      ),
                    })
                  }
                />
                <button
                  className="btn btn-ghost btn-sm"
                  disabled={s.turns.length === 1}
                  aria-label={"Remove turn " + (i + 1)}
                  onClick={() =>
                    set({ ...s, turns: s.turns.filter((_, j) => i !== j) })
                  }
                >
                  <Trash2 />
                </button>
              </div>
            ))}
            <button
              className="linkbtn"
              onClick={() => set({ ...s, turns: [...s.turns, ""] })}
            >
              <Plus />
              Add turn
            </button>
            <label className="field">
              Simulated caller instructions (optional)
              <textarea
                className="textarea"
                placeholder="Continue after scripted turns using the caller model"
                value={s.persona ?? ""}
                onChange={(e) =>
                  set({ ...s, persona: e.target.value || undefined })
                }
              />
            </label>
            <h3>Evaluation criteria</h3>
            {s.checks.map((c, i) => (
              <section key={i} className="cardline p-3 space-y-3">
                <div className="flex items-end gap-2">
                  <label className="field">
                    Check name
                    <input
                      className="input"
                      value={c.name}
                      onChange={(e) => update(i, { name: e.target.value })}
                    />
                  </label>
                  <button
                    aria-label={"Delete check " + (i + 1)}
                    className="btn btn-ghost"
                    onClick={() =>
                      set({ ...s, checks: s.checks.filter((_, j) => i !== j) })
                    }
                  >
                    <Trash2 />
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  <label className="field">
                    Rule
                    <select
                      className="select"
                      value={c.kind}
                      onChange={(e) =>
                        update(i, {
                          kind: e.target.value,
                          tool: undefined,
                          field: undefined,
                        })
                      }
                    >
                      {Object.entries({
                        contains: "Agent says",
                        tool: "Tool called",
                        argument: "Tool argument",
                        result: "Tool result",
                        latency: "Reply within (ms)",
                        judge: "LLM judge",
                      }).map(([v, t]) => (
                        <option key={v} value={v}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    Turn
                    <input
                      type="number"
                      min={1}
                      className="input"
                      placeholder="Any"
                      value={c.turn ?? ""}
                      onChange={(e) =>
                        update(i, { turn: Number(e.target.value) || undefined })
                      }
                    />
                  </label>
                </div>
                {["tool", "argument", "result"].includes(c.kind) && (
                  <div className="flex gap-2">
                    <label className="field">
                      Tool name
                      <input
                        className="input"
                        value={c.tool ?? ""}
                        onChange={(e) =>
                          update(i, {
                            tool: e.target.value,
                            ...(c.kind === "tool"
                              ? { expect: e.target.value }
                              : {}),
                          })
                        }
                      />
                    </label>
                    {c.kind !== "tool" && (
                      <label className="field">
                        Field
                        <input
                          className="input"
                          value={c.field ?? ""}
                          onChange={(e) => update(i, { field: e.target.value })}
                        />
                      </label>
                    )}
                  </div>
                )}
                {c.kind !== "tool" && (
                  <label className="field">
                    {c.kind === "judge"
                      ? "Grading instructions"
                      : "Expected value"}
                    <input
                      className="input"
                      value={c.expect}
                      onChange={(e) => update(i, { expect: e.target.value })}
                    />
                  </label>
                )}
                <label className="mr-4">
                  <input
                    type="checkbox"
                    className="checkbox checkbox-xs"
                    checked={c.required !== false}
                    onChange={(e) =>
                      update(i, { required: e.target.checked, critical: false })
                    }
                  />{" "}
                  Required
                </label>
                <label>
                  <input
                    className="checkbox checkbox-xs"
                    type="checkbox"
                    checked={!!c.critical}
                    onChange={(e) =>
                      update(i, { critical: e.target.checked, required: true })
                    }
                  />{" "}
                  Critical
                </label>
              </section>
            ))}
            <button
              className="linkbtn"
              onClick={() =>
                set({
                  ...s,
                  checks: [
                    ...s.checks,
                    { name: "", kind: "contains", expect: "" },
                  ],
                })
              }
            >
              <Plus />
              Add check
            </button>
            <div className="flex gap-3">
              <label className="field">
                Attempts
                <input
                  className="input"
                  type="number"
                  min="1"
                  max="20"
                  value={s.repeats ?? 1}
                  onChange={(e) => set({ ...s, repeats: +e.target.value })}
                />
              </label>
              <label className="field">
                Required pass rate (%)
                <input
                  className="input"
                  type="number"
                  min="1"
                  max="100"
                  value={Math.round((s.threshold ?? 1) * 100)}
                  onChange={(e) =>
                    set({ ...s, threshold: Number(e.target.value) / 100 })
                  }
                />
              </label>
            </div>
            <small>
              Saving the form rewrites studio.yaml and removes comments. Only
              the active editor is saved.
            </small>
          </>
        ) : (
          <>
            <p>Editing the entire project. Only the active editor is saved.</p>
            <textarea
              className="textarea font-mono w-full h-[55vh]"
              aria-label="Project source"
              spellCheck={false}
              value={source}
              onChange={(e) => write(e.target.value)}
            />
          </>
        )}
      </div>
      <div className="sticky bottom-0 p-4 bg-base-100 border-t border-base-300 flex items-center gap-2">
        {error && (
          <span className="text-error" role="alert">
            {error}
          </span>
        )}
        <button className="btn ml-auto" onClick={close}>
          Cancel
        </button>
        <button disabled={busy} className="btn btn-primary" onClick={save}>
          Save changes
        </button>
      </div>
    </Modal>
  );
}
