// Junta el sonido del micrófono en paquetes de 10 ms (int16) y los manda al hilo de la página.
class MicPCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.n = Math.round(sampleRate / 100);
    this.buf = new Int16Array(this.n);
    this.i = 0;
  }
  process(inputs) {
    const x = inputs[0] && inputs[0][0];
    if (!x) return true;
    for (let k = 0; k < x.length; k++) {
      this.buf[this.i++] = Math.max(-1, Math.min(1, x[k])) * 32767;
      if (this.i === this.n) {
        const out = this.buf;
        this.port.postMessage(out.buffer, [out.buffer]);
        this.buf = new Int16Array(this.n);
        this.i = 0;
      }
    }
    return true;
  }
}
registerProcessor("micpcm", MicPCM);
