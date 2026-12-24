import type { Run } from "./types";

const stages = [
  ["caller_prepare_ms", "Prepare caller audio"],
  [
    "caller_end_to_first_audio_ms",
    "Caller end to first non-silent reply packet",
  ],
  ["reply_packet_span_ms", "First to last non-silent reply packet"],
  [
    "reply_end_to_recognition_ms",
    "Last non-silent reply packet to recognition start",
  ],
  ["recognition_ms", "Recognize reply"],
] as const;

function percentile(values: number[], fraction: number) {
  return values[Math.ceil(fraction * values.length) - 1];
}

export function VoiceTiming({
  attempt,
  jump,
}: {
  attempt: Run["attempts"][number];
  jump: (event: number) => void;
}) {
  const replies = attempt.events.filter((event) => event.kind === "agent");
  const samples = replies.flatMap((event) => {
    if (event.id === undefined) return [];
    const timing = attempt.voice_timing?.[event.id];
    return timing?.definition === "pcm-observed-v1" &&
      timing.clock === "worker-monotonic"
      ? [{ event: event.id, timing }]
      : [];
  });
  return (
    <details className="cardline p-3 mt-4 wrap-anywhere">
      <summary className="cursor-pointer font-semibold">
        Voice timing · {samples.length} of {replies.length} replies measured
      </summary>
      {!samples.length ? (
        <p className="muted mt-2">
          Studio did not capture stage timings for this attempt.
        </p>
      ) : (
        <>
          <p className="muted my-2">
            Observed by Studio’s audio worker · pcm-observed-v1. Each stage
            counts only replies with that measurement. Provider processing spans
            are unavailable.
          </p>
          <dl className="grid gap-2 sm:grid-cols-2">
            {stages.map(([key, label]) => {
              const measured = samples
                .flatMap(({ event, timing }) => {
                  const ms = timing[key];
                  return typeof ms === "number" &&
                    Number.isFinite(ms) &&
                    ms >= 0
                    ? [{ event, ms }]
                    : [];
                })
                .sort((a, b) => a.ms - b.ms);
              const values = measured.map((sample) => sample.ms);
              const slowest = measured.at(-1);
              return (
                <div key={key} className="py-2 border-t border-base-300">
                  <dt>{label}</dt>
                  <dd className="muted">
                    {slowest ? (
                      <>
                        <span className="tabular-nums">
                          p50 {percentile(values, 0.5)} ms · p95{" "}
                          {percentile(values, 0.95)} ms · {values.length}{" "}
                          measured
                        </span>
                        <button
                          className="linkbtn block"
                          aria-label={`Slowest reply for ${label}, event ${slowest.event}`}
                          onClick={() => jump(slowest.event)}
                        >
                          Slowest reply · event {slowest.event}
                        </button>
                      </>
                    ) : (
                      "Unavailable"
                    )}
                  </dd>
                </div>
              );
            })}
          </dl>
        </>
      )}
    </details>
  );
}
