import { useEffect, useRef, useState } from "react";
import { Mic, MicOff, Play, Send, Square } from "lucide-react";
import type { Run } from "./types";

function encode(samples: Float32Array) {
  const pcm = new DataView(new ArrayBuffer(samples.length * 2));
  samples.forEach((sample, i) =>
    pcm.setInt16(
      i * 2,
      Math.max(-32768, Math.min(32767, Math.round(sample * 32768))),
      true,
    ),
  );
  const bytes = new Uint8Array(pcm.buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 8192)
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return btoa(binary);
}

export function VoiceTurn({
  run,
  loading,
  send,
  children,
}: {
  run: Run;
  loading: boolean;
  send: (pcm: string) => void;
  children: React.ReactNode;
}) {
  const [active, setActive] = useState(false);
  const [error, setError] = useState("");
  const [seconds, setSeconds] = useState<number>();
  const [clip, setClip] = useState<AudioBuffer>();
  const [muted, setMuted] = useState(false);
  const track = useRef<MediaStreamTrack | null>(null);
  const [playing, setPlaying] = useState(false);
  const node = useRef<AudioWorkletNode | null>(null);
  const player = useRef<AudioBufferSourceNode | null>(null);
  const mic = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!active) return;
    let disposed = false;
    let watchdog: number | undefined;
    let stream: MediaStream | undefined;
    let context: AudioContext | undefined;
    function release() {
      window.clearTimeout(watchdog);
      stream?.getTracks().forEach((track) => track.stop());
    }
    function fail() {
      if (disposed) return;
      setError(
        "Couldn’t record. Check microphone access and your input device, or type a message.",
      );
      setActive(false);
    }
    async function start() {
      try {
        context = new AudioContext({ sampleRate: 16000 });
        await context.resume();
        await context.audioWorklet.addModule("/microphone.js");
        if (disposed) return;
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (disposed) return release();
        // A suspended audio graph cannot signal the sample limit or acknowledge Stop.
        watchdog = window.setTimeout(fail, 32000);
        const recorder = new AudioWorkletNode(context, "microphone", {
          channelCount: 1,
          channelCountMode: "explicit",
          numberOfOutputs: 0,
        });
        node.current = recorder;
        recorder.onprocessorerror = fail;
        track.current = stream.getAudioTracks()[0];
        track.current.onended = fail;
        recorder.port.onmessage = ({ data }) => {
          if (disposed) return;
          if (typeof data === "number") return setSeconds(data);
          release();
          if (!data.length) return fail();
          const buffer = new AudioBuffer({
            numberOfChannels: 1,
            length: data.length,
            sampleRate: 16000,
          });
          buffer.copyToChannel(data, 0);
          setClip(buffer);
        };
        context.createMediaStreamSource(stream).connect(recorder);
        setSeconds(0);
      } catch {
        fail();
      }
    }
    function hide() {
      if (document.hidden && (!stream || stream.active)) {
        disposed = true;
        release();
        setActive(false);
      }
    }
    document.addEventListener("visibilitychange", hide);
    void start();
    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", hide);
      release();
      node.current?.port.close();
      node.current = null;
      player.current = null;
      track.current = null;
      setMuted(false);
      void context?.close();
      setClip(undefined);
      setSeconds(undefined);
      setPlaying(false);
      mic.current?.focus();
    };
  }, [active]);

  if (!active)
    return (
      <>
        {children}
        {run.audio_turn && (
          <button
            ref={mic}
            type="button"
            className="btn"
            disabled={loading}
            onClick={() => {
              setError("");
              setActive(true);
            }}
          >
            <Mic />
            Record
          </button>
        )}
        {error && (
          <p className="text-error w-full" role="alert">
            {error}
          </p>
        )}
      </>
    );

  function preview() {
    if (playing) return player.current?.stop();
    const context = node.current!.context;
    const source = context.createBufferSource();
    source.buffer = clip!;
    source.connect(context.destination);
    source.onended = () => setPlaying(false);
    source.start();
    player.current = source;
    setPlaying(true);
  }

  return (
    <>
      <p className="w-full muted">
        Voice to <strong>{run.target}</strong> ·{" "}
        {run.record ? "Call recording on" : "Call recording off"}
      </p>
      {clip ? (
        <>
          <button autoFocus className="btn" type="button" onClick={preview}>
            {playing ? <Square /> : <Play />}
            {playing ? "Stop preview" : "Preview"} · {clip.duration.toFixed(1)}{" "}
            s
          </button>
          <button
            className="btn btn-primary"
            type="button"
            disabled={loading}
            onClick={() => send(encode(clip.getChannelData(0)))}
          >
            <Send />
            Send audio
          </button>
        </>
      ) : seconds === undefined ? (
        <span className="self-center">Waiting for microphone…</span>
      ) : (
        <>
          <span
            className="self-center tabular-nums"
            role="timer"
            aria-live="off"
          >
            {muted ? "Muted" : "Recording"} · {seconds} / 30 s
          </span>
          <button
            type="button"
            className={muted ? "btn btn-warning" : "btn"}
            onClick={() => {
              if (!track.current) return;
              track.current.enabled = muted;
              node.current?.port.postMessage(!muted);
              setMuted(!muted);
            }}
          >
            {muted ? <MicOff /> : <Mic />}
            {muted ? "Unmute" : "Mute"}
          </button>
          <button
            autoFocus
            type="button"
            className="btn btn-primary"
            onClick={() => node.current?.port.postMessage("stop")}
          >
            <Square />
            Stop
          </button>
        </>
      )}
      <button
        type="button"
        className="btn"
        disabled={loading}
        onClick={() => setActive(false)}
      >
        Discard
      </button>
    </>
  );
}
