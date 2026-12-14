// Mix down in the audio graph, then send short mono blocks as PCM samples.
class SpeechCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(2048);
    this.length = 0;
    this.port.onmessage = () => {
      this.done = true;
      if (this.length) this.port.postMessage(this.samples.slice(0, this.length));
      this.port.postMessage(null);
    };
  }
  process([channels]) {
    if (this.done) return false;
    if (channels?.[0]) for (const sample of channels[0]) {
      this.samples[this.length++] = sample * 32768;
      if (this.length === this.samples.length) {
        this.port.postMessage(this.samples);
        this.length = 0;
      }
    }
    return true;
  }
}
registerProcessor("speech-capture", SpeechCapture);
