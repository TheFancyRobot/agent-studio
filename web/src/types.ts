export const accountProviders: Record<string, string> = {
  vapi: "Vapi",
  retell: "Retell",
  elevenlabs: "ElevenLabs Agents",
  "openai-realtime": "OpenAI Realtime",
};

export type CallerProfile = {
  behavior: "correction" | "brevity" | "handoff";
  goal: string;
  max_turns: number;
};
export type Check = {
  name: string;
  kind: string;
  expect: string;
  turn?: number;
  tool?: string;
  field?: string;
  required?: boolean;
  critical?: boolean;
};
export type Acoustics = {
  fixture: "quiet" | "noise" | "narrowband";
  version: "pcm-v1";
  seed: number;
};
export type Scenario = {
  id: string;
  name: string;
  target: string;
  turns: string[];
  mocks?: Record<string, Record<string, unknown>>;
  interrupt?: { turn: number; after_ms: number };
  acoustics?: Acoustics;
  decision_prefix?: { role: "caller" | "agent"; text: string }[];
  checks: Check[];
  persona?: string;
  caller_profile?: string;
  caller_profile_revision?: string;
  max_turns?: number;
  repeats?: number;
  threshold?: number;
};
export type SpeechProfile = {
  name: string;
  provider: string;
  model: string;
  voice: string;
  launch_issue?: string;
};
export type SpeechRole = "tts" | "stt";
export type Project = {
  checkout?: string;
  split?: boolean;
  encrypted: boolean;
  credentials_enabled: boolean;
  keychain_prompt: boolean | null;
  unlock_mode: "file" | "passphrase" | "keyring" | "plaintext";
  managed_roles: string[];
  integration_revision: string;
  settings_issues: string[];
  speech_issue?: string | null;
  transcription_setup?: {
    port: number;
    action: "install" | "start" | "busy";
  }[];
  integrations: Record<
    string,
    {
      role: string;
      provider: string;
      model: string;
      voice: string;
      revision: string;
      has_key?: boolean;
    }
  >;
  inference_keys: Record<
    string,
    {
      provider?: string;
      model?: string;
      saved_provider?: string;
      active: boolean;
      revision: string;
    }
  >;
  accounts: {
    provider: string;
    name: string;
    revision: string;
    voice: boolean;
    targets: string[];
    checked: string;
    overridden: boolean;
    catalog_loaded?: boolean;
    catalog_count?: number;
    model?: string;
    output_voice?: string;
  }[];
  revision: string;
  source: string;
  rejudge_revision: string;
  resolved_callers?: Record<
    string,
    Pick<Scenario, "persona" | "max_turns" | "caller_profile_revision">
  >;
  definition: {
    project: string;
    fixtures: Record<string, string[]>;
    rubrics: Record<string, Check[]>;
    caller_profiles?: Record<string, CallerProfile>;
    scenarios: (Omit<Scenario, "turns" | "checks"> & {
      turns: string[] | string;
      checks: Check[] | string;
    })[];
    suites: Record<string, string[]>;
  };
  targets: Record<
    string,
    {
      version: string;
      tools: string;
      mock_tools: string[];
      acoustic_fixtures?: boolean;
      decision_prefix?: boolean;
      launch_issue?: string;
      mode: string;
      speech: Partial<Record<SpeechRole, SpeechProfile[]>>;
      account?: string;
      label?: string;
      kind?: "assistant" | "squad" | "agent" | "model";
      alias?: boolean;
    }
  >;
  evaluator?: { model: string; version: string } | null;
  judge?: { model: string; plugin?: string; version?: string; host?: string };
  caller?: { model: string; plugin?: string; version?: string; host?: string };
  pins: Record<string, { id: string; grade: number }>;
};
export type Summary = {
  actor: string;
  id: string;
  name: string;
  scenario: string;
  started: string;
  execution: string;
  verdict: string;
  change: string;
  target: string;
  target_label?: string | null;
  target_account?: string | null;
  mode?: string;
  busy: boolean;
  grading_error?: string | null;
  owner?: string | null;
  disposition?: string | null;
};
export type Item = {
  kind: string;
  text: string;
  name?: string;
  id: number;
  turn: number;
  latency_ms?: number;
  data?: Record<string, unknown>;
};
export type Result = Check & {
  manual_client?: string;
  outcome: string;
  evidence: number[];
  reason: string;
};
export type Grade = {
  revision: string;
  at: string;
  policy: {
    evaluator?: { model: string; version: string } | null;
    judge?: { model: string };
    threshold: number;
  };
  attempts: { checks: Result[]; verdict: string }[];
  verdict: string;
};
export type Percentiles = {
  count: number;
  p50: number | null;
  p95: number | null;
};

export type VoiceTimingSample = {
  definition: string;
  clock: string;
  caller_prepare_ms: number | null;
  caller_end_to_first_audio_ms: number | null;
  reply_packet_span_ms: number | null;
  reply_end_to_recognition_ms: number | null;
  recognition_ms: number;
};

export type DeploymentCheck = { observed: string; matches?: boolean };

type CallDetails = {
  checked: string;
  status: string;
  cost_usd?: number;
  end_reason?: string;
  assistant_sequence?: number[];
};

export type Run = Omit<Summary, "scenario"> & {
  sip_hangup_on_cancel?: boolean;
  sip_disconnected?: boolean;
  twilio_end_confirmed?: boolean;
  provenance?: {
    commit: string | null;
    deployment: string | null;
    edits: "clean" | "modified" | null;
  } | null;
  github_url?: string;
  launch?: { selection: string; ids: string[]; label?: string };
  case?: { dataset: string; revision: string; template: string; id: string };
  adapter: string;
  scenario: Scenario;
  revision: string;
  attempts: {
    execution: string;
    events: Item[];
    voice_timing?: Record<number, VoiceTimingSample>;
    audio_chapters?: Record<number, number>;
    recording_error?: string;
    call_id?: string;
    deployment_check?: DeploymentCheck;
    hangup_warning?: string;
    vapi?: CallDetails;
    retell?: CallDetails;
    greeting?: string;
    greeting_unavailable?: boolean;
    recording?: "pending" | "available" | "unavailable" | "deleted" | "missing";
  }[];
  grades: Grade[];
  triage?: {
    at: string;
    grade: number;
    client: string;
    owner: string;
    disposition: string;
    note: string;
  }[];
  calibration: {
    matched: number;
    compared: number;
    labeled: number;
    total: number;
    rows: {
      attempt: number;
      check: string;
      expected: string;
      actual: string | null;
    }[];
  }[];
  error?: string;
  speech?: Partial<Record<SpeechRole, SpeechProfile>>;
  manual: boolean;
  record: boolean;
  partial_recognition?: { attempt: number; turn: number; text: string };
  audio_turn?: number;
  live?: { turn: number; window: string | null };
  tool_policy: string;
  mode: string;
};
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly reason?: string,
  ) {
    super(message);
  }
}
export const OFFLINE =
  "Can’t reach Studio. Check that it’s still running, then start it again if needed.";
export async function api<T>(
  url: string,
  body?: unknown,
  method = body ? "POST" : "GET",
  plaintext = false,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  let data;
  try {
    response = await fetch("/api/" + url, {
      method,
      signal,
      body:
        body instanceof Blob ? body : body ? JSON.stringify(body) : undefined,
      headers: {
        "Content-Type": "application/json",
        "X-Studio-Client": "web",
        ...(plaintext ? { "X-Studio-Storage": "plaintext" } : {}),
      },
    });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new Error(OFFLINE);
  }
  try {
    data = await response.json();
  } catch (e) {
    if (signal?.aborted) throw e;
    // An unhandled server error is plain text. The request may still have taken effect.
    throw new ApiError(
      `Studio couldn’t complete this request (${response.status}). Check the current state before trying again.`,
      response.status,
    );
  }
  if (!response.ok)
    throw new ApiError(
      typeof data.detail === "string"
        ? data.detail
        : (data.detail?.[0]?.msg ?? "Check your configuration"),
      response.status,
      data.reason,
    );
  return data;
}
export type Comparison = {
  baseline: string;
  baseline_version: number;
  version: number;
  before: string;
  after: string;
  target: string;
  same_tools: boolean;
  same_policy: boolean;
  same_speech: boolean;
  same_definition: boolean;
  checks: {
    attempt: number;
    name: string;
    before: string | null;
    after: string | null;
  }[];
};

export function mocksSupported(
  mocks: Scenario["mocks"],
  target?: Project["targets"][string],
) {
  if (!mocks) return true;
  const names = target?.mock_tools ?? [];
  return (
    names.length > 0 &&
    names.length === Object.keys(mocks).length &&
    names.every((name) => Object.hasOwn(mocks, name))
  );
}

export const checkKinds: Record<string, string> = {
  contains: "Agent says",
  tool: "Tool called",
  forbidden_tool: "Tool must be absent",
  argument: "Tool argument",
  result: "Tool result",
  latency: "Reply within (ms)",
  interruption: "Target reports interruption",
  evaluator: "Evaluator plugin",
  judge: "LLM judge",
  manual: "Manual review",
};
