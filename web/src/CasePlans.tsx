import {
  useEffect,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from "react";
import { api, ApiError, type Project, type Run } from "./types";
import { describeProfile, recordedTarget, targetLabel } from "./Targets";
import { Modal, Seg } from "./editor";
import { TraceCitation } from "./TraceFiles";
import {
  FailureCases,
  caseCount,
  type FailureSource,
  type StagedFailure,
} from "./FailureCases";

export type Case = {
  id: string;
  inputs: Record<string, string>;
  expected: Record<string, string>;
  tags: string[];
};
export type DatasetSummary = { name: string; revision: string; count: number };
export type Dataset = {
  name: string;
  revision: string;
  revisions: string[];
  cases: Case[];
};
type ImportPreview = {
  cases: Case[];
  errors: { line: number; message: string }[];
  added: string[];
  changed: string[];
  removed: string[];
  revision: string | null;
};
type Plan = {
  selection: string;
  dataset: string | null;
  dataset_revision: string | null;
  targets: string[];
  attempts: number;
  change: string;
};
type Preview = {
  selection: string;
  project_revision: string;
  planned: number;
  mode: string;
  external_attempts: number;
  targets: {
    name: string;
    version: string;
    mode: string;
    tools: string;
    label?: string;
    account?: string;
    speech: NonNullable<Run["speech"]>;
  }[];
  attempts: number;
  preview: string;
  cases: {
    id: string;
    turns?: string[];
    checks?: { name: string; expect: string }[];
  }[];
};
type Receipt = {
  key: string;
  planned: number;
  launches: (Pick<
    Run,
    "target" | "target_label" | "target_account" | "mode"
  > & { ids: string[] })[];
  runs: {
    id: string;
    execution: string;
    busy: boolean;
    outcome: string | null;
  }[];
};
const maxSource = 500_000;
type Replay = NonNullable<Run["case"]>;

export function CasePlans({
  project,
  close,
  openRun,
  replay,
  staged,
  stage,
  openSource,
}: {
  project: Project;
  close: () => void;
  openRun: (id: string) => void;
  replay?: Replay | "curate";
  staged: StagedFailure[];
  stage: Dispatch<SetStateAction<StagedFailure[]>>;
  openSource: (source: FailureSource) => void;
}) {
  const [tab, setTab] = useState(
    replay === "curate"
      ? "Curate failures"
      : replay
        ? "Launch plan"
        : "Datasets",
  );
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [curated, setCurated] = useState<Dataset>();
  const [error, fail] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<DatasetSummary[]>(
      "datasets",
      undefined,
      "GET",
      false,
      controller.signal,
    )
      .then((summaries) => {
        if (controller.signal.aborted) return;
        setDatasets((current) =>
          [
            ...current,
            ...summaries.filter(
              (item) => !current.some((next) => next.name === item.name),
            ),
          ].sort((a, b) => a.name.localeCompare(b.name)),
        );
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(e.message);
      });
    return () => controller.abort();
  }, []);
  function saveDataset(dataset: Dataset) {
    if (dataset.revision !== dataset.revisions[0]) return;
    setDatasets((items) => {
      const existing = items.find((item) => item.name === dataset.name);
      if (existing && !dataset.revisions.includes(existing.revision))
        return items;
      return [
        ...items.filter((item) => item.name !== dataset.name),
        {
          name: dataset.name,
          revision: dataset.revision,
          count: dataset.cases.length,
        },
      ].sort((a, b) => a.name.localeCompare(b.name));
    });
  }
  async function saveCurated(dataset: Dataset) {
    try {
      const latest =
        dataset.revision === dataset.revisions[0]
          ? dataset
          : await api<Dataset>("datasets/" + encodeURIComponent(dataset.name));
      saveDataset(latest);
      setCurated((current) =>
        current?.name === latest.name &&
        !latest.revisions.includes(current.revision)
          ? current
          : latest,
      );
    } catch (e) {
      fail(
        "The curated revision was saved. Reopen the dataset to refresh: " +
          (e as Error).message,
      );
    }
  }
  return (
    <Modal title="Datasets and test plans" close={close}>
      <div className="p-5 space-y-4 wrap-anywhere">
        <Seg
          values={["Datasets", "Launch plan", "Curate failures"]}
          current={tab}
          choose={setTab}
        />
        {error && <p role="alert">{error}</p>}
        <div hidden={tab !== "Datasets"}>
          <DatasetLibrary
            summaries={datasets}
            canSave={saveDataset}
            curated={curated}
            openSource={openSource}
          />
        </div>
        <div hidden={tab !== "Launch plan"}>
          <LaunchPlan
            project={project}
            datasets={datasets}
            curated={curated}
            openRun={openRun}
            replay={replay === "curate" ? undefined : replay}
          />
        </div>
        <div hidden={tab !== "Curate failures"}>
          <FailureCases
            datasets={datasets}
            staged={staged}
            saved={saveCurated}
            change={stage}
            open={openSource}
          />
        </div>
      </div>
    </Modal>
  );
}

function withCuratedRevision(
  current: Dataset | undefined,
  curated: Dataset | undefined,
  followLatest = false,
) {
  if (
    !current ||
    !curated ||
    current.name !== curated.name ||
    current.revisions[0] === curated.revisions[0] ||
    !curated.revisions.includes(current.revisions[0])
  )
    return current;
  return followLatest && current.revision === current.revisions[0]
    ? curated
    : { ...current, revisions: curated.revisions };
}

function DatasetLibrary({
  summaries,
  canSave,
  curated,
  openSource,
}: {
  summaries: DatasetSummary[];
  canSave: (value: Dataset) => void;
  curated?: Dataset;
  openSource: (source: FailureSource) => void;
}) {
  const [name, setName] = useState("");
  const [format, setFormat] = useState("csv");
  const [source, setSource] = useState("");
  const [loaded, setSaved] = useState<Dataset>();
  const [sources, setSources] = useState<
    Record<string, StagedFailure["source"]>
  >({});
  const saved = withCuratedRevision(loaded, curated, true);
  useEffect(() => {
    if (saved !== loaded) setSaved(saved);
  }, [loaded, saved]);
  const savedName = saved?.name;
  const savedRevision = saved?.revision;
  useEffect(() => {
    setSources({});
    if (!savedName || !savedRevision) return;
    const controller = new AbortController();
    api<Record<string, StagedFailure["source"]>>(
      "datasets/" +
        encodeURIComponent(savedName) +
        "/sources?revision=" +
        savedRevision +
        "&traces=true",
      undefined,
      "GET",
      false,
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) setSources(data);
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(e.message);
      });
    return () => controller.abort();
  }, [savedName, savedRevision]);
  const [preview, setPreview] = useState<ImportPreview>();
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  const [notice, setNotice] = useState("");
  const body = {
    format,
    source,
    previous: saved?.name === name ? saved.revisions[0] : "",
  };
  function changed() {
    setPreview(undefined);
    fail("");
    setNotice("");
  }
  async function load(dataset: string, revision?: string) {
    changed();
    setBusy(true);
    setName(dataset);
    try {
      setSaved(
        dataset
          ? await api<Dataset>(
              "datasets/" +
                encodeURIComponent(dataset) +
                (revision ? "?revision=" + revision : ""),
            )
          : undefined,
      );
    } catch (e) {
      setSaved(undefined);
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function submit(save: boolean) {
    setBusy(true);
    fail("");
    setNotice("");
    try {
      const path = "datasets/" + encodeURIComponent(name);
      if (save && preview?.revision) {
        const next = await api<Dataset>(
          path,
          { ...body, revision: preview.revision },
          "PUT",
        );
        setSaved(next);
        canSave(next);
        setPreview(undefined);
        setNotice("Saved dataset revision " + next.revision.slice(0, 8) + ".");
      } else {
        setPreview(await api<ImportPreview>(path + "/preview", body));
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-4">
      <p>
        Import reusable test cases into this workspace. Preview changes before
        saving.
      </p>
      <label className="field">
        Saved dataset
        <select
          className="select"
          value={saved?.name ?? ""}
          onChange={(e) => void load(e.target.value)}
          disabled={busy}
        >
          <option value="">New dataset</option>
          {summaries.map((item) => (
            <option key={item.name} value={item.name}>
              {item.name} · {caseCount(item.count)}
            </option>
          ))}
        </select>
      </label>
      {saved && (
        <>
          <label className="field">
            Inspect revision
            <select
              className="select"
              disabled={busy}
              value={saved.revision}
              onChange={(e) => void load(saved.name, e.target.value)}
            >
              {saved.revisions.map((revision, i) => (
                <option value={revision} key={revision}>
                  {revision.slice(0, 8)}
                  {i === 0 ? " · Latest" : ""}
                </option>
              ))}
            </select>
          </label>
          <CaseList cases={saved.cases} />
          {Object.keys(sources).length > 0 && (
            <details>
              <summary className="cursor-pointer">
                Private source evidence
              </summary>
              <ul>
                {Object.entries(sources).map(([id, source]) => (
                  <li key={id}>
                    {"trace" in source ? (
                      <>
                        <strong>{id}</strong>
                        <TraceCitation source={source} />
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="linkbtn"
                          onClick={() => openSource(source)}
                        >
                          {id} · grade v{source.grade}, attempt {source.attempt}
                        </button>
                        <p className="muted">
                          Cited checks · {source.checks.join(", ")}
                        </p>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void submit(false);
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field min-w-0">
            Dataset name
            <input
              className="input"
              value={name}
              disabled={busy || !!saved}
              required
              pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,79}"
              onChange={(e) => {
                setName(e.target.value);
                changed();
              }}
            />
          </label>
          <label className="field min-w-0">
            Format
            <select
              className="select"
              value={format}
              disabled={busy}
              onChange={(e) => {
                setFormat(e.target.value);
                changed();
              }}
            >
              <option value="csv">CSV</option>
              <option value="jsonl">JSONL</option>
            </select>
          </label>
        </div>
        <p className="muted">
          {format === "csv"
            ? "Use id, input.* and expect.* columns, with optional space-separated tags."
            : "Use an id and optional inputs, expected and tags in each JSON object."}
        </p>
        <label className="field">
          Import file (optional)
          <input
            className="file-input"
            type="file"
            accept=".csv,.jsonl"
            disabled={busy}
            onChange={async (event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              changed();
              if (file.size > maxSource * 4 + 3) {
                fail("Choose a file up to 500,000 characters.");
                return;
              }
              setBusy(true);
              try {
                const decoded = new TextDecoder("utf-8", {
                  fatal: true,
                }).decode(await file.arrayBuffer());
                if ([...decoded].length > maxSource) {
                  fail("Choose a file up to 500,000 characters.");
                  return;
                }
                setSource(decoded);
                if (file.name.toLowerCase().endsWith(".jsonl"))
                  setFormat("jsonl");
                else if (file.name.toLowerCase().endsWith(".csv"))
                  setFormat("csv");
              } catch {
                fail("Choose a readable UTF-8 file.");
              } finally {
                setBusy(false);
              }
            }}
          />
        </label>
        <label className="field">
          Case source
          <textarea
            className="textarea min-h-28 font-mono"
            value={source}
            disabled={busy}
            maxLength={maxSource}
            required
            onChange={(e) => {
              setSource(e.target.value);
              changed();
            }}
          />
        </label>
        <button className="btn btn-sm" disabled={busy || !name || !source}>
          Preview import
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {preview && (
        <section aria-label="Import preview" className="space-y-2">
          <h3>Import preview</h3>
          {preview.errors.length ? (
            <ul role="alert" className="list-disc pl-5">
              {preview.errors.map(({ line, message }, index) => (
                <li key={index}>
                  Row {line} · {message}
                </li>
              ))}
            </ul>
          ) : (
            <>
              <p role="status">
                {caseCount(preview.cases.length)} · {preview.added.length} added
                · {preview.changed.length} changed · {preview.removed.length}{" "}
                removed
              </p>
              {preview.removed.length > 0 && (
                <p>Removed from this revision · {preview.removed.join(", ")}</p>
              )}
              <CaseList cases={preview.cases} />
              <button
                className="btn btn-primary btn-sm"
                disabled={busy || !preview.revision}
                onClick={() => void submit(true)}
              >
                Save revision
              </button>
            </>
          )}
        </section>
      )}
    </div>
  );
}

function CaseList({ cases }: { cases: Case[] }) {
  return (
    <details className="cardline p-3">
      <summary className="cursor-pointer">
        Inspect {caseCount(cases.length)}
      </summary>
      <ul className="divide-y divide-base-300">
        {cases.map((item) => (
          <li key={item.id} className="py-2">
            <strong>{item.id}</strong>
            {item.tags.length > 0 && (
              <span className="muted"> · {item.tags.join(", ")}</span>
            )}
            <dl className="mt-1 text-sm">
              {Object.entries(item.inputs).map(([key, value]) => (
                <div key={"input." + key}>
                  <dt className="inline font-mono">input.{key} </dt>
                  <dd className="inline whitespace-pre-wrap">{value}</dd>
                </div>
              ))}
              {Object.entries(item.expected).map(([key, value]) => (
                <div key={"expect." + key}>
                  <dt className="inline font-mono">expect.{key} </dt>
                  <dd className="inline whitespace-pre-wrap">{value}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
    </details>
  );
}

const demoTargets = ["demo", "demo-fixed"];

function LaunchPlan({
  project,
  datasets,
  curated,
  openRun,
  replay,
}: {
  project: Project;
  datasets: DatasetSummary[];
  curated?: Dataset;
  openRun: (id: string) => void;
  replay?: Replay;
}) {
  const [initialReplay] = useState(replay);
  const [dataset, setDataset] = useState<DatasetSummary | undefined>(
    initialReplay && {
      name: initialReplay.dataset,
      revision: initialReplay.revision,
      count: 0,
    },
  );
  const [loadedVersions, setVersions] = useState<Dataset>();
  const versions = withCuratedRevision(loadedVersions, curated);
  useEffect(() => {
    if (versions !== loadedVersions) setVersions(versions);
  }, [loadedVersions, versions]);
  const [selection, setSelection] = useState(
    project.definition.scenarios.some((item) => item.id === replay?.template)
      ? replay!.template
      : "",
  );
  const [targets, setTargets] = useState(demoTargets);
  const [confirmed, setConfirmed] = useState(false);
  const choices = dataset
    ? Object.keys(project.targets).filter((name) => {
        const target = project.targets[name];
        return !target.alias && target.mode !== "telephony";
      })
    : demoTargets;
  const [attempts, setAttempts] = useState(1);
  const [change, setChange] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [lookup, setLookup] = useState(
    () => sessionStorage.getItem("lastLaunchPlan") ?? "",
  );
  const [guideArmed, armGuide] = useState(false);
  const [guideKey, setGuideKey] = useState(
    () => sessionStorage.getItem("bookingWalkthrough") ?? "",
  );
  const [pendingGuide, setPendingGuide] = useState(
    () => sessionStorage.getItem("pendingBookingWalkthrough") ?? "",
  );
  const [busy, setBusy] = useState(!!initialReplay);
  const [error, fail] = useState("");
  useEffect(() => {
    if (!initialReplay) return;
    const controller = new AbortController();
    api<Dataset>(
      "datasets/" +
        encodeURIComponent(initialReplay.dataset) +
        "?revision=" +
        initialReplay.revision,
      undefined,
      "GET",
      false,
      controller.signal,
    ).then(
      (detail) => {
        if (controller.signal.aborted) return;
        setVersions(detail);
        setBusy(false);
      },
      (e) => {
        if (controller.signal.aborted) return;
        setDataset(undefined);
        setSelection("");
        fail(e.message);
        setBusy(false);
      },
    );
    return () => controller.abort();
  }, [initialReplay]);
  const [uncertain, setUncertain] = useState(
    () => sessionStorage.getItem("pendingCasePlan") ?? "",
  );
  function recover(key: string) {
    setUncertain(key);
    sessionStorage.setItem("pendingCasePlan", key);
  }
  function resolveRecovery(key: string) {
    setUncertain((current) => (current === key ? "" : current));
    if (sessionStorage.getItem("pendingCasePlan") === key)
      sessionStorage.removeItem("pendingCasePlan");
  }
  const pending = useRef<{
    selection: Plan;
    preview: string;
    key: string;
    confirm_external: boolean;
  }>(undefined);
  function clearPreview(keepGuide = false) {
    setPreview(undefined);
    if (!keepGuide) armGuide(false);
    fail("");
  }
  function forgetGuide(key: string) {
    setPendingGuide((current) => (current === key ? "" : current));
    if (sessionStorage.getItem("pendingBookingWalkthrough") === key)
      sessionStorage.removeItem("pendingBookingWalkthrough");
  }
  function confirmGuide(key: string) {
    if (sessionStorage.getItem("pendingBookingWalkthrough") === key) {
      sessionStorage.setItem("bookingWalkthrough", key);
    }
    if (sessionStorage.getItem("bookingWalkthrough") === key) {
      setGuideKey(key);
      forgetGuide(key);
    }
  }
  function plan(): Plan {
    return {
      selection,
      dataset: dataset?.name ?? null,
      dataset_revision: dataset?.revision ?? null,
      targets,
      attempts,
      change,
    };
  }
  async function submit(
    action: "preview" | "start" | "lookup" | "cancel",
    receiptKey?: string,
  ) {
    setBusy(true);
    fail("");
    try {
      if (action === "preview") {
        setPreview(undefined);
        setConfirmed(false);
        setPreview(await api<Preview>("launch-plans/preview", plan()));
        setReceipt(undefined);
      } else if (action === "start") {
        if (!preview) return;
        const request = pending.current ?? {
          selection: plan(),
          preview: preview.preview,
          key: crypto.randomUUID(),
          confirm_external: confirmed,
        };
        pending.current = request;
        recover(request.key);
        sessionStorage.setItem("lastLaunchPlan", request.key);
        if (guideArmed) {
          sessionStorage.setItem("pendingBookingWalkthrough", request.key);
          setPendingGuide(request.key);
        }
        setLookup(request.key);
        setReceipt(await api<Receipt>("launch-plans", request));
        confirmGuide(request.key);
        pending.current = undefined;
        resolveRecovery(request.key);
        setPreview(undefined);
      } else {
        const key =
          action === "cancel" ? receipt?.key : (receiptKey ?? lookup.trim());
        if (!key) return;
        const path = "launch-plans/" + encodeURIComponent(key);
        if (action === "cancel") await api(path + "/cancel", {});
        setReceipt(await api<Receipt>(path));
        confirmGuide(key);
        if (uncertain === key) {
          pending.current = undefined;
          resolveRecovery(key);
          setPreview(undefined);
        }
      }
    } catch (e) {
      if (
        action === "start" &&
        e instanceof ApiError &&
        e.reason === "plan_stale" &&
        pending.current
      ) {
        resolveRecovery(pending.current.key);
        forgetGuide(pending.current.key);
        pending.current = undefined;
        setPreview(undefined);
      }
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const active = receipt?.runs.some((run) => run.busy) ?? false;
  const receiptKey = receipt?.key;
  useEffect(() => {
    if (!receiptKey || !active) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const next = await api<Receipt>(
          "launch-plans/" + encodeURIComponent(receiptKey!),
          undefined,
          "GET",
          false,
          controller.signal,
        );
        if (!controller.signal.aborted) setReceipt(next);
      } catch {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 2000);
        return;
      }
      if (!controller.signal.aborted) timer = setTimeout(refresh, 1000);
    }
    timer = setTimeout(refresh, 1000);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [receiptKey, active]);
  async function chooseDataset(name: string) {
    clearPreview();
    setSelection("");
    setVersions(undefined);
    setTargets(demoTargets);
    setDataset(datasets.find((item) => item.name === name));
    if (!name) return;
    setBusy(true);
    try {
      const detail = await api<Dataset>("datasets/" + encodeURIComponent(name));
      setDataset({
        name,
        revision: detail.revision,
        count: detail.cases.length,
      });
      setVersions(detail);
    } catch (e) {
      setDataset(undefined);
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const disabled = busy || !!uncertain;
  const example = project.definition.scenarios.find(
    (item) => item.id === "reschedule",
  );
  const guideReceipt = receipt?.key === guideKey ? receipt : undefined;
  const exampleRun = guideReceipt?.launches.find(
    (group) => group.target === "demo",
  )?.ids[0];
  const readGuideRun =
    exampleRun && guideReceipt?.runs.find((run) => run.id === exampleRun);
  function prepareGuide() {
    clearPreview();
    armGuide(true);
    setDataset(undefined);
    setVersions(undefined);
    setSelection("reschedule");
    setTargets(["demo-fixed", "demo"]);
    setAttempts(1);
    setReceipt(undefined);
  }
  return (
    <div className="space-y-4">
      <p>
        Compare the two mock agents or choose a saved dataset to test configured
        agents. Preview the caller turns, targets and attempt count before
        starting.
      </p>
      {(example || guideKey || pendingGuide) && (
        <details className="cardline p-3 space-y-2">
          <summary className="cursor-pointer font-semibold">
            Booking walkthrough
          </summary>
          <p>Compare two local mock agents on the booking example.</p>
          <ol className="list-decimal pl-5 space-y-1">
            <li>
              Prepare the booking setup and preview the caller turns, checks and
              targets.
            </li>
            <li>
              Start after checking the preview. The included example expects
              Friday and the demo agent books Thursday.
            </li>
            <li>
              Open the demo result and choose Compare launches. Inspect the two
              original outcomes and export the comparison if you want to share
              it.
            </li>
          </ol>
          <div className="flex flex-wrap gap-2">
            {example && (
              <button
                className="btn btn-sm"
                disabled={disabled}
                onClick={prepareGuide}
              >
                Prepare booking comparison
              </button>
            )}
            {pendingGuide && (
              <button
                className="btn btn-sm"
                disabled={busy}
                onClick={() => {
                  setLookup(pendingGuide);
                  void submit("lookup", pendingGuide);
                }}
              >
                Find pending booking receipt
              </button>
            )}
            {guideKey && !guideReceipt && (
              <button
                className="btn btn-sm"
                disabled={busy}
                onClick={() => {
                  setLookup(guideKey);
                  void submit("lookup", guideKey);
                }}
              >
                Resume booking walkthrough
              </button>
            )}
            {readGuideRun && !readGuideRun.busy && (
              <button
                className="btn btn-sm"
                onClick={() => openRun(readGuideRun.id)}
              >
                Open demo evidence
              </button>
            )}
          </div>
        </details>
      )}
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          void submit("preview");
        }}
      >
        <label className="field">
          Use saved cases (optional)
          <select
            className="select"
            disabled={disabled}
            value={dataset?.name ?? ""}
            onChange={(e) => {
              void chooseDataset(e.target.value);
            }}
          >
            <option value="">Use a scenario or suite directly</option>
            {datasets.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name} · {item.revision.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
        {dataset && versions && (
          <label className="field">
            Dataset revision
            <select
              className="select"
              disabled={disabled}
              value={dataset.revision}
              onChange={(e) => {
                setDataset({ ...dataset, revision: e.target.value });
                clearPreview();
              }}
            >
              {versions.revisions.map((revision) => (
                <option key={revision} value={revision}>
                  {revision.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field">
          {dataset ? "Scenario template" : "Scenario or suite"}
          <select
            className="select"
            required
            value={selection}
            disabled={disabled}
            onChange={(e) => {
              setSelection(e.target.value);
              clearPreview();
            }}
          >
            <option value="">Choose a selection</option>
            {project.definition.scenarios.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
            {!dataset &&
              Object.keys(project.definition.suites).map((id) => (
                <option key={id} value={id}>
                  Suite · {id}
                </option>
              ))}
          </select>
        </label>
        <fieldset disabled={disabled} className="min-w-0">
          <legend className="mb-1">
            {dataset ? "Targets" : "Mock targets"} · {targets.length} selected
          </legend>
          <div className="flex max-h-56 flex-wrap gap-x-5 gap-y-2 overflow-y-auto p-1">
            {choices.map((target) => (
              <label
                className="flex min-w-0 items-center gap-2 wrap-anywhere"
                key={target}
              >
                <input
                  type="checkbox"
                  className="checkbox checkbox-sm"
                  checked={targets.includes(target)}
                  onChange={(e) => {
                    setTargets(
                      e.target.checked
                        ? [...targets, target]
                        : targets.filter((item) => item !== target),
                    );
                    clearPreview();
                  }}
                />
                <span>
                  {targetLabel(target, project.targets)}
                  {!demoTargets.includes(target) &&
                    !project.targets[target].label &&
                    " · " + project.targets[target].mode}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field min-w-0">
            Attempts per case per target
            <input
              className="input"
              type="number"
              min={1}
              max={20}
              required
              disabled={disabled}
              value={attempts || ""}
              onChange={(e) => {
                setAttempts(Number(e.target.value));
                clearPreview();
              }}
            />
          </label>
          <label className="field min-w-0">
            Change reference (optional)
            <input
              className="input"
              maxLength={200}
              disabled={disabled}
              value={change}
              onChange={(e) => {
                setChange(e.target.value);
                clearPreview(true);
              }}
            />
          </label>
        </div>
        <button
          className="btn btn-sm"
          disabled={disabled || !selection || !targets.length}
        >
          Preview launch plan
        </button>
      </form>
      {preview && (
        <section
          className="cardline p-3 space-y-2 wrap-anywhere"
          aria-label="Launch plan preview"
        >
          <p>
            <strong>
              {preview.planned} planned{" "}
              {preview.planned === 1 ? "attempt" : "attempts"}
            </strong>{" "}
            · {preview.mode}
          </p>
          <p className="muted">
            {caseCount(preview.cases.length)} · {preview.attempts} per case per
            target · Project {preview.project_revision.slice(0, 8)}
          </p>
          <ul className="list-disc pl-5">
            {preview.targets.map((target) => (
              <li key={target.name}>
                {recordedTarget({
                  target: target.name,
                  target_label: target.label,
                  target_account: target.account,
                  mode: target.mode,
                })}{" "}
                {!target.label && "· " + target.mode + " "}· {target.tools}{" "}
                tools · {target.version}
                {target.speech.tts && (
                  <div>Caller voice · {describeProfile(target.speech.tts)}</div>
                )}
                {target.speech.stt && (
                  <div>
                    Reply transcription · {describeProfile(target.speech.stt)}
                  </div>
                )}
              </li>
            ))}
          </ul>
          <details>
            <summary className="cursor-pointer">Inspect resolved cases</summary>
            <ol className="space-y-2 mt-2">
              {preview.cases.map((item) => (
                <li key={item.id}>
                  <strong>{item.id}</strong>
                  {item.turns && (
                    <ul className="pl-3">
                      {item.turns.map((turn, i) => (
                        <li key={i}>{turn}</li>
                      ))}
                    </ul>
                  )}
                  {item.checks && (
                    <ul className="pl-3 muted">
                      {item.checks.map((check) => (
                        <li key={check.name}>
                          {check.name} · {check.expect}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          </details>
          {preview.external_attempts > 0 && (
            <label className="flex items-start gap-2">
              <input
                className="checkbox checkbox-sm mt-0.5"
                type="checkbox"
                disabled={busy || !!pending.current}
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              <span>
                I approve sending {preview.external_attempts}{" "}
                {preview.external_attempts === 1 ? "attempt" : "attempts"} to
                configured agents. These can incur charges and trigger real
                tools.
              </span>
            </label>
          )}
          <button
            className="btn btn-sm btn-primary"
            disabled={busy || (preview.external_attempts > 0 && !confirmed)}
            onClick={() => void submit("start")}
          >
            {pending.current
              ? "Retry same request"
              : "Start " +
                preview.planned +
                (preview.planned === 1 ? " attempt" : " attempts")}
          </button>
          {pending.current && (
            <p className="muted">
              Start unconfirmed. Retry with the same key or look up the receipt.
            </p>
          )}
        </section>
      )}
      <form
        className="flex flex-wrap gap-2 items-end"
        onSubmit={(e) => {
          e.preventDefault();
          void submit("lookup");
        }}
      >
        <label className="field min-w-0">
          Request key
          <input
            className="input font-mono"
            maxLength={80}
            value={lookup}
            onChange={(e) => setLookup(e.target.value)}
          />
        </label>
        <button className="btn btn-sm" disabled={busy || !lookup.trim()}>
          Find receipt
        </button>
      </form>
      {uncertain && (
        <div className="space-y-2">
          {!pending.current && (
            <p role="status">
              There’s an unconfirmed launch request. Find the receipt using key{" "}
              <code>{uncertain}</code>.
            </p>
          )}
          <button
            className="btn btn-ghost btn-sm"
            disabled={busy}
            onClick={() => {
              if (
                window.confirm(
                  "Discard this recovery key? A previous request may already have started.",
                )
              ) {
                pending.current = undefined;
                resolveRecovery(uncertain);
                forgetGuide(uncertain);
                clearPreview();
              }
            }}
          >
            Discard recovery key
          </button>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {receipt && (
        <section className="space-y-2" aria-label="Launch receipt">
          <p role="status">
            {receipt.runs.filter((run) => !run.busy).length} of{" "}
            {receipt.runs.length} runs finished or cancelled · {receipt.planned}{" "}
            planned {receipt.planned === 1 ? "attempt" : "attempts"}
          </p>
          {receipt.runs.some((run) => run.execution === "queued") && (
            <button
              className="btn btn-sm"
              disabled={busy}
              onClick={() => void submit("cancel")}
            >
              Cancel queued runs
            </button>
          )}
          {receipt.launches.map((group) => (
            <div key={group.target} className="cardline p-3">
              <h3 className="wrap-anywhere">{recordedTarget(group)}</h3>
              <ul className="space-y-1">
                {group.ids.map((id) => {
                  const run = receipt.runs.find((item) => item.id === id);
                  return (
                    <li key={id}>
                      <button className="linkbtn" onClick={() => openRun(id)}>
                        Open run {id.slice(0, 8)}
                      </button>{" "}
                      · {run?.outcome ?? run?.execution ?? "Unavailable"}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
