import { VoiceTiming } from "./VoiceTiming";
import { CallOutputs } from "./CallOutputs";
import { LaunchReport, GateSummary, type Gate } from "./LaunchReport";
import { TraceExport, TraceFiles } from "./TraceFiles";
import { LaunchGrades } from "./LaunchGrades";
import { Settings } from "./Settings";
import { Workspaces } from "./Workspaces";
import type { WorkspaceDraft } from "./useWorkspaceDraft";
import { Regressions, type LaunchInvestigation } from "./Regressions";
import { AgentVersion, ObservedDeployment, VersionFields } from "./Provenance";
import { VoiceTurn } from "./VoiceTurn";
import type { Comparison } from "./types";
import {
  useCallback,
  useLayoutEffect,
  useState,
  useEffect,
  useEffectEvent,
  useRef,
  type Ref,
} from "react";
import { createRoot } from "react-dom/client";
import {
  AudioLines,
  PanelLeft,
  FolderGit2,
  ChevronDown,
  Search,
  BookOpen,
  Settings2,
  Play,
  Plus,
  FlaskConical,
  History,
  UserRound,
  Bot,
  Wrench,
  CornerDownRight,
  GitBranch,
  ClipboardCheck,
  RefreshCw,
  Pencil,
  Send,
  Square,
  ShieldCheck,
  Pin,
  ChevronRight,
  CheckCircle2,
  X,
  XCircle,
  CircleDashed,
  Clock3,
  FileUp,
  Layers,
  MessageSquareText,
  AlertTriangle,
} from "lucide-react";
import {
  api,
  ApiError,
  OFFLINE,
  checkKinds,
  mocksSupported,
  type Project,
  type Scenario,
  type SpeechRole,
  type Summary,
  type Run,
  type Item,
  type Result,
} from "./types";
import { Triage } from "./Triage";
import { Baseline, Copy, readEvidence, evidenceHash } from "./Evidence";
import { Changes, type Investigation } from "./Changes";
import { CasePlans } from "./CasePlans";
import {
  failureKey,
  type FailureSource,
  type StagedFailure,
} from "./FailureCases";
import {
  TargetChoices,
  describeProfile,
  recordedTarget,
  targetLabel,
  setupSummary,
} from "./Targets";

import { Editor, Modal, passRate, Seg } from "./editor";
import "./style.css";

const date = (s: string) =>
  new Date(s).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
type ReferenceDraft = { value: string; previous: string };
type Judgment = {
  grade: number;
  outcome: string;
  reason: string;
  event: string;
};

function ReferenceOutcome({
  draft,
  edit,
  check,
  previous,
  disabled,
  onSave,
}: {
  check: Result;
  draft?: ReferenceDraft;
  edit: (draft?: ReferenceDraft) => void;
  previous: string;
  disabled: boolean;
  onSave: (value: string) => void;
}) {
  const value = draft?.value ?? previous;
  const stale = draft && draft.previous !== previous;
  return (
    <div className="mt-2 space-y-2">
      <p className="text-sm wrap-anywhere">
        {check.turn ? "Turn " + check.turn + " · " : ""}
        {check.expect}
      </p>
      <label className="block text-sm">
        Reference outcome
        <select
          aria-label={"Reference outcome for " + check.name}
          className="select select-sm w-full mt-1"
          disabled={disabled || stale}
          value={value}
          onChange={(e) =>
            edit(
              e.target.value === previous
                ? undefined
                : { value: e.target.value, previous },
            )
          }
        >
          <option value="unset">Unlabeled</option>
          <option value="pass">Pass</option>
          <option value="fail">Fail</option>
          <option value="inconclusive">Inconclusive</option>
        </select>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <button
          disabled={disabled || stale || value === previous}
          className="btn btn-sm"
          onClick={() => onSave(value)}
        >
          Save reference
        </button>
        {stale ? (
          <p role="alert">
            Reference changed.{" "}
            <button className="linkbtn" onClick={() => edit()}>
              Discard draft
            </button>
          </p>
        ) : value !== previous ? (
          <span className="muted text-sm">Unsaved</span>
        ) : (
          previous !== "unset" && (
            <span className="text-sm">
              {!check.evidence.length
                ? "Reference saved"
                : previous === check.outcome
                  ? "Agrees"
                  : "Disagrees"}
            </span>
          )
        )}
      </div>
    </div>
  );
}

function ManualReview({
  interrupted,
  draft,
  edit,
  version,
  check,
  events,
  disabled,
  onSave,
}: {
  check: Result;
  events: Item[];
  interrupted: boolean;
  draft?: Judgment;
  edit: (draft?: Judgment) => void;
  version: number;
  disabled: boolean;
  onSave: (outcome: string, reason: string, event: number) => void;
}) {
  const current = draft ?? {
    grade: version,
    outcome: "",
    event: "",
    reason: "",
  };
  const { outcome, reason, event } = current;
  const stale = current.grade !== version || interrupted;
  return (
    <details open={!!draft} className="mt-2 text-sm wrap-anywhere">
      <summary className="linkbtn cursor-pointer">
        {check.manual_client ? "Revise judgment" : "Review manually"}
      </summary>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!disabled && !stale)
            onSave(outcome, reason.trim(), Number(event));
        }}
      >
        {stale && (
          <p role="alert">
            Draft from v{current.grade}.{" "}
            {interrupted ? "Grading was interrupted." : "The grade changed."}{" "}
            Review the latest evidence before starting again.
          </p>
        )}
        <p>
          {check.turn ? "Turn " + check.turn + " · " : ""}
          {check.expect}
        </p>
        <label className="field">
          Decision
          <select
            disabled={disabled || stale}
            className="select select-sm"
            required
            value={outcome}
            onChange={(e) => edit({ ...current, outcome: e.target.value })}
          >
            <option value="">Choose a decision</option>
            <option value="pass">Pass</option>
            <option value="fail">Fail</option>
            <option value="inconclusive">Inconclusive</option>
          </select>
        </label>
        <label className="field">
          Supporting event
          <select
            disabled={disabled || stale}
            className="select select-sm min-w-0"
            value={event}
            onChange={(e) => edit({ ...current, event: e.target.value })}
            required={outcome !== "inconclusive"}
          >
            <option value="">
              {outcome === "inconclusive" ? "No citation" : "Choose an event"}
            </option>
            {events
              .filter((e) => !check.turn || e.turn === check.turn)
              .map((e) => (
                <option key={e.id} value={e.id}>
                  #{e.id} · {e.kind} · {(e.name || e.text).slice(0, 60)}
                </option>
              ))}
          </select>
        </label>
        <label className="field">
          Reason
          <textarea
            disabled={disabled || stale}
            required
            value={reason}
            onChange={(e) => edit({ ...current, reason: e.target.value })}
            maxLength={8000}
            className="textarea"
            rows={2}
          />
        </label>
        <p className="muted">
          Adds a grading version. The original merge gate stays unchanged.
        </p>
        <button
          className="btn btn-sm"
          type="submit"
          disabled={disabled || stale}
        >
          Save judgment
        </button>
        {draft && (
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            disabled={disabled}
            onClick={() => edit()}
          >
            Discard draft
          </button>
        )}
      </form>
    </details>
  );
}

function historyStatus(
  run: Pick<Summary, "busy" | "grading_error" | "execution" | "verdict">,
) {
  if (run.busy) return "Running";
  if (run.grading_error) return "Grading interrupted";
  if (run.execution === "error") return "Execution error";
  if (run.execution === "cancelled") return "Cancelled";
  return run.verdict;
}

function SuiteStatus({ id }: { id: string }) {
  const [message, setMessage] = useState("Suite accepted.");
  useEffect(() => {
    // Verification includes every original result, even outside recent history.
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      try {
        const { passed, failed, incomplete, pending } = await api<Gate>(
          "runs/" + id + "/verification",
          undefined,
          "GET",
          false,
          controller.signal,
        );
        const done = passed + failed + incomplete;
        setMessage(
          pending
            ? `Suite running. ${done} of ${done + pending} finished.`
            : `Suite finished. ${passed} passed, ${failed} failed, ${incomplete} incomplete.`,
        );
        if (!pending) return;
      } catch {
        if (controller.signal.aborted) return;
        setMessage("Suite status unavailable. Retrying…");
      }
      timer = window.setTimeout(refresh, 1800);
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [id]);
  return message;
}

function Status({ v }: { v: string }) {
  const Icon =
    v === "fail"
      ? XCircle
      : v === "pass"
        ? CheckCircle2
        : v === "inconclusive"
          ? AlertTriangle
          : CircleDashed;
  return (
    <span className={"pill " + v}>
      <Icon />
      {v}
    </span>
  );
}
function jumpTo(id: string) {
  const element = document.getElementById(id);
  element?.focus({ preventScroll: true });
  element?.scrollIntoView({ block: "center" });
}

function chapterTime(ms: number) {
  const tenths = Math.round(ms / 100);
  const minutes = Math.floor(tenths / 600);
  const seconds = String(Math.floor(tenths / 10) % 60).padStart(2, "0");
  return minutes + ":" + seconds + "." + (tenths % 10);
}

function Entry({
  item,
  active,
  fromCheck,
  audioOffset,
  seekAudio,
}: {
  item: Omit<Item, "id"> & { id?: number };
  active: boolean;
  fromCheck?: number;
  audioOffset?: number;
  seekAudio?: (offset: number) => void;
}) {
  const { kind, text, id, name, data, latency_ms } = item;
  const Icon =
    kind === "caller"
      ? UserRound
      : kind === "agent"
        ? Bot
        : kind === "tool"
          ? Wrench
          : CornerDownRight;
  return (
    <article
      className="entry"
      tabIndex={id ? -1 : undefined}
      aria-label={id ? "Evidence event " + id : undefined}
      id={id ? "event-" + id : undefined}
    >
      <div className={"iconbox " + kind}>
        <Icon />
      </div>
      <div
        className={
          "min-w-0 flex-1 rounded-lg p-2 -m-2 " +
          (active ? "match bg-primary/5" : "")
        }
      >
        <div className="flex gap-2 items-center min-h-8">
          <strong>
            {
              {
                caller: "Caller",
                agent:
                  data?.source === "audio"
                    ? "Agent · transcribed audio"
                    : "Agent",
                generated: "Generated reply",
                interruption: "Interruption",
                result: "Tool result",
                tool: "Tool call",
                recognition: "Caller as recognized by target",
              }[kind]
            }
          </strong>
          {id ? (
            <small className="font-mono">#{id}</small>
          ) : (
            <span className="pill text-primary">Interim</span>
          )}
          {latency_ms != null && (
            <small className="ml-auto font-mono">{latency_ms} ms</small>
          )}
        </div>
        {name && (
          <details
            className="cardline mt-1 p-3"
            open={active || kind === "tool"}
          >
            <summary className="cursor-pointer font-mono text-primary">
              {name}
            </summary>
            <pre className="mt-2 text-[13px]">
              {JSON.stringify(data, null, 2)}
            </pre>
          </details>
        )}
        {text && <p className="whitespace-pre-wrap">{text}</p>}
        {audioOffset !== undefined && seekAudio && (
          <button
            className="linkbtn mt-2 mr-3"
            onClick={() => seekAudio(audioOffset)}
          >
            Seek to reply {id} · {chapterTime(audioOffset)}
          </button>
        )}
        {fromCheck !== undefined && (
          <button
            className="linkbtn mt-2"
            onClick={() => jumpTo("check-" + fromCheck)}
          >
            Back to check
          </button>
        )}
      </div>
    </article>
  );
}

const speechRoles = ["tts", "stt"] as const;
const speechLabels = { tts: "Caller voice", stt: "Reply transcription" };
type SpeechChoices = Partial<Record<SpeechRole, string>> & { record?: boolean };

function keepSpeech(
  choices: SpeechChoices,
  targets: (Project["targets"][string] | undefined)[],
) {
  const result: SpeechChoices = {};
  for (const role of speechRoles) {
    const value = choices[role];
    if (
      value &&
      targets.length &&
      targets.every((target) =>
        target?.speech?.[role]?.some(({ name }) => name === value),
      )
    )
      result[role] = value;
  }
  return result;
}

function speechSetup(
  project: Project,
  targets: (Project["targets"][string] | undefined)[],
  choices: SpeechChoices,
  set: (next: SpeechChoices) => void,
  openKey: (role: string) => void,
) {
  const values: SpeechChoices = {};
  let missing = false;
  const fields = speechRoles.map((role) => {
    const profiles = targets[0]?.speech?.[role];
    if (!profiles || !targets.every((t) => t?.speech?.[role])) return null;
    const value = choices[role] ?? profiles[0].name;
    values[role] = value;
    const unavailable = !profiles.some((p) => p.name === value);
    if (unavailable) missing = true;
    return (
      <label key={role} className="field min-w-0 w-full">
        {speechLabels[role]}
        <select
          className="select min-w-0"
          value={value}
          onChange={(e) => set({ ...choices, [role]: e.target.value })}
        >
          {unavailable && (
            <option value={value} disabled>
              {value} · Unavailable
            </option>
          )}
          {profiles.map((p) => (
            <option value={p.name} key={p.name}>
              {describeProfile(p)}
            </option>
          ))}
        </select>
      </label>
    );
  });
  for (const role of speechRoles) {
    const names = new Set(
      targets.map((t) => values[role] ?? t?.speech?.[role]?.[0]?.name),
    );
    for (const name of names) {
      const key = project.inference_keys?.[role + "." + name];
      if (!name || !key?.provider || key.active) continue;
      missing = true;
      fields.push(
        <p key={role + "." + name} role="status">
          {speechLabels[role]} · {name} needs a key.{" "}
          <button
            type="button"
            className="link"
            onClick={() => openKey(role + "." + name)}
          >
            {project.credentials_enabled
              ? key.saved_provider
                ? "Review inactive key"
                : "Add key in Settings"
              : "Review credential storage in Settings"}
            <span className="sr-only">
              {" "}
              for {speechLabels[role]} · {name}
            </span>
          </button>
        </p>,
      );
    }
  }
  for (const issue of new Set(targets.map((t) => t?.launch_issue))) {
    if (!issue) continue;
    missing = true;
    fields.push(
      <p key={issue} role="alert">
        {issue}
      </p>,
    );
  }
  const speechIssues = targets.map((target) => {
    const profiles = target?.speech?.stt;
    const selected = values.stt
      ? profiles?.find((v) => v.name === values.stt)
      : profiles?.[0];
    return selected?.launch_issue;
  });
  for (const issue of new Set(speechIssues)) {
    if (!issue) continue;
    missing = true;
    fields.push(
      <p key={"speech-" + issue} role="alert">
        {issue} Check Speech in Settings.
      </p>,
    );
  }
  if (values.stt) {
    values.record = choices.record ?? false;
    fields.push(
      <label key="record" className="flex gap-3 items-center cursor-pointer">
        <input
          className="toggle toggle-sm toggle-primary"
          type="checkbox"
          checked={values.record}
          onChange={(e) => set({ ...choices, record: e.target.checked })}
        />
        <span>
          Save call audio
          <small className="block muted">
            Keep both voices on this device for each completed attempt.
          </small>
        </span>
      </label>,
    );
  }
  return { values, missing, fields };
}

function Recording({
  url,
  disabled,
  remove,
  player,
  chapters,
  seek,
  failed,
  onError,
}: {
  url: string;
  disabled: boolean;
  remove: () => void;
  player: Ref<HTMLAudioElement>;
  chapters?: Record<number, number>;
  seek: (offset: number) => void;
  failed: boolean;
  onError: () => void;
}) {
  return (
    <section aria-label="Call recording" className="mt-4">
      <div className="flex items-center flex-wrap gap-2 mb-2">
        <h2 className="mr-auto">Call audio</h2>
        <a className="btn btn-sm btn-ghost" href={url} download>
          Download WAV
        </a>
        <button
          className="btn btn-sm btn-ghost"
          disabled={disabled}
          onClick={() => {
            if (
              window.confirm(
                "Permanently delete this attempt’s audio? The transcript and grades will stay.",
              )
            )
              remove();
          }}
        >
          Delete audio
        </button>
      </div>
      <audio
        ref={player}
        controls
        preload="metadata"
        className="w-full h-10"
        src={url}
        aria-label="Caller and agent audio"
        onError={onError}
      />
      {!failed && chapters && (
        <details className="mt-2">
          <summary className="cursor-pointer">Recording chapters</summary>
          <ol className="flex flex-wrap gap-2 mt-2">
            {Object.entries(chapters).map(([id, offset]) => (
              <li key={id}>
                <button className="btn btn-sm" onClick={() => seek(offset)}>
                  Reply {id} · {chapterTime(offset)}
                </button>
              </li>
            ))}
          </ol>
        </details>
      )}
      {failed && (
        <p role="alert">
          Couldn’t load the recording. Check the local file and reload.
        </p>
      )}
    </section>
  );
}

function Verification({
  id,
  selection,
  multiple,
  comparing,
  setComparing,
  restore,
  restoreKey,
  openOriginal,
  open,
}: {
  id: string;
  selection: string;
  multiple: boolean;
  comparing: boolean;
  setComparing: (open: boolean) => void;
  restore?: LaunchInvestigation;
  restoreKey?: string;
  openOriginal: (
    id: string,
    graded: boolean,
    review: LaunchInvestigation,
  ) => void;
  open: (id: string, edition: number) => void;
}) {
  const [grading, rejudge] = useState<string>();
  const [gate, setGate] = useState<Gate>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  async function check() {
    setLoading(true);
    setError("");
    try {
      setGate(await api<Gate>("runs/" + id + "/verification"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return (
    <section
      aria-label="Launch verification"
      className="border-t border-base-300 mt-5 pt-4 space-y-2"
    >
      <h3 className="wrap-anywhere">Launch · {selection}</h3>
      {error && <p role="alert">{error}</p>}
      {gate && !error && (
        <div role="status">
          <GateSummary gate={gate} />
        </div>
      )}
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {(!gate || gate.pending > 0) && (
          <button
            disabled={loading}
            aria-busy={loading}
            className="linkbtn"
            onClick={check}
          >
            {gate ? "Refresh verification" : "Check merge gate"}
          </button>
        )}
        <LaunchReport id={id} selection={selection} />
        <button className="linkbtn" onClick={() => setComparing(true)}>
          Compare launches
        </button>
        {multiple && (
          <button className="linkbtn" onClick={() => rejudge("")}>
            Rejudge launch
          </button>
        )}
      </div>
      {grading !== undefined && (
        <LaunchGrades
          id={id}
          baseline={grading}
          selection={selection}
          open={(member) => open(member, -1)}
          close={() => rejudge(undefined)}
        />
      )}
      {comparing && (
        <Modal
          title={"Compare launches · " + selection}
          close={() => setComparing(false)}
        >
          <Regressions
            key={restoreKey ?? id}
            id={id}
            restore={restore}
            preview={(baseline) => {
              setComparing(false);
              rejudge(baseline);
            }}
            open={openOriginal}
          />
        </Modal>
      )}
    </section>
  );
}

function FailureDraft({
  grade,
  attempt,
  close,
  create,
  stage,
}: {
  grade: number;
  attempt: number;
  close: () => void;
  stage?: (source: { grade: number; attempt: number }) => void;
  create: (
    include: boolean,
    source: { grade: number; attempt: number },
  ) => Promise<void>;
}) {
  const [source] = useState({ grade, attempt });
  const [include, setInclude] = useState(false);
  const [error, fail] = useState("");
  const [busy, lock] = useState(false);
  async function start() {
    lock(true);
    try {
      await create(include, source);
    } catch (e) {
      fail((e as Error).message);
      lock(false);
    }
  }
  return (
    <Modal title="Create test from failure" busy={busy} close={close}>
      <div className="p-5 space-y-4">
        <p>
          Copy failed checks from attempt {source.attempt}, grade v
          {source.grade}. The new test starts on the demo target. Creating a
          draft won’t save or run it.
        </p>
        <label className="flex gap-3 items-start">
          <input
            type="checkbox"
            className="checkbox checkbox-primary checkbox-sm"
            disabled={busy}
            checked={include}
            onChange={(e) => setInclude(e.target.checked)}
          />
          Include recorded caller text
        </label>
        <p className="muted">
          Saved checks and caller text may contain private data. Replace it with
          fictional details before saving to the project. Voice clips, agent
          replies and tool results stay out of the draft.
        </p>
        {error && <p role="alert">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button className="btn" disabled={busy} onClick={close}>
            Cancel
          </button>
          {stage && (
            <button
              className="btn"
              disabled={busy}
              onClick={() => stage(source)}
            >
              Stage dataset case
            </button>
          )}
          <button className="btn btn-primary" disabled={busy} onClick={start}>
            Create draft
          </button>
        </div>
      </div>
    </Modal>
  );
}

const narrow = window.matchMedia("(max-width: 48.75rem)");

function WorkspaceNavigation({
  open,
  close,
  children,
}: {
  open: boolean;
  close: () => void;
  children: React.ReactNode;
}) {
  const nav = (
    <nav id="workspace-nav" aria-label="Workspace" className="sidebar">
      {children}
    </nav>
  );
  if (!open) return nav;
  return (
    <Modal title="Workspace navigation" close={close}>
      {nav}
    </Modal>
  );
}

// Keep only the lookup key across reloads. Launch details can include private
// change references and must stay in memory.
type PendingLaunch = {
  key: string;
  description?: string;
  body?: object;
  full?: boolean;
};

function setupChangedSince(previous: Project, next: Project) {
  return (
    previous.revision !== next.revision ||
    previous.integration_revision !== next.integration_revision
  );
}

type ReviewHistory = Investigation | LaunchInvestigation;

function DecisionPrefix({
  prefix,
}: {
  prefix: NonNullable<Scenario["decision_prefix"]>;
}) {
  return (
    <details className="cardline p-3 mt-3 wrap-anywhere">
      <summary>Decision context · {prefix.length} recorded messages</summary>
      <ol className="space-y-2 mt-2">
        {prefix.map((message, i) => (
          <li key={i}>
            <strong className="capitalize">{message.role}</strong> ·{" "}
            {message.text}
          </li>
        ))}
      </ol>
    </details>
  );
}

function App() {
  const [theme, setTheme] = useState(localStorage.theme ?? "System");
  const [home, setHome] = useState(localStorage.home ?? "Scenarios");
  const [project, setProject] = useState<Project>();
  const [reviewed, review] = useState<Project>();
  const [pending, setPending] = useState<PendingLaunch | undefined>(() => {
    const key = sessionStorage.getItem("pendingLaunch");
    return key ? { key } : undefined;
  });
  const [history, list] = useState<Summary[]>([]);
  const [starting, setStarting] = useState(false);
  const [acceptedIds, accept] = useState<string[]>([]);
  const [editAttempts, focusAttempts] = useState(false);
  const [selected, pick] = useState<string>(
    () => window.history.state?.scenario ?? "",
  );
  const [link, setLink] = useState(readEvidence);
  const [id, open] = useState(link.id);
  const pendingEvent = useRef(link.event);
  const investigations = useRef(new Map<string, ReviewHistory>());
  const [restore, setRestore] = useState<ReviewHistory>();
  const [run, view] = useState<Run>();
  // A stream event can finish the run before history refreshes.
  function display(snapshot?: Run, rows?: Summary[]) {
    view(snapshot);
    if (snapshot) {
      const { id, execution, verdict, grading_error, busy } = snapshot;
      // Poll summaries own the latest assignment. Only patch it between polls.
      const triage = rows ? undefined : snapshot.triage?.at(-1);
      list((previous) =>
        (rows ?? previous).map((row) =>
          row.id === id
            ? {
                ...row,
                busy,
                execution,
                verdict,
                grading_error,
                owner: triage?.owner ?? row.owner,
                disposition: triage?.disposition ?? row.disposition,
              }
            : row,
        ),
      );
    } else if (rows) list(rows);
  }
  const [target, choose] = useState("");
  const [suiteTarget, chooseSuiteTarget] = useState("");
  const [speech, setSpeech] = useState<SpeechChoices>({});
  const [suiteSpeech, setSuiteSpeech] = useState<SpeechChoices>({});
  const [suiteRevision, setSuiteRevision] = useState<{
    definition: string;
    integrations: string;
  }>();
  const [change, ref] = useState("");
  const versionForm = useRef<HTMLFormElement>(null);
  const suiteVersionForm = useRef<HTMLFormElement>(null);
  const [filter, search] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const focusDestination = useRef<"task" | "search" | "opening" | null>(null);
  const [dialog, modal] = useState("");
  const [showActions, setShowActions] = useState(
    localStorage.runActions === "true",
  );
  // Returning to a comparison renders its dialog inside this disclosure.
  if (dialog === "comparison" && !showActions) setShowActions(true);
  const [stagedFailures, setStagedFailures] = useState<StagedFailure[]>([]);
  const [template, setTemplate] = useState<{
    draft: Scenario;
    generation: number;
    hash: string;
    state: unknown;
  }>();
  const [error, fail] = useState("");
  const [refreshError, refreshFailed] = useState("");
  const [confirmStop, confirm] = useState<"cancel" | "end">();
  const [capturing, capture] = useState(false);
  const [clipVersion, resetClip] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const scrollback = useRef<HTMLDivElement>(null);
  const audioPlayer = useRef<HTMLAudioElement>(null);
  const [failedRecording, setFailedRecording] = useState("");
  const [seekStatus, setSeekStatus] = useState({ url: "", text: "" });
  const attachAudioPlayer = useCallback((player: HTMLAudioElement | null) => {
    audioPlayer.current = player;
    if (player) setSeekStatus({ url: "", text: "" });
  }, []);

  const composer = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const focusReply = useRef(false);
  const [reading, readEarlier] = useState(false);
  const [message, write] = useState({ text: "" });
  const [loading, lock] = useState(false);
  const [refreshingTargets, setRefreshingTargets] = useState(false);
  const [targetStatus, setTargetStatus] = useState("");
  const attemptedCatalogs = useRef(new Set<string>());
  const [chosenAttempt, selectAttempt] = useState(
    link.attempt ? link.attempt - 1 : undefined,
  );
  const [edition, selectEdition] = useState(link.grade ? link.grade - 1 : -1);
  const [judgments, setJudgments] = useState<
    Record<string, Judgment | undefined>
  >({});
  const [references, setReferences] = useState<
    Record<string, ReferenceDraft | undefined>
  >({});
  const [triaging, setTriaging] = useState(false);
  const [selectedCheck, inspect] = useState<number>();
  const [baseline, compare] = useState<{ diff: Comparison; previous: Run }>();
  const [mode, modeSet] = useState("Scripted");
  const [follow, setFollow] = useState<boolean | "paused">(false);
  const editing =
    loading ||
    capturing ||
    !!message.text ||
    triaging ||
    Object.values(judgments).some(Boolean) ||
    Object.values(references).some(Boolean);
  function resumeFollow() {
    setFollow(true);
    if (history.length) show(history[0].id);
  }
  const advance = useEffectEvent((next: string, latest?: number) => {
    if (follow !== true || next === id) return;
    if (
      editing ||
      (edition >= 0 && edition + 1 !== latest) ||
      reading ||
      document.querySelector(
        "dialog[open]:not(:has(> .sidebar)), main [aria-busy=true]",
      )
    )
      setFollow("paused");
    else show(next);
  });
  const first = useRef(!link.id);
  const serial = useRef(0);
  const runUpdates = useRef(0);
  const projectRequests = useRef(0);
  const appliedProject = useRef(0);
  const navigation = useRef(0);
  // A draft belongs to one evidence view, even between grades of the same run.
  const draftView = useRef(0);
  function closeNavigation() {
    modal((current) => (current === "navigation" ? "" : current));
  }
  useEffect(() => {
    narrow.addEventListener("change", closeNavigation);
    return () => narrow.removeEventListener("change", closeNavigation);
  }, []);
  function update(next: Project, ticket = ++projectRequests.current) {
    if (ticket <= appliedProject.current) return;
    appliedProject.current = ticket;
    setProject(next);
    // Keep discovered target names current until a setup change needs review.
    review((previous) =>
      previous && setupChangedSince(previous, next) ? previous : next,
    );
  }
  async function refreshProject(settings = false) {
    const ticket = ++projectRequests.current;
    update(
      await api<Project>(settings ? "project?settings=true" : "project"),
      ticket,
    );
  }
  function savedJudgment(key: string, version: number) {
    // A manual save adds exactly one grade and changes only the submitted check.
    setJudgments((existing) => {
      const next = { ...existing };
      delete next[key];
      for (const [k, v] of Object.entries(next))
        if (v?.grade === version) next[k] = { ...v, grade: version + 1 };
      return next;
    });
  }
  function reset() {
    compare(undefined);
    write({ text: "" });
    focusReply.current = false;
    confirm(undefined);
    readEarlier(false);
  }
  function show(
    value: string,
    scenarioId = "",
    destination?: ReturnType<typeof readEvidence>,
    returnTo?: string,
  ) {
    if (
      returnTo ||
      (!destination &&
        (location.hash.slice(1) !== value ||
          (!value && (window.history.state?.scenario ?? "") !== scenarioId)))
    )
      window.history.pushState(
        value ? (returnTo ? { returnTo } : null) : { scenario: scenarioId },
        "",
        destination?.grade
          ? evidenceHash(value, destination.grade, destination.attempt ?? 1)
          : value
            ? "#" + value
            : location.pathname,
      );
    draftView.current++;
    if (value !== id || (!value && scenarioId !== selected)) {
      navigation.current++;
      open(value);
      setJudgments({});
      setReferences({});
      accept([]);
      view(undefined);
    }
    if (value !== id || !destination) reset();
    setLink(destination ?? { id: value });
    pendingEvent.current = destination?.event;
    selectAttempt(destination?.attempt ? destination.attempt - 1 : undefined);
    selectEdition(destination?.grade ? destination.grade - 1 : -1);
    inspect(undefined);
    fail("");
    if (narrow.matches) window.scrollTo(0, 0);
  }
  function scenario(value: string) {
    show("", value);
    closeNavigation();
    pick(value);
    choose("");
    setSpeech({});
    modeSet("Scripted");
    setFollow(false);
  }
  useEffect(() => {
    const media = matchMedia("(prefers-color-scheme: dark)");
    function sync() {
      document.documentElement.dataset.theme = (
        theme === "System" ? media.matches : theme === "Dark"
      )
        ? "night"
        : "day";
    }
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, [theme]);
  function skipNavigation() {
    if (dialog === "navigation") {
      focusDestination.current = "task";
      closeNavigation();
    } else (heading.current ?? document.getElementById("opening-run"))?.focus();
  }
  function backToSearch() {
    if (narrow.matches) {
      focusDestination.current = "search";
      modal("navigation");
    } else searchInput.current?.focus();
  }
  function selectRun(
    key: string,
    investigation?: ReviewHistory,
    destination?: ReturnType<typeof readEvidence>,
  ) {
    let returnTo;
    if (investigation) {
      returnTo = crypto.randomUUID();
      investigations.current.set(returnTo, investigation);
      window.history.replaceState(
        { ...window.history.state, investigation: returnTo },
        "",
      );
    }
    setRestore(undefined);
    focusDestination.current = "task";
    modal("");
    setFollow(false);
    show(key, "", destination, returnTo);
  }
  function openCuratedSource(source: FailureSource) {
    const hash = evidenceHash(source.run, source.grade, source.attempt);
    if (window.location.hash !== hash) window.history.pushState(null, "", hash);
    selectRun(source.run, undefined, readEvidence());
  }
  function stageFailure(saved: { grade: number; attempt: number }) {
    if (!run || run.execution !== "completed") return;
    const checks = run.grades[saved.grade - 1]?.attempts[
      saved.attempt - 1
    ]?.checks
      .filter((check) => check.outcome === "fail")
      .map((check) => check.name);
    if (!checks?.length) return;
    stageCase({ run: run.id, ...saved, checks });
  }
  function stageCase(source: StagedFailure["source"]) {
    const id = ("run" in source ? "failure-" : "case-") + crypto.randomUUID();
    setStagedFailures((current) =>
      current.some((row) => failureKey(row.source) === failureKey(source)) ||
      current.length >= 20
        ? current
        : [
            ...current,
            {
              source,
              selected: "run" in source ? source.checks : [],
              id,
              inputKey: "request",
              input: "",
              expectedKey: "reply",
              expected: "",
            },
          ],
    );
    modal("case-curation");
  }
  function selectScenario(key: string) {
    focusDestination.current = "task";
    scenario(key);
  }
  useLayoutEffect(() => {
    const destination = focusDestination.current;
    if (!destination) return;
    if (destination === "opening") {
      if (!heading.current) return;
      // Do not take focus back if the user moved away during the request.
      if (document.activeElement === document.body) heading.current.focus();
    } else if (destination === "search") searchInput.current?.focus();
    else if (!heading.current) {
      focusDestination.current = "opening";
      document.getElementById("opening-run")?.focus();
      return;
    } else heading.current.focus();
    // An unavailable run can still open on a later retry.
    focusDestination.current = id && !run ? "opening" : null;
  });
  const dirtyDraft = useRef<boolean | "saving">(false);
  const workspaceDraft = useRef<WorkspaceDraft>(null);
  const restoreHistory = useEffectEvent(() => {
    if (
      dialog === "draft" &&
      dirtyDraft.current &&
      !window.confirm(
        dirtyDraft.current === "saving"
          ? "Leave while saving? The save will continue. If it fails, your edits will be lost."
          : "Discard your unsaved draft and leave this run?",
      )
    ) {
      window.history.pushState(template?.state, "", template?.hash ?? "#" + id);
      return;
    }
    if (dialog === "failure" || dialog === "draft") {
      setTemplate(undefined);
      modal("");
    }
    const state = window.history.state;
    const investigation = investigations.current.get(state?.investigation);
    const resource = workspaceDraft.current;
    if (investigation && resource && !resource.canLeave()) {
      window.history.pushState(resource.state, "", resource.url);
      return;
    }
    setRestore(investigation);
    if (investigation) {
      modal(
        "comparison" in investigation
          ? "comparison"
          : investigation.inbox
            ? "review-inbox"
            : investigation.allRuns
              ? "history"
              : "changes",
      );
    } else if (
      dialog === "history" ||
      dialog === "changes" ||
      dialog === "comparison" ||
      dialog === "review-inbox"
    ) {
      modal("");
    }
    if (location.hash) {
      setFollow(false);
      const destination = readEvidence();
      show(destination.id, "", destination);
    } else {
      scenario(window.history.state?.scenario ?? "");
    }
  });
  // Listen before the first paint so an immediate navigation is not lost.
  useLayoutEffect(() => {
    const back = () => restoreHistory();
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  const [settingsKey, openKey] = useState<string>();
  const settingsOpen = dialog === "settings" || !!settingsKey;
  const resumePolling = useRef<() => void>(undefined);
  useEffect(() => {
    let checkSettings = settingsOpen;
    let active = true;
    let idleReads = 0;
    let timer: number | undefined;
    const generation = navigation.current;
    const poll = async () => {
      timer = undefined;
      const ticket = ++serial.current;
      const before = runUpdates.current;
      const projectTicket = ++projectRequests.current;
      try {
        const [p, rows, current] = await Promise.all([
          api<Project>(checkSettings ? "project?settings=true" : "project"),
          api<Summary[]>("runs"),
          id ? api<Run>("runs/" + encodeURIComponent(id)) : undefined,
        ]);
        if (
          !active ||
          ticket !== serial.current ||
          generation !== navigation.current
        )
          return;
        checkSettings = false;
        refreshFailed("");
        update(p, projectTicket);
        // Discard snapshots older than a stream event or a completed mutation.
        if (before === runUpdates.current) display(current, rows);
        else
          list((previous) => {
            const latest = previous.find((row) => row.id === id);
            return latest
              ? rows.map((row) => (row.id === id ? latest : row))
              : rows;
          });
        if (first.current) {
          first.current = false;
          if (!id && rows.length && home === "Latest run") show(rows[0].id);
          if (!id && home === "Follow runs") setFollow(true);
        }
        if (rows.length) advance(rows[0].id, current?.grades.length);
        const idle =
          current &&
          !current.busy &&
          !follow &&
          !settingsOpen &&
          before === runUpdates.current &&
          !rows.some((row) => row.busy);
        idleReads = idle ? idleReads + 1 : 0;
        timer = window.setTimeout(
          poll,
          current?.busy ? 1200 : idleReads >= 3 ? 12000 : 1800,
        );
      } catch (e) {
        if (active && generation === navigation.current) {
          refreshFailed((e as Error).message);
          timer = window.setTimeout(poll, 3500);
        }
      }
    };
    function resume() {
      if (document.hidden || timer === undefined) return;
      clearTimeout(timer);
      idleReads = 0;
      void poll();
    }
    // A rejudge can start while a completed run is on the slower timer.
    resumePolling.current = () => {
      if (idleReads >= 3) resume();
    };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    void poll();
    return () => {
      resumePolling.current = undefined;
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
      active = false;
      clearTimeout(timer);
    };
  }, [id, selected, follow, settingsOpen, theme, home]);
  async function refreshTargets(
    accounts: Project["accounts"],
    encrypted: boolean,
  ) {
    setRefreshingTargets(true);
    setTargetStatus("");
    try {
      const results = await Promise.allSettled(
        accounts.map(({ provider, name, revision }) =>
          api(
            "accounts/refresh",
            { provider, name, revision },
            "POST",
            !encrypted,
          ),
        ),
      );
      await refreshProject();
      const failed = accounts.filter(
        (_, i) => results[i].status === "rejected",
      );
      setTargetStatus(
        failed.length
          ? `Could not refresh ${failed.map((a) => `${a.provider} · ${a.name}`).join(", ")}. Check the account in Settings and retry.`
          : "Target list updated.",
      );
    } catch (e) {
      setTargetStatus((e as Error).message);
    } finally {
      setRefreshingTargets(false);
    }
  }
  const discoverTargets = useEffectEvent(refreshTargets);
  useEffect(() => {
    if (!project?.credentials_enabled || refreshingTargets) return;
    const accounts = project.accounts.filter((a) => {
      const key = `${a.provider}.${a.name}:${a.revision}`;
      if (
        a.overridden ||
        a.catalog_loaded !== false ||
        attemptedCatalogs.current.has(key)
      )
        return false;
      attemptedCatalogs.current.add(key);
      return true;
    });
    if (accounts.length) void discoverTargets(accounts, project.encrypted);
  }, [project, refreshingTargets]);
  async function action(fn: () => Promise<void>) {
    if (loading) return;
    const generation = navigation.current;
    lock(true);
    fail("");
    try {
      await fn();
    } catch (e) {
      if (generation === navigation.current) fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  useEffect(() => {
    if (!id || !run?.busy) return;
    resumePolling.current?.();
    const generation = navigation.current;
    const source = new EventSource(
      "/api/runs/" + encodeURIComponent(id) + "/events",
    );
    source.onmessage = (event) => {
      const snapshot = JSON.parse(event.data) as Run;
      if (generation === navigation.current && snapshot.id === id) {
        runUpdates.current++;
        display(snapshot);
      }
      if (!snapshot.busy) source.close();
    };
    return () => source.close();
  }, [id, run?.busy]);
  const finished = run && !run.busy && run.id === acceptedIds[0];
  useLayoutEffect(() => {
    if (finished && document.activeElement === document.body)
      heading.current?.focus({ preventScroll: true });
  }, [finished]);
  const evaluating =
    run?.busy && !["queued", "running", "waiting"].includes(run.execution);
  const interactive = run?.manual && run.busy;
  const eventCount = run?.attempts[0]?.events.length;
  function latest() {
    const thread = scrollback.current;
    if (thread) thread.scrollTop = thread.scrollHeight;
  }
  useLayoutEffect(() => {
    if (!run?.busy) confirm(undefined);
    if (!interactive) {
      focusReply.current = false;
      return;
    }
    if (!reading) latest();
    if (focusReply.current && !loading && input.current) {
      focusReply.current = false;
      if (reading || document.querySelector("dialog[open]")) return;
      const current = document.activeElement;
      if (current === document.body || composer.current?.contains(current)) {
        input.current.focus({ preventScroll: true });
        composer.current?.scrollIntoView({ block: "nearest" });
      }
    }
  }, [
    interactive,
    reading,
    eventCount,
    run?.partial_recognition?.text,
    run?.execution,
    run?.busy,
    loading,
    run?.live?.turn,
  ]);
  useLayoutEffect(() => {
    if (!run || !pendingEvent.current || document.querySelector("dialog[open]"))
      return;
    const event = pendingEvent.current;
    pendingEvent.current = undefined;
    const check = run.grades
      .at(edition)
      ?.attempts[chosenAttempt ?? 0]?.checks.findIndex((c) =>
        c.evidence.includes(event),
      );
    if (check !== undefined && check >= 0) inspect(check);
    jumpTo("event-" + event);
  }, [run, link, edition, chosenAttempt]);
  // Tabs and browser history need more than the product name.
  const subject = id
    ? run && run.scenario.name + " · Run " + id.slice(0, 8)
    : (
        project?.definition.scenarios.find((v) => v.id === selected) ??
        project?.definition.scenarios[0]
      )?.name;
  useEffect(() => {
    document.title = [subject, project?.checkout, "Agent Studio"]
      .filter(Boolean)
      .join(" · ");
  }, [subject, project?.checkout]);
  const unavailableRun = id && !run && refreshError && (
    <div className="p-6 space-y-3">
      <h1 ref={heading} tabIndex={-1}>
        Run unavailable
      </h1>
      <p role="alert">
        {refreshError === "Unknown run"
          ? "This run is unavailable in this workspace. Check the link and the workspace that created it."
          : "Could not open this run. Retrying… " + refreshError}
      </p>
      <button className="btn" onClick={() => show("")}>
        Open project
      </button>
    </div>
  );
  if (!project)
    return (
      unavailableRun || (
        <div className="p-8" role="status">
          {refreshError
            ? "Could not open workspace. Retrying… " + refreshError
            : "Opening workspace…"}
        </div>
      )
    );
  const p = project;
  const providerAccounts = p.credentials_enabled
    ? p.accounts.filter((a) => !a.overridden)
    : [];
  const scenarios = p.definition.scenarios.map((v) => ({
    ...v,
    ...p.resolved_callers?.[v.id],
    turns:
      typeof v.turns === "string" ? p.definition.fixtures[v.turns] : v.turns,
    checks:
      typeof v.checks === "string" ? p.definition.rubrics[v.checks] : v.checks,
  }));
  const s =
    run?.scenario ??
    scenarios.find((s) => s.id === selected) ??
    scenarios.at(0);
  const current = scenarios.find((v) => v.id === s?.id);
  const name = target || current?.target || s?.target || "";
  const adapter = Object.hasOwn(p.targets, name) ? p.targets[name] : undefined;
  const missingMocks = !mocksSupported(s?.mocks, adapter);
  const grade = run?.grades.at(edition);
  // A cancelled run can also need attention if hangup was never confirmed.
  const failedAttempt =
    run?.attempts.findIndex(
      (part) =>
        part.hangup_warning ||
        (run.execution === "error" && part.execution === "error"),
    ) ?? -1;
  const attempt = chosenAttempt ?? Math.max(0, failedAttempt);
  const otherIssue = failedAttempt >= 0 && attempt !== failedAttempt;
  const threshold = grade?.policy.threshold ?? s?.threshold ?? 1;
  const gradePart = grade?.attempts[attempt];
  const checks = gradePart?.checks ?? s?.checks ?? [];
  const failed = (c: object) => "outcome" in c && c.outcome === "fail";
  const failuresFirst = [...checks.entries()].sort(
    ([, a], [, b]) => Number(failed(b)) - Number(failed(a)),
  );
  const triage = run?.triage?.at(-1);
  const facts = s && (
    <div className="border-t border-base-300 mt-5 pt-4 space-y-2 muted">
      <p className="flex items-center gap-2">
        <Clock3 />
        {s.repeats ?? 1} attempt
        {(s.repeats ?? 1) > 1 ? "s" : ""} · {passRate(threshold)} required
      </p>
      {checks.some((c) => c.kind === "evaluator") && (
        <p>
          Evaluator ·{" "}
          {(grade ? grade.policy.evaluator : p.evaluator)?.model ||
            "Unavailable"}
        </p>
      )}
      {checks.some((c) => c.kind === "judge") && (
        <p>
          Judge ·{" "}
          {(grade ? grade.policy.judge : p.judge)?.model || "Unavailable"}
        </p>
      )}
      <p className="flex items-center gap-2">
        <GitBranch />
        Definition <code>{(run?.revision ?? p.revision).slice(0, 8)}</code>
      </p>
      {run?.case && (
        <p className="muted">
          Dataset {run.case.dataset} · revision{" "}
          <code>{run.case.revision.slice(0, 8)}</code> · case {run.case.id}
        </p>
      )}
    </div>
  );
  const events = run?.attempts[attempt]?.events ?? [];
  const part = run?.attempts[attempt];
  const callProvider = run?.target.startsWith("retell-voice.")
    ? "Retell"
    : "Vapi";
  const callDetails = callProvider === "Retell" ? part?.retell : part?.vapi;
  const recordingPath = "recordings/" + (attempt + 1);
  const recordingUrl = run ? "/api/runs/" + run.id + "/" + recordingPath : "";
  const recordingFailed = !!recordingUrl && failedRecording === recordingUrl;
  const chapters =
    part?.recording === "available" && !recordingFailed
      ? part.audio_chapters
      : undefined;
  const focus =
    selectedCheck !== undefined
      ? gradePart?.checks[selectedCheck]
      : gradePart?.checks.find((c) => c.outcome === "fail");
  const citedAudio = focus?.evidence.find(
    (event) => chapters?.[event] !== undefined,
  );
  function seekAudio(offset: number) {
    const player = audioPlayer.current;
    if (!player) return;
    if (player.error) {
      setFailedRecording(recordingUrl);
      return;
    }
    const seek = () => {
      if (player !== audioPlayer.current || !Number.isFinite(player.duration))
        return;
      player.currentTime = Math.min(offset / 1000, player.duration);
      setSeekStatus({
        url: recordingUrl,
        text: "Audio positioned at " + chapterTime(player.currentTime * 1000),
      });
    };
    if (player.readyState >= 1) seek();
    else player.addEventListener("loadedmetadata", seek, { once: true });
  }
  const pin = s && p.pins[s.id];
  const version = edition === -1 ? (run?.grades.length ?? 0) : edition + 1;
  const unavailable =
    run &&
    (link.invalid ||
      (link.grade !== undefined &&
        (!gradePart ||
          !part ||
          (link.event && !events.some((e) => e.id === link.event)))));
  const hash = evidenceHash(
    run?.id ?? id,
    version,
    attempt + 1,
    link.event ?? focus?.evidence[0],
  );
  function selectEvidence(grade: number, index: number, event?: number) {
    selectEdition(grade - 1);
    const hash = evidenceHash(id, grade, index + 1, event);
    window.history.replaceState(window.history.state, "", hash);
    setLink(readEvidence());
  }
  function changeAttempt(index: number) {
    selectAttempt(index);
    if (grade) selectEvidence(version, index);
    inspect(undefined);
  }
  const backTo = investigations.current.get(window.history.state?.returnTo);
  const calibration = run?.calibration?.[version - 1];
  const suggestion = history.find(
    (r) =>
      r.scenario === s?.id &&
      r.id !== id &&
      r.verdict === "pass" &&
      !r.grading_error &&
      !r.busy &&
      r.execution === "completed",
  );
  const suite = p.definition.suites[dialog.slice(6)];
  const setup = speechSetup(p, [adapter], speech, setSpeech, openKey);
  const members = suite?.map((k) => scenarios.find((s) => s.id === k)!) ?? [];
  const unavailableTargets = members.filter(
    (m) => !Object.hasOwn(p.targets, suiteTarget || m.target),
  );
  const incompatible = members.filter(
    (m) => !mocksSupported(m.mocks, p.targets[suiteTarget || m.target]),
  );
  const needsCallerVoice = members.filter(
    (m) =>
      m.interrupt && !p.targets[suiteTarget || m.target]?.speech?.tts?.length,
  );
  const unsupportedAcoustics = members.filter(
    (m) =>
      m.acoustics && !p.targets[suiteTarget || m.target]?.acoustic_fixtures,
  );
  const acousticIssue =
    s?.acoustics && (mode === "Interactive" || !adapter?.acoustic_fixtures);
  const needsDecisionTarget = members.filter(
    (m) =>
      m.decision_prefix && !p.targets[suiteTarget || m.target]?.decision_prefix,
  );
  const decisionIssue =
    s?.decision_prefix &&
    (mode === "Interactive" ||
      !adapter?.decision_prefix ||
      setup.values.record);
  const batch = speechSetup(
    p,
    members.map((s) => p.targets[suiteTarget || s.target]),
    suiteSpeech,
    setSuiteSpeech,
    openKey,
  );
  const suiteChanged =
    suiteRevision?.definition !== p.revision ||
    suiteRevision.integrations !== p.integration_revision;
  const attemptLimit = mode === "Interactive" && (s?.repeats ?? 1) !== 1;
  const missingCaller = mode === "Scripted" && !!s?.persona && !p.caller;
  const suiteCaller = !p.caller && members.some((m) => m.persona);
  const sipLimit = name === "livekit-sip" && (s?.repeats ?? 1) !== 1;
  const suiteSip = members.some(
    (m) =>
      (suiteTarget || m.target) === "livekit-sip" &&
      (members.length !== 1 || (m.repeats ?? 1) !== 1),
  );
  const setupChanged = reviewed && setupChangedSince(reviewed, p);

  function saved(next: Project, key: string) {
    update(next);
    if (!setupChanged && p.integration_revision === next.integration_revision)
      review(next);
    if (key !== current?.id) selectScenario(key);
    else if (!editAttempts) scenario(key);
  }

  function addExamples() {
    if (
      !p.split &&
      p.source.includes("#") &&
      !window.confirm(
        "Adding examples reformats studio.yaml and removes comments. Continue?",
      )
    )
      return;
    const generation = navigation.current;
    void action(async () => {
      const next = await api<Project>("project/examples", {
        revision: p.revision,
      });
      if (generation === navigation.current)
        saved(next, next.definition.scenarios[0].id);
    });
  }

  function clearLaunch() {
    sessionStorage.removeItem("pendingLaunch");
    setPending(undefined);
  }

  function resolveLaunch(attempt: PendingLaunch, check = false) {
    void action(async () => {
      const generation = navigation.current;
      sessionStorage.setItem("pendingLaunch", attempt.key);
      setStarting(!check);
      let ids: string[];
      try {
        const result =
          check || !attempt.body
            ? await api<{ ids: string[] }>(
                "launches/" + encodeURIComponent(attempt.key),
              )
            : await api<{ ids: string[] }>("runs", attempt.body);
        ids = result.ids;
        if (!ids?.length)
          throw Error(
            "No matching launch yet. Check again before starting another.",
          );
      } catch (e) {
        // A rejected retry cannot tell us whether the first attempt was accepted.
        if (
          (!pending || pending.full) &&
          e instanceof ApiError &&
          e.status === 422
        ) {
          if (e.reason === "queue_full") {
            sessionStorage.removeItem("pendingLaunch");
            setPending({ ...attempt, full: true });
            return;
          }
          clearLaunch();
          throw e;
        }
        setPending({ ...attempt, full: false });
        if (pending) throw e;
        return;
      } finally {
        setStarting(false);
      }
      clearLaunch();
      if (generation !== navigation.current) return;
      setFollow(false);
      show(ids[0]);
      accept(ids);
      choose("");
    });
  }

  function launch(selection: string, suite = false) {
    if (
      !s ||
      pending ||
      loading ||
      (suite
        ? suiteChanged ||
          suiteCaller ||
          suiteSip ||
          batch.missing ||
          unsupportedAcoustics.length > 0 ||
          needsDecisionTarget.length > 0
        : setupChanged ||
          attemptLimit ||
          sipLimit ||
          missingCaller ||
          acousticIssue ||
          decisionIssue ||
          setup.missing)
    )
      return;
    const form = (suite ? suiteVersionForm : versionForm).current;
    if (!form) return;
    if (!form.checkValidity()) {
      form.closest("details")!.open = true;
      form.reportValidity();
      return;
    }
    const version = new FormData(form);
    if (suite) modal("");
    const key = crypto.randomUUID();
    resolveLaunch({
      key,
      description: suite
        ? "Suite " +
          selection +
          " · " +
          (suiteTarget
            ? targetLabel(suiteTarget, p.targets)
            : "Scenario defaults")
        : s.name + " · " + targetLabel(name, p.targets) + " · " + mode,
      body: {
        selection,
        revision: p.revision,
        integration_revision: p.integration_revision,
        change,
        commit: version.get("commit") || null,
        edits: version.get("edits") || null,
        deployment: version.get("deployment") || null,
        target: suite ? suiteTarget || null : name,
        ...(suite ? batch : setup).values,
        manual: !suite && mode === "Interactive",
        key,
      },
    });
  }
  function request(
    path: string,
    data: unknown = {},
    accepted?: () => void,
    rejected?: () => void,
  ) {
    void action(async () => {
      const generation = navigation.current;
      try {
        await api("runs/" + id + "/" + path, data);
      } catch (error) {
        if (generation === navigation.current) rejected?.();
        throw error;
      }
      if (generation !== navigation.current) return;
      accepted?.();
      const before = runUpdates.current;
      const updated = await api<Run>("runs/" + id);
      if (generation !== navigation.current) return;
      if (path === "rejudge" || path === "manual-grade") {
        // A later grade cannot change the suite’s original launch results.
        if (acceptedIds.length === 1) accept([]);
        selectEdition(-1);
        window.history.replaceState(window.history.state, "", "#" + id);
        setLink({ id });
        inspect(undefined);
      }
      if (before === runUpdates.current) {
        runUpdates.current++;
        display(updated);
      }
      if (path.startsWith("pin")) update(await api<Project>("project"));
    });
  }
  const term = filter.trim().toUpperCase();
  const includes = (t?: string | null) => t?.toUpperCase().includes(term);
  const matches = scenarios.filter((a) => includes(a.name) || includes(a.id));
  const suites = Object.entries(p.definition.suites).filter(([key]) =>
    includes(key),
  );
  const recent = history.filter((r) =>
    [
      r.name,
      r.scenario,
      r.change,
      r.target,
      r.target_label,
      r.target_account,
      r.verdict,
      historyStatus(r),
      !r.busy && !r.grading_error ? r.execution : null,
      r.id,
      r.owner,
      r.disposition,
    ].some(includes),
  );
  const count = matches.length + suites.length + recent.length;
  const shown = term
    ? recent
    : recent.filter((r, i) => i < 10 || r.busy || r.id === id);
  return (
    <>
      <button className="skip" onClick={skipNavigation}>
        Skip to main
      </button>
      <header className="workspace-header flex items-center border-b border-base-300">
        <button
          className="btn btn-sm btn-ghost navigation-toggle"
          aria-label="Toggle navigation"
          aria-controls="workspace-nav"
          aria-haspopup="dialog"
          aria-expanded={dialog === "navigation"}
          onClick={() => modal("navigation")}
        >
          <PanelLeft />
        </button>
        <img src="/assets/switchback-teal.svg" width="32" height="32" alt="" />
        <strong className="workspace-title tracking-tight">Agent Studio</strong>
        <div className="ml-auto flex items-center gap-1">
          {p.checkout ? (
            <button
              className="btn btn-sm btn-ghost"
              aria-label="Workspaces"
              title={p.checkout}
              aria-haspopup="dialog"
              onClick={() => modal("workspaces")}
            >
              <FolderGit2 />
              <span className="max-sm:hidden truncate max-w-[26vw]">
                {p.checkout}
              </span>
              {refreshError === OFFLINE ? (
                <span className="text-error max-sm:sr-only">Disconnected</span>
              ) : (
                <span className="sr-only">Local workspace</span>
              )}
              <ChevronDown className="max-sm:hidden" />
            </button>
          ) : (
            <span className="muted hidden sm:flex items-center gap-2 mr-4">
              <span
                className={
                  "size-2 rounded-full " +
                  (refreshError === OFFLINE ? "bg-error" : "bg-success")
                }
              />
              {refreshError === OFFLINE ? "Disconnected" : "Local workspace"}
            </span>
          )}
          <a
            className="btn btn-ghost btn-sm"
            href="https://thefancyrobot.github.io/agent-studio/"
            target="_blank"
            rel="noreferrer"
            aria-label="Docs"
          >
            <BookOpen />
            <span className="max-sm:hidden">Docs</span>
          </a>
          <button
            aria-label="Settings"
            className="btn btn-sm btn-ghost"
            onClick={() => modal("settings")}
          >
            <Settings2 />
            <span className="max-sm:hidden">Settings</span>
          </button>
        </div>
      </header>
      <div className="layout">
        <WorkspaceNavigation
          open={dialog === "navigation"}
          close={closeNavigation}
        >
          <div className="space-y-2">
            <div className="input input-sm w-full workspace-search">
              <Search />
              <input
                ref={searchInput}
                value={filter}
                maxLength={200}
                onChange={(e) => search(e.target.value)}
                placeholder="Find a test or run…"
                aria-label="Search workspace"
                aria-describedby="search-scope"
              />
              <button className="skip" onClick={skipNavigation}>
                Skip results
              </button>
              {filter && (
                <button
                  className="size-7 grid place-items-center shrink-0"
                  aria-label="Clear search"
                  onClick={() => {
                    search("");
                    searchInput.current?.focus();
                  }}
                >
                  <X />
                </button>
              )}
            </div>
            <p id="search-scope" className={term ? "muted" : "sr-only"}>
              Scenarios, suites and the 100 most recent runs
            </p>
            {term && (
              <p role="status" className="font-medium">
                {count
                  ? count + (count === 1 ? " match" : " matches")
                  : "No matches"}
              </p>
            )}
            {term && (
              <button className="linkbtn" onClick={() => modal("history")}>
                <History /> Search all runs
              </button>
            )}
          </div>
          {(!term || matches.length > 0 || !scenarios.length) && (
            <div>
              <div className="flex flex-wrap items-center justify-between mb-2 px-2">
                <h2 className="kicker">Scenarios</h2>
                <button
                  className="btn btn-ghost btn-sm"
                  title="New scenario"
                  aria-label="New scenario"
                  onClick={() => modal("new")}
                >
                  <Plus />
                </button>
              </div>
              {!scenarios.length && id && (
                <button className="row" onClick={() => selectScenario("")}>
                  <FlaskConical />
                  Set up scenarios
                </button>
              )}
              {matches.map((a) => (
                <button
                  key={a.id}
                  className={"row " + (!id && a.id === s?.id ? "selected" : "")}
                  aria-current={!id && a.id === s?.id ? "page" : undefined}
                  onClick={() => selectScenario(a.id)}
                >
                  <FlaskConical />
                  {a.name}
                </button>
              ))}
            </div>
          )}
          {suites.length > 0 && (
            <div>
              <h2 className="kicker px-2 mb-1">Suites</h2>
              {suites.map(([k, v]) => (
                <button
                  className="row"
                  key={k}
                  onClick={() => {
                    chooseSuiteTarget("");
                    setSuiteSpeech({});
                    setSuiteRevision({
                      definition: p.revision,
                      integrations: p.integration_revision,
                    });
                    modal("suite:" + k);
                  }}
                >
                  <Layers />
                  {k}
                  <small className="ml-auto">{v.length}</small>
                </button>
              ))}
            </div>
          )}
          <button className="row" onClick={() => modal("changes")}>
            <GitBranch /> Changes
          </button>
          <button className="row" onClick={() => modal("case-plans")}>
            <Layers /> Datasets and test plans
          </button>
          <button className="row" onClick={() => modal("trace-files")}>
            <FileUp /> Import trace file
          </button>
          <div className="border-t border-base-300 pt-4">
            <div className="flex flex-wrap gap-y-1 items-center justify-between px-2 mb-2">
              <h2 className="kicker">Recent runs</h2>
              <label className="muted flex items-center gap-1">
                <input
                  className="toggle toggle-xs toggle-primary"
                  type="checkbox"
                  checked={follow === true}
                  disabled={follow === "paused" && editing}
                  onChange={(e) =>
                    follow === "paused"
                      ? resumeFollow()
                      : setFollow(e.target.checked)
                  }
                />
                Follow
              </label>
            </div>
            {!term && !history.length && (
              <p className="muted p-2">Your first run will appear here.</p>
            )}
            {term && !recent.length && (
              <p className="muted p-2">No recent runs match.</p>
            )}
            {shown.map((r) => (
              <button
                key={r.id}
                className={"row run-row " + (id === r.id ? "selected" : "")}
                aria-current={id === r.id ? "page" : undefined}
                title={[
                  r.name,
                  r.id,
                  new Date(r.started).toLocaleString(),
                  recordedTarget(r),
                  r.target,
                  r.change,
                  r.owner,
                  r.disposition,
                ]
                  .filter(Boolean)
                  .join(" · ")}
                onClick={() => selectRun(r.id)}
              >
                <div className="min-w-0 w-full">
                  <div className="flex gap-2 items-baseline justify-between">
                    <span className="truncate font-medium">{r.name}</span>
                    <span
                      className={
                        "meta shrink-0 font-medium capitalize " +
                        (r.grading_error
                          ? "inconclusive"
                          : r.execution === "error"
                            ? "error"
                            : r.verdict)
                      }
                    >
                      {historyStatus(r)}
                    </span>
                  </div>
                  <small className="block truncate">
                    <time dateTime={r.started}>{date(r.started)}</time>
                    {[
                      "",
                      recordedTarget(r),
                      r.change,
                      r.disposition,
                      r.disposition && (r.owner || "Unassigned"),
                    ]
                      .filter((v, i) => !i || v)
                      .join(" · ")}
                  </small>
                  <code className={term ? "meta" : "sr-only"}>
                    {r.id.slice(0, 8)}
                  </code>
                </div>
              </button>
            ))}
            {shown.length < recent.length && (
              <button className="row" onClick={() => modal("history")}>
                <History /> All runs
              </button>
            )}
          </div>
        </WorkspaceNavigation>
        <main className="flex flex-col min-w-0 min-h-0">
          <div
            role="status"
            aria-label="Run status"
            aria-atomic="true"
            className={
              starting && id ? "p-3 font-medium bg-primary/10" : "sr-only"
            }
          >
            {starting ? (
              "Starting…"
            ) : id && id === acceptedIds[0] ? (
              acceptedIds.length > 1 ? (
                <SuiteStatus key={id} id={id} />
              ) : !run || run.busy ? (
                "Run accepted."
              ) : (
                "Run finished. " + historyStatus(run)
              )
            ) : (
              ""
            )}
          </div>
          {follow === "paused" && (
            <div className="p-2 bg-info/10 flex items-center gap-2 flex-wrap">
              <span role="status">
                New run available. Follow paused.
                {editing && " Finish editing to resume."}
              </span>
              <button
                className="btn btn-sm"
                disabled={editing || !history.length}
                onClick={resumeFollow}
              >
                Resume Follow
              </button>
            </div>
          )}
          {pending && (
            <section className="p-3 space-y-2 wrap-anywhere bg-warning/10">
              <p role="alert">
                {pending.full ? (
                  "Run queue full. No test started. Wait for active runs to finish, then retry the same request."
                ) : (
                  <>
                    <strong>Launch unconfirmed.</strong> Your test may already
                    be running. Check its status before starting another.
                  </>
                )}
              </p>
              {pending.description && <p>{pending.description}</p>}
              <p className="muted">
                Request ID · <code>{pending.key}</code>
              </p>
              <div className="flex flex-wrap gap-2">
                {!pending.full && (
                  <button
                    className="btn btn-sm btn-primary"
                    disabled={loading}
                    onClick={() => resolveLaunch(pending, true)}
                  >
                    Check status
                  </button>
                )}
                {pending.body && (
                  <button
                    className="btn btn-sm"
                    disabled={loading}
                    onClick={() => resolveLaunch(pending)}
                  >
                    Retry same request
                  </button>
                )}
                <button
                  className="btn btn-sm btn-ghost"
                  disabled={loading}
                  onClick={() => {
                    if (
                      pending.full ||
                      window.confirm(
                        "Stop tracking this request? A new launch can repeat real actions. This will not cancel a running test.",
                      )
                    ) {
                      clearLaunch();
                      fail("");
                    }
                  }}
                >
                  Prepare new launch
                </button>
              </div>
            </section>
          )}
          {refreshError && !unavailableRun && (
            <div role="status" className="p-3 bg-warning/10 wrap-anywhere">
              Refresh failed. Results may be out of date. Retrying…{" "}
              {refreshError}
            </div>
          )}
          {error && (
            <div role="alert" className="p-3 bg-error/10 text-error">
              {error} <button onClick={() => fail("")}>Dismiss</button>
            </div>
          )}
          {id && !run ? (
            unavailableRun || (
              <h1
                tabIndex={-1}
                id="opening-run"
                className="p-6 text-base font-normal"
              >
                Opening run…
              </h1>
            )
          ) : unavailable ? (
            <section className="p-6 space-y-3">
              <h1 ref={heading} tabIndex={-1}>
                Evidence unavailable
              </h1>
              <p role="alert">
                This evidence is unavailable. Check the grade, attempt and event
                in the link.
              </p>
              <button className="btn" onClick={() => show(id)}>
                Open latest result
              </button>
            </section>
          ) : !s ? (
            <section className="pane flex-1">
              <div className="scenario-start max-w-lg mx-auto my-[clamp(1rem,12vh,9rem)]">
                <div>
                  <button className="skip" onClick={backToSearch}>
                    Back to search
                  </button>
                  <h1 ref={heading} tabIndex={-1}>
                    Create your first scenario
                  </h1>
                  <p className="mt-3 text-base text-pretty">
                    Choose an agent, write a message and set checks for the
                    reply.
                  </p>
                  <button
                    className="btn btn-primary min-h-11 mt-5"
                    disabled={loading}
                    onClick={() => modal("new")}
                  >
                    <Plus aria-hidden="true" /> Create scenario
                  </button>
                </div>
                <div className="mt-8 pt-6 border-t border-base-300">
                  <h2>Explore with examples</h2>
                  <p className="muted mt-2 text-pretty">
                    Add two booking scenarios and a suite for the built-in demo
                    agent. Nothing runs until you start a test.
                  </p>
                  <button
                    className="btn min-h-11 mt-4"
                    disabled={loading}
                    onClick={addExamples}
                  >
                    <Layers aria-hidden="true" /> Add example scenarios
                  </button>
                </div>
              </div>
            </section>
          ) : (
            <>
              <div className="px-5 lg:px-8 py-5 border-b border-base-300 flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0 wrap-anywhere">
                  <div className="muted flex flex-wrap items-center gap-2 mb-2">
                    {backTo && (
                      <button
                        className="linkbtn"
                        onClick={() => window.history.back()}
                      >
                        Back to{" "}
                        {"comparison" in backTo
                          ? "launch comparison"
                          : backTo.inbox
                            ? "Review inbox"
                            : backTo.allRuns
                              ? "All runs"
                              : "Changes"}
                      </button>
                    )}
                    {run ? <History /> : <FlaskConical />}
                    {run && (
                      <>
                        <button
                          className="linkbtn"
                          onClick={() => modal("history")}
                        >
                          Run history
                        </button>
                        <ChevronRight />
                      </>
                    )}
                    <span className="font-mono">
                      {run ? id.slice(0, 8) : s.id}
                    </span>
                    {run && gradePart && part && (
                      <Copy
                        key={hash}
                        label="Copy evidence link"
                        value={location.origin + location.pathname + hash}
                      />
                    )}
                  </div>
                  <button className="skip" onClick={backToSearch}>
                    Back to search
                  </button>
                  <h1 ref={heading} tabIndex={-1}>
                    {s.name}
                  </h1>
                  {run && !current && !run.case && (
                    <p className="muted mt-2">
                      This scenario is no longer in the project. Restore it to
                      rejudge or run again.
                    </p>
                  )}
                </div>
                <div className="flex gap-2 flex-wrap">
                  {run ? (
                    <>
                      {run.busy ? (
                        <button
                          className="btn enabled:text-error"
                          disabled={loading}
                          onClick={() => confirm("cancel")}
                        >
                          <Square />
                          Cancel run
                        </button>
                      ) : (
                        <>
                          <button
                            className="btn"
                            disabled={(!current && !run.case) || loading}
                            onClick={() => {
                              const recipients = [];
                              if (
                                p.evaluator &&
                                current?.checks.some(
                                  (c) => c.kind === "evaluator",
                                )
                              )
                                recipients.push(
                                  p.evaluator.model +
                                    " · " +
                                    p.evaluator.version,
                                );
                              if (
                                p.judge &&
                                current?.checks.some((c) => c.kind === "judge")
                              )
                                recipients.push(
                                  [
                                    p.judge.model,
                                    p.judge.host,
                                    p.judge.plugin,
                                    p.judge.version,
                                  ]
                                    .filter(Boolean)
                                    .join(" · "),
                                );
                              if (
                                recipients.length &&
                                !window.confirm(
                                  "Rejudge using current settings? Saved messages and tool data may be shared with " +
                                    recipients.join(" and ") +
                                    ". Requests may incur charges.",
                                )
                              )
                                return;
                              request("rejudge", {
                                revision: p.rejudge_revision,
                              });
                            }}
                          >
                            <RefreshCw />
                            Rejudge
                          </button>
                          {run.case ? (
                            <button
                              className="btn btn-primary"
                              onClick={() => modal("case-replay")}
                            >
                              Plan another test
                            </button>
                          ) : (
                            <button
                              className="btn btn-primary"
                              disabled={!current}
                              onClick={() => {
                                scenario(s.id);
                                choose(run.target);
                                setSpeech({
                                  tts: run.speech?.tts?.name,
                                  stt: run.speech?.stt?.name,
                                });
                                ref(run.change);
                                modeSet(
                                  run.manual ? "Interactive" : "Scripted",
                                );
                              }}
                            >
                              Set up rerun
                            </button>
                          )}
                        </>
                      )}
                    </>
                  ) : (
                    <>
                      <button className="btn" onClick={() => modal("edit")}>
                        <Pencil />
                        Edit
                      </button>
                      <button
                        className="btn btn-primary"
                        disabled={
                          loading ||
                          !!pending ||
                          setupChanged ||
                          !adapter ||
                          missingMocks ||
                          attemptLimit ||
                          sipLimit ||
                          missingCaller ||
                          !!acousticIssue ||
                          !!decisionIssue ||
                          setup.missing ||
                          !!(
                            s.interrupt &&
                            mode === "Scripted" &&
                            !adapter?.speech?.tts
                          )
                        }
                        onClick={() => launch(s.id)}
                      >
                        <Play />
                        {starting
                          ? "Starting…"
                          : mode === "Interactive"
                            ? "Start session"
                            : "Run test"}
                      </button>
                    </>
                  )}
                </div>
              </div>
              <div className="work">
                <section className="pane">
                  {!run ? (
                    <>
                      <div className="flex items-center justify-between gap-3 flex-wrap">
                        <h2>Test setup</h2>
                        <Seg
                          values={["Scripted", "Interactive"]}
                          current={mode}
                          choose={modeSet}
                        />
                      </div>
                      {(attemptLimit || sipLimit) && (
                        <p className="mt-3 text-warning" role="status">
                          {attemptLimit
                            ? "Interactive mode"
                            : "An active SIP call"}{" "}
                          requires one attempt. This scenario has {s.repeats}.{" "}
                          <button
                            className="link"
                            onClick={() => {
                              focusAttempts(true);
                              modal("edit");
                            }}
                          >
                            Edit attempts
                          </button>
                        </p>
                      )}
                      {missingCaller && (
                        <p className="mt-3 text-warning" role="status">
                          This persona needs a simulated caller. Configure
                          Simulated caller in Settings or choose Interactive.
                        </p>
                      )}
                      {setupChanged && (
                        <div className="mt-4 p-3 bg-warning/10 rounded-box space-y-2">
                          <p role="alert">
                            <strong>Test setup changed.</strong>{" "}
                            {reviewed.integration_revision !==
                              p.integration_revision &&
                              "Integrations changed. Check the current provider settings. "}
                            Review the destination and tools before running.
                          </p>
                          <p
                            role="group"
                            aria-label="Setup review"
                            className="wrap-anywhere"
                          >
                            Previous ·{" "}
                            {setupSummary(
                              reviewed,
                              selected,
                              target,
                              speech,
                              mode === "Interactive",
                            )}
                            <br />
                            Current ·{" "}
                            {setupSummary(
                              p,
                              selected,
                              target,
                              speech,
                              mode === "Interactive",
                            )}
                          </p>
                          <button
                            className="btn btn-sm"
                            disabled={!adapter}
                            onClick={() => review(p)}
                          >
                            Use updated setup
                          </button>
                        </div>
                      )}
                      <div className="flex gap-3 flex-wrap items-end mt-5">
                        <label className="field min-w-[min(100%,13rem)]">
                          Target
                          <select
                            className="select"
                            value={name}
                            onChange={(e) => {
                              const value = e.target.value;
                              choose(value);
                              setSpeech(keepSpeech(speech, [p.targets[value]]));
                            }}
                          >
                            {!adapter && (
                              <option value={name}>Unavailable · {name}</option>
                            )}
                            <TargetChoices
                              targets={p.targets}
                              selected={name}
                            />
                          </select>
                        </label>
                        {providerAccounts.length > 0 && (
                          <button
                            className="btn"
                            disabled={refreshingTargets}
                            onClick={() =>
                              void refreshTargets(providerAccounts, p.encrypted)
                            }
                          >
                            <RefreshCw />{" "}
                            {refreshingTargets
                              ? "Refreshing targets…"
                              : "Refresh targets"}
                          </button>
                        )}
                        <label className="field min-w-36">
                          Change reference
                          <input
                            className="input"
                            placeholder="Issue, PR or commit"
                            value={change}
                            onChange={(e) => ref(e.target.value)}
                          />
                        </label>
                      </div>
                      {adapter?.account && (
                        <p className="mt-2 wrap-anywhere">
                          {targetLabel(name, p.targets)}
                        </p>
                      )}
                      {targetStatus && (
                        <p className="muted mt-2" role="status">
                          {targetStatus}
                        </p>
                      )}
                      <VersionFields
                        key={JSON.stringify([
                          s.id,
                          name,
                          p.integration_revision,
                        ])}
                        ref={versionForm}
                      />
                      {(name === "websocket" || name === "deepgram") &&
                        adapter && (
                          <p className="muted mt-3">
                            {adapter.version}
                            {name === "deepgram" && (
                              <span className="block">
                                Each Deepgram Voice Agent session can incur
                                charges.
                              </span>
                            )}
                          </p>
                        )}
                      {setup.fields.some(Boolean) && (
                        <div className="grid gap-3 mt-3">{setup.fields}</div>
                      )}
                      <div className="muted flex items-center gap-2 mt-3">
                        <ShieldCheck />
                        {!adapter
                          ? "Target unavailable. Check server configuration."
                          : missingMocks
                            ? "Target cannot apply these mock responses. Choose a compatible target."
                            : s.mocks
                              ? "Mock responses · " +
                                Object.keys(s.mocks).join(", ")
                              : adapter.tools === "mock"
                                ? "Mock tools only"
                                : adapter.tools === "external"
                                  ? "External target · Tools may perform real actions"
                                  : "Tools disabled"}
                      </div>
                      <div className="mt-7 pt-5 border-t border-base-300 flex flex-wrap items-center justify-between">
                        <h2>
                          {mode === "Interactive"
                            ? "Interactive session"
                            : "Caller script"}
                        </h2>
                        <span className="muted flex gap-2 items-center">
                          <MessageSquareText />
                          {adapter?.speech?.stt
                            ? "Two-way audio"
                            : adapter?.mode === "audio"
                              ? "Spoken input"
                              : "Text"}
                        </span>
                      </div>
                      {s.acoustics &&
                        (acousticIssue ? (
                          <p role="alert" className="mt-3 text-error">
                            Acoustic conditions require a scripted local raw
                            WebSocket target.
                          </p>
                        ) : (
                          <p className="muted mt-3">
                            Caller audio · {s.acoustics.fixture} ·{" "}
                            {s.acoustics.version}
                            {s.acoustics.fixture === "noise" &&
                              " · seed " + s.acoustics.seed}
                          </p>
                        ))}
                      {decisionIssue && (
                        <p role="alert" className="mt-3 text-error">
                          Decision tests require a scripted text target with
                          mock prefix support.
                        </p>
                      )}
                      {s.decision_prefix && (
                        <DecisionPrefix prefix={s.decision_prefix} />
                      )}
                      {mode === "Interactive" ? (
                        <p className="muted mt-4">
                          {adapter?.speech?.tts
                            ? "Type a message or record up to 30 seconds per turn."
                            : "Send messages one at a time."}{" "}
                          Choose End and evaluate to grade the turns. Cancel run
                          stops the session and keeps saved transcript events.
                          {setup.values.record &&
                            " Cancelling discards the pending call recording."}
                          {s.interrupt &&
                            " Scripted interruptions are off in interactive mode."}
                        </p>
                      ) : (
                        <>
                          {s.interrupt && !adapter?.speech?.tts && (
                            <p role="alert" className="mt-3 text-error">
                              Select an audio target with caller synthesis for
                              this interruption or turn it off in Edit.
                            </p>
                          )}
                          <div className="thread">
                            {s.turns
                              .slice(
                                0,
                                s.caller_profile ? s.max_turns : undefined,
                              )
                              .map((v, i) => (
                                <div className="entry" key={i}>
                                  <span className="iconbox caller font-mono">
                                    {i + 1}
                                  </span>
                                  <div className="min-w-0">
                                    <div className="h-8 flex items-center font-semibold">
                                      Caller
                                    </div>
                                    <p>{v}</p>
                                    {s.interrupt?.turn === i + 1 && (
                                      <p className="mt-1 text-sm text-primary font-medium">
                                        Interrupt {s.interrupt.after_ms} ms
                                        after the agent starts speaking
                                      </p>
                                    )}
                                  </div>
                                </div>
                              ))}
                          </div>
                          {s.caller_profile && (
                            <p className="muted">
                              Caller profile {s.caller_profile} · revision{" "}
                              {s.caller_profile_revision?.slice(0, 8)} ·{" "}
                              {s.max_turns} total caller turns
                              {s.max_turns !== undefined &&
                                s.turns.length > s.max_turns &&
                                " · " +
                                  (s.turns.length - s.max_turns) +
                                  " scripted turns exceed this limit"}
                            </p>
                          )}
                          {s.persona &&
                            (!s.caller_profile ||
                              s.turns.length < (s.max_turns ?? 0)) && (
                              <p className="cardline p-3">
                                {s.caller_profile && (
                                  <>
                                    Caller profile {s.caller_profile} · revision{" "}
                                    {s.caller_profile_revision?.slice(0, 8)}{" "}
                                    ·{" "}
                                  </>
                                )}
                                Continue as {s.persona} ·{" "}
                                {p.caller?.model || "Configure a caller model"}
                              </p>
                            )}
                          {name === "demo" && s.id === "reschedule" && (
                            <div className="cardline p-4 flex gap-3 items-start mt-2">
                              <span className="iconbox">
                                <AudioLines />
                              </span>
                              <div>
                                <h3>Try a scheduling regression</h3>
                                <p className="mt-1 muted">
                                  Check which day the tool saves. Run the same
                                  script against <code>demo-fixed</code> to
                                  verify the correction.
                                </p>
                              </div>
                            </div>
                          )}
                        </>
                      )}
                    </>
                  ) : (
                    <>
                      <div className="flex flex-wrap gap-2 items-center">
                        {run.execution === "error" && (
                          <>
                            <span className="pill error">
                              <AlertTriangle aria-hidden="true" /> Execution
                              error
                            </span>
                            <small>
                              {evaluating ? "Evaluating…" : "Agent verdict"}
                            </small>
                          </>
                        )}
                        <Status v={grade?.verdict ?? run.verdict} />
                        {run.execution !== "error" && (
                          <small className="capitalize">
                            {run.execution}
                            {evaluating ? " · grading" : ""}
                          </small>
                        )}
                        <small className="ml-auto">{date(run.started)}</small>
                      </div>
                      {!run.manual && run.scenario.caller_profile && (
                        <details className="cardline p-3 mt-3 wrap-anywhere">
                          <summary>
                            Caller profile {run.scenario.caller_profile} ·
                            revision{" "}
                            {run.scenario.caller_profile_revision?.slice(0, 8)}{" "}
                            · {run.scenario.max_turns} total caller turns
                          </summary>
                          <p className="mt-2 whitespace-pre-line">
                            {run.scenario.persona}
                          </p>
                        </details>
                      )}
                      {run.scenario.acoustics && (
                        <p className="muted mt-3">
                          Caller audio · {run.scenario.acoustics.fixture} ·{" "}
                          {run.scenario.acoustics.version}
                          {run.scenario.acoustics.fixture === "noise" &&
                            " · seed " + run.scenario.acoustics.seed}
                        </p>
                      )}
                      {run.scenario.decision_prefix && (
                        <DecisionPrefix prefix={run.scenario.decision_prefix} />
                      )}
                      {run.sip_disconnected && (
                        <p role="status" className="mt-3">
                          The SIP participant left LiveKit.{" "}
                          {run.twilio_end_confirmed === true
                            ? "Twilio confirmed this call leg ended. Check Twilio for transfers and final charges."
                            : run.twilio_end_confirmed === false
                              ? "Twilio has not confirmed hangup. Check the call in Twilio now."
                              : "Check with the carrier that the call ended."}
                        </p>
                      )}
                      {(run.error || otherIssue) && (
                        <div
                          role="alert"
                          className="mt-3 rounded-box bg-error/10 p-3 text-error"
                        >
                          {otherIssue ? (
                            <button
                              className="link"
                              onClick={() => changeAttempt(failedAttempt)}
                            >
                              {run.attempts[failedAttempt].hangup_warning
                                ? "Check hangup"
                                : "View error"}{" "}
                              on attempt {failedAttempt + 1}
                            </button>
                          ) : run.error ===
                            "Unexpected Vapi transport. Check the Vapi dashboard." ? (
                            "Vapi created the call, but Studio rejected the audio connection details. This older run did not save the call ID. Check Vapi’s call logs for this time before retrying."
                          ) : (
                            run.error
                          )}
                        </div>
                      )}
                      <div className="muted flex items-center flex-wrap gap-2 mt-3">
                        <Bot />
                        {recordedTarget(run)} · {run.actor} · {run.mode} ·{" "}
                        {run.tool_policy} tools{" "}
                        {run.change && (
                          <>
                            <GitBranch />
                            {run.github_url ? (
                              <a
                                href={run.github_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="link wrap-anywhere"
                                aria-label={
                                  "Open on GitHub in a new tab · " + run.change
                                }
                              >
                                {run.change}
                              </a>
                            ) : (
                              <span className="wrap-anywhere">
                                {run.change}
                              </span>
                            )}
                          </>
                        )}
                      </div>
                      <AgentVersion value={run.provenance} />
                      {(run.target === "websocket" ||
                        run.target === "deepgram") && (
                        <p className="muted mt-2">{run.adapter}</p>
                      )}
                      {speechRoles.map((role) => {
                        const profile = run.speech?.[role];
                        return (
                          profile && (
                            <p className="muted mt-2" key={role}>
                              {speechLabels[role]} · {describeProfile(profile)}
                            </p>
                          )
                        );
                      })}
                      {run.grading_error && !run.busy && (
                        <p role="alert" className="text-error my-3">
                          {run.grading_error}
                        </p>
                      )}
                      {run.attempts.length > 1 && (
                        <select
                          className="select select-sm mt-3"
                          aria-label="Attempt"
                          value={attempt}
                          onChange={(e) => changeAttempt(+e.target.value)}
                        >
                          {run.attempts.map((a, i) => (
                            <option key={i} value={i}>
                              Attempt {i + 1} · {grade?.attempts[i]?.verdict}
                            </option>
                          ))}
                        </select>
                      )}
                      {!run.busy && !!part?.events.length && (
                        <div className="mt-3">
                          <TraceExport
                            key={run.id + ":" + attempt}
                            id={run.id}
                            attempt={attempt + 1}
                          />
                        </div>
                      )}
                      {part?.call_id && (
                        <div className="mt-3 text-sm wrap-anywhere">
                          <span className="muted">{callProvider} call ID </span>
                          <code className="select-all">{part.call_id}</code>
                          {part.deployment_check && (
                            <ObservedDeployment check={part.deployment_check} />
                          )}
                          {part.hangup_warning &&
                            part.hangup_warning !== run.error && (
                              <p role="alert" className="mt-2 text-error">
                                {part.hangup_warning}
                              </p>
                            )}
                          {!run.busy && (
                            <div className="flex flex-wrap gap-2 items-center mt-2">
                              <button
                                className="btn btn-sm"
                                disabled={loading}
                                onClick={() =>
                                  request(
                                    "attempts/" +
                                      (attempt + 1) +
                                      "/refresh-call",
                                  )
                                }
                              >
                                Refresh call details
                              </button>
                              <span className="muted">
                                Read only · No new call
                              </span>
                            </div>
                          )}
                          {!run.busy && callProvider === "Vapi" && (
                            <div className="flex flex-wrap gap-2 items-center mt-2">
                              <CallOutputs
                                key={run.id + ":" + attempt}
                                path={`runs/${run.id}/attempts/${attempt + 1}/call-outputs`}
                              />
                              <span className="muted">
                                May contain private data
                              </span>
                            </div>
                          )}
                          {callDetails && (
                            <section
                              aria-label={callProvider + " call details"}
                              className="cardline mt-3 p-3 space-y-2"
                            >
                              <div className="flex flex-wrap justify-between gap-2">
                                <strong>
                                  {callProvider} · {callDetails.status}
                                </strong>
                                <span className="font-mono">
                                  {callDetails.cost_usd == null
                                    ? "Cost unavailable"
                                    : "USD " + callDetails.cost_usd}
                                </span>
                              </div>
                              {callDetails.end_reason && (
                                <p>End reason · {callDetails.end_reason}</p>
                              )}
                              {run.target.startsWith("vapi-squad-") && (
                                <p>
                                  Assistant activity ·{" "}
                                  {callDetails.assistant_sequence
                                    ?.map((n) => "Assistant " + n)
                                    .join(" → ") ?? "Unavailable"}
                                </p>
                              )}
                              <p className="muted">
                                Checked{" "}
                                {new Date(callDetails.checked).toLocaleString()}{" "}
                                · Ungraded
                              </p>
                            </section>
                          )}
                        </div>
                      )}
                      {part?.greeting_unavailable && (
                        <p className="mt-2 muted">
                          Greeting received · Transcript unavailable
                        </p>
                      )}
                      {part?.greeting && (
                        <p className="mt-2">
                          <span className="muted">Greeting · Ungraded </span>
                          {part.greeting}
                        </p>
                      )}
                      {focus && (
                        <div className={"cardline p-4 mt-5 " + focus.outcome}>
                          <h2>{focus.name}</h2>
                          <p className="mt-1 text-base-content">
                            {focus.reason}
                          </p>
                          {citedAudio !== undefined && chapters && (
                            <button
                              className="linkbtn mt-2"
                              onClick={() => seekAudio(chapters[citedAudio])}
                            >
                              Seek to cited reply {citedAudio} ·{" "}
                              {chapterTime(chapters[citedAudio])}
                            </button>
                          )}
                        </div>
                      )}
                      {part?.recording === "available" && (
                        <Recording
                          key={run.id + recordingPath}
                          url={recordingUrl}
                          player={attachAudioPlayer}
                          chapters={chapters}
                          seek={seekAudio}
                          failed={recordingFailed}
                          onError={() => setFailedRecording(recordingUrl)}
                          disabled={loading || run.busy}
                          remove={() => request(recordingPath + "/delete")}
                        />
                      )}
                      {!recordingFailed &&
                        seekStatus.url === recordingUrl &&
                        part?.recording === "available" && (
                          <p role="status" className="muted">
                            {seekStatus.text}
                          </p>
                        )}
                      {part?.recording === "deleted" && (
                        <p className="muted mt-4">Call audio deleted.</p>
                      )}
                      {part?.recording === "missing" && (
                        <p className="muted mt-4">
                          Recording missing. Restore the original WAV in the
                          workspace’s .agent-studio folder to play it again.
                        </p>
                      )}
                      {part?.recording === "pending" && (
                        <p className="muted mt-4">
                          Recording both voices locally…
                        </p>
                      )}
                      {part?.recording === "unavailable" && (
                        <p className="muted mt-4">
                          {part.recording_error ??
                            "No recording saved for this attempt."}
                        </p>
                      )}
                      {part && run.mode !== "text" && (
                        <VoiceTiming
                          attempt={part}
                          jump={(event) => jumpTo("event-" + event)}
                        />
                      )}
                      <h2 className="mt-6">Transcript</h2>
                      {attempt === failedAttempt && !events.length && (
                        <p className="muted mt-2">
                          No conversation was captured for this attempt. There
                          is no reply to evaluate.
                        </p>
                      )}
                      <div
                        ref={scrollback}
                        className={
                          interactive
                            ? "max-h-[42dvh] overflow-y-auto"
                            : undefined
                        }
                        role={interactive ? "region" : undefined}
                        aria-label={interactive ? "Conversation" : undefined}
                        tabIndex={interactive ? 0 : undefined}
                        onScroll={(e) => {
                          const el = e.currentTarget;
                          readEarlier(
                            el.scrollHeight - el.scrollTop - el.clientHeight >
                              16,
                          );
                        }}
                      >
                        <div className="thread">
                          {events.map((e) => (
                            <Entry
                              key={e.id}
                              item={e}
                              active={!!focus?.evidence.includes(e.id)}
                              audioOffset={chapters?.[e.id]}
                              seekAudio={seekAudio}
                              fromCheck={
                                focus?.evidence[0] === e.id
                                  ? selectedCheck
                                  : undefined
                              }
                            />
                          ))}
                          {run.partial_recognition?.attempt === attempt + 1 && (
                            <Entry
                              item={{
                                kind: "recognition",
                                ...run.partial_recognition,
                              }}
                              active={false}
                            />
                          )}
                        </div>
                      </div>
                      {!run.busy && message.text && (
                        <div className="space-y-2 mt-3">
                          <p>
                            The session ended before you sent this message. Copy
                            it before leaving this run.
                          </p>
                          <input
                            className="input w-full"
                            aria-label="Unsent message"
                            readOnly
                            value={message.text}
                            onFocus={(e) => e.target.select()}
                          />
                          <button
                            className="btn btn-sm"
                            onClick={() => write({ text: "" })}
                          >
                            Discard unsent message
                          </button>
                        </div>
                      )}
                      {run.busy && (
                        <div
                          ref={composer}
                          className={
                            interactive
                              ? "sticky bottom-0 bg-base-100 py-2 z-10"
                              : undefined
                          }
                        >
                          {interactive && reading && (
                            <button
                              className="link mb-2"
                              onClick={() => {
                                focusReply.current = true;
                                readEarlier(false);
                              }}
                            >
                              Jump to latest reply
                            </button>
                          )}

                          {run.execution === "waiting" || run.live ? (
                            <form
                              className="flex gap-2 flex-wrap"
                              onSubmit={(e) => {
                                e.preventDefault();
                                if (run.live || loading || !message.text.trim())
                                  return;
                                // An edited draft can also be empty.
                                const blank = { text: "" };
                                readEarlier(false);
                                focusReply.current = true;
                                write(blank);
                                request("turn", message, undefined, () =>
                                  write((draft) =>
                                    draft === blank ? message : draft,
                                  ),
                                );
                              }}
                            >
                              <VoiceTurn
                                key={run.id + clipVersion}
                                onCapture={capture}
                                run={run}
                                loading={loading}
                                send={(pcm, accepted) =>
                                  request(
                                    "audio-turn",
                                    {
                                      turn: run.audio_turn ?? run.live?.turn,
                                      window: run.live?.window,
                                      pcm,
                                    },
                                    accepted,
                                  )
                                }
                              >
                                <input
                                  className="input flex-1 min-w-40"
                                  ref={input}
                                  placeholder="Message the agent…"
                                  aria-label="Caller message"
                                  value={message.text}
                                  onChange={(e) =>
                                    write({ text: e.target.value })
                                  }
                                />
                                <button
                                  className="btn btn-primary"
                                  disabled={!message.text.trim() || loading}
                                >
                                  <Send />
                                  Send
                                </button>
                                <button
                                  className="btn"
                                  type="button"
                                  disabled={loading}
                                  onClick={() =>
                                    message.text
                                      ? confirm("end")
                                      : request("turn", { text: null })
                                  }
                                >
                                  End and evaluate
                                </button>
                              </VoiceTurn>
                            </form>
                          ) : (
                            <p className="muted">
                              {evaluating ? "Evaluating…" : "Working…"}
                            </p>
                          )}
                        </div>
                      )}
                    </>
                  )}
                </section>
                <aside className="inspector">
                  <div className="flex flex-wrap gap-2 items-center mb-4">
                    <ClipboardCheck />
                    <h2>Evaluation</h2>
                    <small className="ml-auto">
                      {checks.length} check{checks.length === 1 ? "" : "s"}
                    </small>
                  </div>
                  {run && grade && (
                    <p className="muted mb-2">
                      v{version} ·{" "}
                      {version === run.grades.length
                        ? "Latest grade"
                        : "Historical grade"}
                    </p>
                  )}
                  {run && run.grades.length > 1 && (
                    <select
                      aria-label="Grading version"
                      className="select select-sm w-full mb-3"
                      value={edition === -1 ? run.grades.length - 1 : edition}
                      onChange={(e) => {
                        selectEvidence(+e.target.value + 1, attempt);
                        inspect(undefined);
                      }}
                    >
                      {run.grades.map((g, i) => (
                        <option key={i} value={i}>
                          v{i + 1} · {g.verdict} · {g.revision.slice(0, 7)}
                        </option>
                      ))}
                    </select>
                  )}
                  {!!calibration?.total && (
                    <p role="status" className="mb-3 text-sm">
                      {calibration.compared
                        ? `Judge agreement · ${calibration.matched} of ${calibration.compared} compared`
                        : calibration.labeled
                          ? "No cited judgment to compare"
                          : "Compare with a reference outcome"}
                      <span className="muted block">
                        {calibration.labeled} of {calibration.total} labeled
                        across all attempts
                      </span>
                    </p>
                  )}
                  <div className="space-y-3">
                    {failuresFirst.map(([i, c]) => {
                      const r = "outcome" in c ? (c as Result) : undefined;
                      const key = JSON.stringify([attempt, c.name]);
                      const refKey = version + key;
                      const reference =
                        c.kind === "judge" &&
                        calibration?.rows.find(
                          (row) =>
                            row.attempt === attempt + 1 && row.check === c.name,
                        );
                      return (
                        <div key={i}>
                          <button
                            id={"check-" + i}
                            disabled={!r}
                            className={
                              "cardline text-left p-3.5 w-full disabled:cursor-default enabled:hover:border-primary " +
                              (r && focus === r ? "border-primary!" : "")
                            }
                            onClick={() => {
                              inspect(i);
                              if (r)
                                selectEvidence(version, attempt, r.evidence[0]);
                              if (r?.evidence.length)
                                jumpTo("event-" + r.evidence[0]);
                            }}
                          >
                            <div className="flex flex-wrap gap-2 items-center mb-2">
                              {r ? (
                                <Status v={r.outcome} />
                              ) : (
                                <span className="kicker">
                                  {checkKinds[c.kind] ?? c.kind}
                                </span>
                              )}
                              <small className="ml-auto">
                                {c.critical
                                  ? "Critical"
                                  : c.required === false
                                    ? "Optional"
                                    : "Required"}
                              </small>
                            </div>
                            <h3>{c.name}</h3>
                            <div className="muted mt-1">
                              {r ? (
                                r.reason
                              ) : (
                                <>
                                  {c.turn ? "Turn " + c.turn + " · " : ""}
                                  {c.kind === "forbidden_tool" ? (
                                    <>Must not call {c.tool}</>
                                  ) : (
                                    <>
                                      {c.tool
                                        ? c.tool +
                                          (c.field ? "." + c.field + " = " : "")
                                        : ""}
                                      {c.kind !== "tool" && c.expect}
                                      {c.kind === "latency" ? " ms" : ""}
                                    </>
                                  )}
                                </>
                              )}
                            </div>
                            {r?.manual_client && (
                              <span className="muted block text-sm">
                                Manual review · {r.manual_client}
                              </span>
                            )}
                            {r && r.evidence.length > 0 && (
                              <span className="linkbtn mt-2 text-xs">
                                Evidence{" "}
                                {r.evidence.map((n) => "#" + n).join(", ")}{" "}
                                <ChevronRight />
                              </span>
                            )}
                          </button>
                          {run &&
                            r?.kind === "manual" &&
                            ((version === run.grades.length &&
                              !run.grading_error) ||
                              judgments[key]?.grade === version) && (
                              <ManualReview
                                key={key}
                                version={run.grades.length}
                                draft={judgments[key]}
                                edit={(draft) => {
                                  if (draft && edition < 0)
                                    selectEvidence(
                                      version,
                                      attempt,
                                      link.event,
                                    );
                                  setJudgments({ ...judgments, [key]: draft });
                                }}
                                check={r}
                                events={events}
                                disabled={loading || run.busy}
                                interrupted={!!run.grading_error}
                                onSave={(outcome, reason, event) =>
                                  request(
                                    "manual-grade",
                                    {
                                      grade: version,
                                      attempt: attempt + 1,
                                      check: c.name,
                                      outcome,
                                      reason,
                                      event,
                                    },
                                    () => savedJudgment(key, version),
                                  )
                                }
                              />
                            )}
                          {reference && run && r && (
                            <ReferenceOutcome
                              key={refKey}
                              draft={references[refKey]}
                              edit={(draft) => {
                                if (draft && edition < 0)
                                  selectEvidence(version, attempt, link.event);
                                setReferences({
                                  ...references,
                                  [refKey]: draft,
                                });
                              }}
                              check={r}
                              previous={reference.expected}
                              disabled={loading || run.busy}
                              onSave={(expected) =>
                                request(
                                  "calibration",
                                  {
                                    grade: version,
                                    attempt: attempt + 1,
                                    check: c.name,
                                    expected,
                                    previous: reference.expected,
                                  },
                                  () =>
                                    setReferences((existing) => ({
                                      ...existing,
                                      [refKey]: undefined,
                                    })),
                                )
                              }
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {!checks.length && (
                    <p className="muted">
                      No checks configured. Runs will be unjudged.
                    </p>
                  )}
                  {run &&
                    !run.busy &&
                    gradePart?.checks.some((c) => c.outcome === "fail") && (
                      <button
                        className="linkbtn mt-3"
                        onClick={() => {
                          setFollow(false);
                          modal("failure");
                        }}
                      >
                        Create test from failure
                      </button>
                    )}
                  {run ? (
                    <details
                      className="border-t border-base-300 mt-5 pt-4"
                      open={showActions}
                      onToggle={(e) => {
                        // Mounting or restoring it open is not a choice.
                        if (e.currentTarget.open !== showActions)
                          localStorage.runActions = e.currentTarget.open;
                        setShowActions(e.currentTarget.open);
                      }}
                    >
                      <summary className="cursor-pointer font-semibold min-h-6">
                        Triage, reports and baseline
                        {triaging && (
                          <span className="text-warning block font-normal">
                            Unsaved triage note
                          </span>
                        )}
                        {triage && (
                          <span className="muted block font-normal capitalize">
                            {triage.disposition} ·{" "}
                            {triage.owner || "Unassigned"}
                          </span>
                        )}
                      </summary>
                      {run && (
                        <Triage
                          key={"triage-" + run.id}
                          onEditing={setTriaging}
                          run={run}
                          version={version}
                          loading={loading}
                          save={(entry, done) => request("triage", entry, done)}
                        />
                      )}
                      {run?.launch && (
                        <Verification
                          key={run.id}
                          id={run.id}
                          selection={run.launch.label ?? run.launch.selection}
                          multiple={run.launch.ids.length > 1}
                          comparing={dialog === "comparison"}
                          setComparing={(value) => {
                            setRestore(undefined);
                            if (value) setFollow(false);
                            else if (restore && "comparison" in restore) {
                              window.history.replaceState(
                                {
                                  ...window.history.state,
                                  investigation: undefined,
                                },
                                "",
                              );
                            }
                            modal(value ? "comparison" : "");
                          }}
                          restore={
                            restore && "comparison" in restore
                              ? restore
                              : undefined
                          }
                          restoreKey={
                            restore && "comparison" in restore
                              ? window.history.state?.investigation
                              : undefined
                          }
                          openOriginal={(member, graded, review) =>
                            selectRun(
                              member,
                              review,
                              graded
                                ? {
                                    id: member,
                                    grade: 1,
                                    attempt: 1,
                                    event: undefined,
                                    invalid: false,
                                  }
                                : undefined,
                            )
                          }
                          open={(member, version) => {
                            setFollow(false);
                            show(member);
                            selectEdition(version);
                          }}
                        />
                      )}
                      {run && !run.busy && grade && (
                        <div className="mt-5 pt-4 border-t border-base-300 space-y-3">
                          <h3>Baseline</h3>
                          {pin?.id === id && pin.grade === version ? (
                            <p className="muted">This run is pinned.</p>
                          ) : (
                            <>
                              {(pin || suggestion) && (
                                <button
                                  className="linkbtn"
                                  onClick={() =>
                                    action(async () => {
                                      const generation = navigation.current;
                                      const diff = await api<Comparison>(
                                        "runs/" +
                                          id +
                                          "/compare?grade=" +
                                          version +
                                          (pin
                                            ? ""
                                            : "&baseline=" + suggestion?.id),
                                      );
                                      const previous = await api<Run>(
                                        "runs/" + diff.baseline,
                                      );
                                      if (generation === navigation.current)
                                        compare({ diff, previous });
                                    })
                                  }
                                >
                                  Compare with {pin ? "pinned" : "suggested"}{" "}
                                  run
                                </button>
                              )}
                              {baseline &&
                                baseline.diff.version === version && (
                                  <Baseline
                                    key={[
                                      baseline.previous.id,
                                      baseline.diff.baseline_version,
                                    ].join(":")}
                                    {...baseline}
                                    onCurrent={(event, check) => {
                                      selectEvidence(version, attempt, event);
                                      inspect(
                                        gradePart?.checks.findIndex(
                                          (c) => c.name === check,
                                        ),
                                      );
                                      jumpTo("event-" + event);
                                    }}
                                    run={run}
                                    attempt={attempt}
                                  />
                                )}
                              <button
                                className="btn btn-sm w-full"
                                onClick={() => request("pin?grade=" + version)}
                              >
                                <Pin />
                                Pin this run
                              </button>
                            </>
                          )}
                        </div>
                      )}
                      {facts}
                    </details>
                  ) : (
                    facts
                  )}
                </aside>
              </div>
            </>
          )}
        </main>
      </div>
      {dialog === "workspaces" && (
        <Workspaces close={() => modal("")} draftRef={workspaceDraft} />
      )}
      {(dialog === "case-plans" ||
        dialog === "case-replay" ||
        dialog === "case-curation") && (
        <CasePlans
          project={p}
          replay={
            dialog === "case-curation"
              ? "curate"
              : dialog === "case-replay"
                ? run?.case
                : undefined
          }
          staged={stagedFailures}
          stage={setStagedFailures}
          close={() => modal("")}
          openRun={(member) => selectRun(member)}
          openSource={openCuratedSource}
        />
      )}
      {(dialog === "changes" ||
        dialog === "history" ||
        dialog === "review-inbox") && (
        <Modal
          title={
            dialog === "review-inbox"
              ? "Review inbox"
              : dialog === "history"
                ? "All runs"
                : "Changes"
          }
          close={() => {
            modal("");
            setRestore(undefined);
            window.history.replaceState(
              { ...window.history.state, investigation: undefined },
              "",
            );
          }}
        >
          <Changes
            key={dialog + ":" + (window.history.state?.investigation ?? "")}
            restore={
              restore && !("comparison" in restore) ? restore : undefined
            }
            inbox={dialog === "review-inbox"}
            openInbox={
              dialog === "changes"
                ? () => {
                    setRestore(undefined);
                    window.history.replaceState(
                      { ...window.history.state, investigation: undefined },
                      "",
                    );
                    modal("review-inbox");
                  }
                : undefined
            }
            open={(id, investigation) =>
              selectRun(
                id,
                investigation,
                investigation.trendOriginal
                  ? {
                      id,
                      grade: 1,
                      attempt: 1,
                      event: undefined,
                      invalid: false,
                    }
                  : undefined,
              )
            }
            historySearch={dialog === "history" ? filter.trim() : undefined}
          />
        </Modal>
      )}
      {settingsOpen && (
        <Settings
          refreshSettings={() => refreshProject(true)}
          initialKey={settingsKey}
          key={p.unlock_mode}
          project={p}
          update={update}
          close={() => (settingsKey ? openKey(undefined) : modal(""))}
        >
          <section className="space-y-4">
            <h3>Appearance</h3>
            <Seg
              values={["System", "Light", "Dark"]}
              current={theme}
              choose={(v) => {
                localStorage.theme = v;
                setTheme(v);
              }}
            />
            <h3>Start on</h3>
            <Seg
              values={["Scenarios", "Latest run", "Follow runs"]}
              current={home}
              choose={(v) => {
                localStorage.home = v;
                setHome(v);
              }}
            />
            <p className="muted">
              Follow runs opens the newest session, including tests started by
              CLI or MCP.
            </p>
          </section>
        </Settings>
      )}
      {dialog === "failure" && run && (
        <FailureDraft
          key={run.id}
          grade={version}
          attempt={attempt + 1}
          close={() => modal("")}
          stage={
            run.execution === "completed" && stagedFailures.length < 20
              ? stageFailure
              : undefined
          }
          create={async (include, source) => {
            const generation = draftView.current;
            const draft = await api<Scenario>(
              "runs/" + run.id + "/failure-draft",
              { ...source, include_caller: include },
            );
            if (generation !== draftView.current) return;
            setTemplate({
              draft,
              generation,
              hash: location.hash,
              state: window.history.state,
            });
            modal("draft");
          }}
        />
      )}
      {dialog === "trace-files" && (
        <TraceFiles
          close={() => modal("")}
          stage={stagedFailures.length < 20 ? stageCase : undefined}
        />
      )}
      {confirmStop && run?.busy && (
        <Modal
          title={
            confirmStop === "cancel" ? "Cancel run?" : "Discard unsent text?"
          }
          close={() => confirm(undefined)}
        >
          <div className="p-5 space-y-4">
            {confirmStop === "cancel" ? (
              <p>
                {evaluating
                  ? "Stop the current evaluation without saving a new grade. Existing results stay in history."
                  : "Stop this run. Saved transcript events stay in history. Incomplete attempts can still be graded and may be inconclusive."}
              </p>
            ) : (
              <p>End this conversation and evaluate the turns you sent.</p>
            )}
            {confirmStop === "cancel" &&
              !evaluating &&
              run.target === "livekit-sip" && (
                <p>
                  {run.sip_hangup_on_cancel
                    ? "If connected, Studio will try to disconnect the verified SIP participant from LiveKit. Check with the carrier that the call ended."
                    : "The SIP call may stay active and incur charges. Check the carrier and end the call if needed."}
                </p>
              )}
            {confirmStop === "cancel" && !evaluating && run.record && (
              <p>
                Any pending recording will be discarded. Recordings from
                completed attempts stay in history.
              </p>
            )}
            {capturing && (
              <p>
                Any microphone capture stops. Unsent audio will be discarded.
              </p>
            )}
            {message.text && <p>Your unsent message will be discarded.</p>}
            <div className="flex justify-end flex-wrap gap-2">
              <button
                autoFocus
                className="btn"
                onClick={() => confirm(undefined)}
              >
                {confirmStop === "cancel" ? "Keep running" : "Keep editing"}
              </button>
              <button
                className="btn btn-error"
                disabled={loading}
                onClick={() => {
                  confirm(undefined);
                  const discard = () =>
                    write((draft) =>
                      draft === message ? { text: "" } : draft,
                    );
                  if (confirmStop === "cancel") {
                    if (capturing) resetClip((v) => v + 1);
                    request("cancel", {}, discard);
                  } else request("turn", { text: null }, discard);
                }}
              >
                {confirmStop === "cancel"
                  ? !evaluating && run.sip_hangup_on_cancel
                    ? "Cancel and hang up"
                    : "Confirm cancellation"
                  : "Discard and evaluate"}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {(dialog === "edit" || dialog === "new" || dialog === "draft") && (
        <Editor
          project={p}
          focusAttempts={editAttempts}
          dirtyDraft={dirtyDraft}
          scenario={dialog === "edit" ? s : undefined}
          template={dialog === "draft" ? template?.draft : undefined}
          close={() => {
            focusAttempts(false);
            setTemplate(undefined);
            modal("");
          }}
          saved={(v, key) => {
            if (
              dialog === "draft" &&
              template?.generation !== draftView.current
            )
              return;
            setTemplate(undefined);
            saved(v, key);
            focusAttempts(false);
            modal("");
          }}
        />
      )}
      {dialog.startsWith("suite:") && (
        <Modal title={"Run suite · " + dialog.slice(6)} close={() => modal("")}>
          <div className="space-y-4 p-5">
            {pending && (
              <p role="alert">
                A previous launch is unconfirmed. Close this dialog to check its
                status.
              </p>
            )}
            {!suite && (
              <p role="alert">
                This suite was removed. Close this dialog to choose another.
              </p>
            )}
            {suite &&
              suiteChanged &&
              (suiteRevision?.definition === p.revision ? (
                <div className="space-y-2 p-3 bg-warning/10 rounded-box">
                  <p role="alert">
                    Integrations changed. Check each target, speech profile,
                    tool policy and version before running.
                  </p>
                  <button
                    className="btn btn-sm"
                    disabled={unavailableTargets.length > 0}
                    onClick={() =>
                      setSuiteRevision({
                        definition: p.revision,
                        integrations: p.integration_revision,
                      })
                    }
                  >
                    Use updated setup
                  </button>
                </div>
              ) : (
                <p role="alert">
                  The project changed. Reopen this suite and check the targets
                  and version before running.
                </p>
              ))}
            {suite && Object.keys(p.targets).length > 0 && (
              <label className="field">
                Target override
                <select
                  className="select"
                  value={suiteTarget}
                  onChange={(e) => {
                    const value = e.target.value;
                    chooseSuiteTarget(value);
                    setSuiteSpeech(
                      keepSpeech(
                        suiteSpeech,
                        members.map((a) => p.targets[value || a.target]),
                      ),
                    );
                  }}
                >
                  <option value="">Use scenario defaults</option>
                  {suiteTarget && !Object.hasOwn(p.targets, suiteTarget) && (
                    <option value={suiteTarget}>
                      Unavailable · {suiteTarget}
                    </option>
                  )}
                  <TargetChoices targets={p.targets} selected={suiteTarget} />
                </select>
              </label>
            )}
            {members.map((a) => {
              const key = suiteTarget || a.target;
              const adapter = p.targets[key];
              return (
                <p key={a.id}>
                  {a.name} · {targetLabel(key, p.targets)} ·{" "}
                  {adapter
                    ? a.mocks
                      ? "mock tools"
                      : adapter.tools + " tools"
                    : "Target unavailable"}
                  {speechRoles.map((role) => {
                    const fallback = adapter?.speech?.[role]?.[0];
                    return (
                      fallback &&
                      !batch.values[role] && (
                        <span className="block muted" key={role}>
                          {speechLabels[role]} · {describeProfile(fallback)}
                        </span>
                      )
                    );
                  })}
                </p>
              );
            })}
            {incompatible.length > 0 && (
              <p role="alert">
                Targets cannot apply mock responses for{" "}
                {incompatible.map((m) => m.name).join(", ")}.
              </p>
            )}
            {suiteCaller && (
              <p role="alert">
                Configure Simulated caller in Settings before running this suite
                with a persona.
              </p>
            )}
            {suiteSip && (
              <p role="alert">
                An active SIP call requires one scenario with one attempt.
              </p>
            )}
            {needsCallerVoice.length > 0 && (
              <p role="alert">
                Select an audio target with caller synthesis for{" "}
                {needsCallerVoice.map((m) => m.name).join(", ")}.
              </p>
            )}
            {unsupportedAcoustics.length > 0 && (
              <p role="alert">
                Select a local raw WebSocket target for{" "}
                {unsupportedAcoustics
                  .map((scenario) => scenario.name)
                  .join(", ")}
                .
              </p>
            )}
            {needsDecisionTarget.length > 0 && (
              <p role="alert">
                Select a mock prefix target for{" "}
                {needsDecisionTarget
                  .map((scenario) => scenario.name)
                  .join(", ")}
                .
              </p>
            )}
            {batch.fields}
            <p className="muted">External targets may perform real actions.</p>
            <label className="field">
              Change reference
              <input
                className="input"
                value={change}
                onChange={(e) => ref(e.target.value)}
              />
            </label>
            <VersionFields key={suiteTarget} ref={suiteVersionForm} />
            <button
              className="btn btn-primary"
              disabled={
                !suite ||
                suiteChanged ||
                !!pending ||
                loading ||
                batch.missing ||
                unavailableTargets.length > 0 ||
                incompatible.length > 0 ||
                suiteCaller ||
                suiteSip ||
                unsupportedAcoustics.length > 0 ||
                needsDecisionTarget.length > 0 ||
                needsCallerVoice.length > 0
              }
              onClick={() => launch(dialog.slice(6), true)}
            >
              Run suite
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
