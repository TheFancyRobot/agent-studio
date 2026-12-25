import { useState, type Dispatch, type SetStateAction } from "react";
import { api } from "./types";
import { FormResult } from "./editor";
import { TraceCitation, type TraceSource } from "./TraceFiles";
import type { Case, Dataset, DatasetSummary } from "./CasePlans";

export type FailureSource = {
  run: string;
  grade: number;
  attempt: number;
  checks: string[];
};

export type StagedFailure = {
  source: FailureSource | TraceSource;
  selected: string[];
  id: string;
  inputKey: string;
  input: string;
  expectedKey: string;
  expected: string;
};

export function caseCount(count: number) {
  return count + (count === 1 ? " case" : " cases");
}

export function failureKey(source: StagedFailure["source"]) {
  if ("trace" in source) return source.trace + "-" + source.event.id;
  return source.run + "-" + source.grade + "-" + source.attempt;
}

export function FailureCases({
  datasets,
  staged,
  change,
  saved,
  open,
}: {
  datasets: DatasetSummary[];
  staged: StagedFailure[];
  change: Dispatch<SetStateAction<StagedFailure[]>>;
  saved: (dataset: Dataset) => Promise<void> | void;
  open: (source: FailureSource) => void;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, fail] = useState("");
  const [previous, setPrevious] = useState("");
  const [preview, setPreview] = useState<{
    added: string[];
    cases: Case[];
    errors: { line: number; message: string }[];
    preview: string | null;
  }>();
  function edit(rows: StagedFailure[]) {
    setPreview(undefined);
    fail("");
    change(rows);
  }
  async function submit(commit: boolean) {
    setBusy(true);
    fail("");
    const path = "datasets/" + encodeURIComponent(name) + "/curation";
    const rows = staged.map((row) => ({
      case: {
        id: row.id,
        inputs: { [row.inputKey]: row.input },
        expected: { [row.expectedKey]: row.expected },
        tags: "run" in row.source ? ["failure"] : [],
      },
      source:
        "run" in row.source
          ? { ...row.source, checks: row.selected }
          : row.source,
    }));
    try {
      if (commit && preview?.preview) {
        const result = await api<Dataset>(path, {
          rows,
          previous,
          preview: preview.preview,
        });
        await saved(result);
        change((current) => current.filter((row) => !staged.includes(row)));
        setPreview(undefined);
        fail(`Saved ${caseCount(rows.length)} to ${result.name}.`);
      } else {
        setPreview(undefined);
        // Read the current destination even if another client edited it.
        const revision =
          (await api<DatasetSummary[]>("datasets")).find(
            (item) => item.name === name,
          )?.revision ?? "";
        setPrevious(revision);
        setPreview(
          await api<typeof preview>(path + "/preview", {
            rows,
            previous: revision,
          }),
        );
      }
    } catch (err) {
      fail((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        void submit(false);
      }}
    >
      <p>
        Open a failed attempt and choose{" "}
        <strong>Create test from failure</strong>, then{" "}
        <strong>Stage dataset case</strong>. You can also stage an event after
        importing a redacted trace. Staged cases stay in this browser tab until
        you save them.
      </p>
      {staged.length > 0 && (
        <>
          <fieldset disabled={busy} className="space-y-2">
            <legend className="mb-2">Cases to review</legend>
            {staged.map((row, index) => {
              const { source } = row;
              const key = failureKey(source);
              const fields = [
                ["id", "Case ID"],
                ["inputKey", "Input field"],
                ["input", "Fictional caller input"],
                ["expectedKey", "Expected field"],
                ["expected", "Fictional expected value"],
              ] as const;
              function update(patch: Partial<StagedFailure>) {
                edit(
                  staged.map((item, i) =>
                    i === index ? { ...item, ...patch } : item,
                  ),
                );
              }
              return (
                <fieldset key={key} className="cardline p-3 space-y-3">
                  <legend>
                    Case {index + 1} ·{" "}
                    {"run" in source
                      ? source.run.slice(0, 8)
                      : "Trace event #" + source.event.id}
                  </legend>
                  <div className="flex gap-2 flex-wrap">
                    {"run" in source ? (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => open(source)}
                      >
                        Open grade v{source.grade}, attempt {source.attempt}
                      </button>
                    ) : (
                      <TraceCitation source={source} />
                    )}
                    <button
                      type="button"
                      className="btn btn-sm btn-ghost"
                      onClick={() =>
                        edit(staged.filter((item) => item !== row))
                      }
                    >
                      Remove case {index + 1}
                    </button>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {fields.map(([field, label]) => (
                      <label key={field} className="field min-w-0 grid-cols-1">
                        {label}
                        <input
                          className="input w-full"
                          value={row[field]}
                          required
                          maxLength={
                            field === "input" || field === "expected"
                              ? 8000
                              : 80
                          }
                          onChange={(event) =>
                            update({ [field]: event.target.value })
                          }
                        />
                      </label>
                    ))}
                  </div>
                  {"run" in source && (
                    <fieldset className="space-y-1">
                      <legend>Failed checks to cite privately</legend>
                      {source.checks.map((check) => (
                        <label key={check} className="flex gap-2 items-start">
                          <input
                            type="checkbox"
                            className="checkbox checkbox-sm"
                            checked={row.selected.includes(check)}
                            onChange={(e) =>
                              update({
                                selected: e.target.checked
                                  ? [...row.selected, check]
                                  : row.selected.filter(
                                      (item) => item !== check,
                                    ),
                              })
                            }
                          />
                          {check}
                        </label>
                      ))}
                    </fieldset>
                  )}
                </fieldset>
              );
            })}
          </fieldset>
          <label className="field grid-cols-1">
            Destination dataset
            <input
              className="input"
              list="curation-datasets"
              required
              value={name}
              maxLength={80}
              pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,79}"
              onChange={(event) => {
                setName(event.target.value);
                setPreview(undefined);
                fail("");
              }}
              disabled={busy}
            />
            <datalist id="curation-datasets">
              {datasets.map((item) => (
                <option key={item.name} value={item.name} />
              ))}
            </datalist>
          </label>
          <p className="muted">
            Write fictional values for your template fields. Studio saves those
            values to the dataset and keeps the evidence links separately in
            local history.
          </p>
          <button
            className="btn btn-sm"
            disabled={
              busy ||
              staged.some((row) => "run" in row.source && !row.selected.length)
            }
          >
            Preview curated cases
          </button>
        </>
      )}
      {message && (
        <FormResult>
          <p>{message}</p>
        </FormResult>
      )}
      {preview && (
        <section
          aria-label="Curation preview"
          className="cardline p-3 space-y-2"
        >
          {preview.errors.length > 0 ? (
            <FormResult role="alert">
              <ul>
                {preview.errors.map(({ line, message }) => (
                  <li key={line}>
                    {line > 0 && "Case " + line + " · "}
                    {message}
                  </li>
                ))}
              </ul>
            </FormResult>
          ) : (
            <>
              <FormResult>
                <p>
                  {preview.added.length} added ·{" "}
                  {preview.cases.length - preview.added.length} unchanged
                </p>
              </FormResult>
              <ul>
                {preview.cases
                  .filter((item) => preview.added.includes(item.id))
                  .map((item) => (
                    <li key={item.id}>
                      <strong>{item.id}</strong>
                      {" · "}
                      {Object.entries(item.inputs)
                        .map(([key, value]) => key + "=" + value)
                        .join(", ")}
                      {" → "}
                      {Object.entries(item.expected)
                        .map(([key, value]) => key + "=" + value)
                        .join(", ")}
                    </li>
                  ))}
              </ul>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={busy}
                onClick={() => void submit(true)}
              >
                Save curated revision
              </button>
            </>
          )}
        </section>
      )}
    </form>
  );
}
