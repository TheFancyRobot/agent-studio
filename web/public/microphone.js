// Bound capture on the audio thread even if the UI stalls.
class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(sampleRate * 30);
    this.size = 0;
    this.port.onmessage = ({ data }) => {
      if (data === "stop") this.finish();
      else this.muted = data;
    };
  }

  finish() {
    this.port.onmessage = null;
    this.port.postMessage(this.samples.subarray(0, this.size), [
      this.samples.buffer,
    ]);
  }

  process([channels]) {
    if (!this.samples.length) return false;
    const input = channels[0];
    if (!input) return true;
    const chunk = input.subarray(0, this.samples.length - this.size);
    if (!this.muted) this.samples.set(chunk, this.size);
    this.size += chunk.length;
    if (this.size === this.samples.length) {
      this.finish();
      return false;
    }
    if (this.size % sampleRate < input.length)
      this.port.postMessage(Math.floor(this.size / sampleRate));
    return true;
  }
}
registerProcessor("microphone", Microphone);
