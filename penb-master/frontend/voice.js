// One local recognizer per tab. Never send audio to the portal.
let worker, ready, active, sequence = 0;
const loadingError = "Český přepis se nenačetl. Zkontrolujte připojení a zkuste to znovu.";
const cleanSpeech = value => (value || "").replace(/\[unk\]/gi, " ").replace(/\s+/g," ").trim();
const fallback = "Můžete také diktovat klávesnicí telefonu nebo přes Úpravy → Spustit diktování na Macu.";

function prepare() {
  if (ready) return ready;
  worker = new Worker("/assets/voice/worker.js");
  ready = new Promise((resolve, reject) => {
    const instance = worker;
    const timeout = setTimeout(fail, 120000);
    function fail() {
      clearTimeout(timeout);
      if (worker !== instance) return;
      instance.terminate();
      ready = worker = null;
      reject(new Error(loadingError));
      active?.fail(loadingError);
    }
    worker.onerror = fail;
    worker.onmessage = ({data}) => {
      if (data.event === "load" && data.result) {
        clearTimeout(timeout);
        resolve();
      } else if (data.event === "error" || data.event === "load") {
        fail();
      } else if (active && data.recognizerId === active.id) {
        active.receive(data);
      }
    };
    worker.postMessage({action:"set", key:"logLevel", value:-1});
    worker.postMessage({action:"load", modelUrl:"/assets/voice/cs-04.tar.gz"});
  });
  return ready;
}

function stopAudio(session) {
  session.stream?.getTracks().forEach(track => track.stop());
  session.capture?.disconnect();
  if (session.ctx?.state && session.ctx.state !== "closed") session.ctx.close().catch(()=>{});
}

// A recognizer can revise its partial phrase many times. Only completed
// phrases advance the insertion point, while the field shows the latest draft.
export function transcript(initial, limit = Infinity) {
  let committed = String(initial ?? "");
  return (event, result) => {
    const final = event === "result" || event === "closed";
    if (!final && event !== "partialresult") return null;
    const phrase = cleanSpeech(final ? result?.text : result?.partial);
    const next = phrase ? (committed + (committed && !/\s$/.test(committed) ? " " : "") + phrase).slice(0,limit) : committed;
    if (final) committed = next;
    return next;
  };
}

export const VoiceInput = {
  props: ["disabled", "text", "limit"],
  emits: ["busy", "words"],
  data: () => ({phase:"", message:""}),
  watch: {
    text(value) {
      // A manual edit or a catalogue selection takes precedence over late audio.
      if (active?.owner === this && String(value ?? "") !== active.written) active.cancel();
    },
  },
  beforeUnmount() { if (active?.owner === this) active.cancel(); },
  methods: {
    async toggle() {
      if (this.phase) {
        if (this.phase === "listening") active.stop();
        else if (this.phase === "loading") active.cancel();
        return;
      }
      active?.cancel();
      const session = {owner:this, id:String(++sequence), written:String(this.text ?? "")};
      const update = transcript(this.text, this.limit);
      active = session;
      this.phase = "loading";
      this.$emit("busy", true);
      this.message = "Povolte mikrofon pro tuto stránku.";
      const post = (action, params={}, transfer=[]) =>
        worker.postMessage({action, recognizerId:session.id, ...params}, transfer);
      const hide = () => {
        if (!document.hidden) return;
        if (this.phase === "listening") session.stop();
        else if (this.phase === "loading") session.cancel();
      };
      session.cancel = () => {
        if (session !== active) return;
        active = null;
        clearTimeout(session.timer);
        window.removeEventListener("pagehide", session.cancel);
        document.removeEventListener("visibilitychange", hide);
        stopAudio(session);
        if (worker && session.created && !session.closing) post("remove");
        this.message = this.phase = "";
        this.$emit("busy", false);
      };
      session.fail = message => {
        if (session !== active) return;
        session.cancel();
        this.message = message + " " + fallback;
        this.$el.parentElement?.parentElement?.querySelector("textarea:not(:disabled)")?.focus();
      };
      session.receive = ({event,result}) => {
        const next = update(event, result);
        if (next !== null && next !== session.written) {
          session.written = next;
          this.$emit("words", next);
        }
        if (cleanSpeech(result?.text)) session.hasText = true;
        if (event === "closed") {
          session.cancel();
          this.message = session.hasText ? "" : "Nerozpoznal jsem řeč. Zkuste mluvit blíž k mikrofonu.";
        }
      };
      session.stop = () => {
        if (session !== active || this.phase !== "listening") return;
        this.phase = "finishing";
        this.message = "Dokončuji přepis…";
        session.capture.port.postMessage("flush");
        session.timer = setTimeout(() => session.fail("Přepis se přerušil."), 15000);
      };
      window.addEventListener("pagehide",session.cancel);
      document.addEventListener("visibilitychange",hide);
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode)
        return session.fail("Tento prohlížeč nemá přístup k mikrofonu. Otevřete stránku přes HTTPS v Safari nebo Chromu.");
      try {
        session.ctx = new AudioContext();
        const resume = session.ctx.resume().catch(() => session.fail("Zvuk v prohlížeči nelze spustit."));
        const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1}});
        if (session !== active) { stream.getTracks().forEach(track=>track.stop()); return; }
        session.stream = stream;
        this.message = "Připravuji český přepis. Poprvé se stáhne asi 49 MB. Zatím nemluvte.";
        await Promise.all([resume, prepare(), session.ctx.audioWorklet.addModule("/voice-capture.js")]);
        if (session !== active) return;
        const {ctx} = session;
        const sampleRate = ctx.sampleRate;
        post("create",{sampleRate});
        session.created = true;
        const node = new AudioWorkletNode(ctx,"speech-capture",{channelCount:1,channelCountMode:"explicit"});
        session.capture = node;
        node.onprocessorerror = () => session.fail("Záznam zvuku se přerušil.");
        node.port.onmessage = ({data}) => {
          if (session !== active || session.closing) return;
          if (data) post("audioChunk",{data, sampleRate},[data.buffer]);
          else {
            session.closing = true;
            stopAudio(session);
            post("remove");
          }
        };
        ctx.createMediaStreamSource(stream).connect(node).connect(ctx.destination);
        stream.getAudioTracks()[0].onended = session.stop;
        this.phase = "listening";
        this.message = "";
      } catch (error) {
        const errors = {
          NotAllowedError:"V nastavení stránky povolte mikrofon a zkuste to znovu.",
          NotFoundError:"Připojte mikrofon a zkuste to znovu.",
          NotReadableError:"Mikrofon je obsazený. Ukončete jiné nahrávání a zkuste to znovu.",
        };
        session.fail(errors[error.name] || (session.stream ? loadingError : "Mikrofon se nepodařilo spustit."));
      }
    },
  },
  template: `<span class="voice-control">
    <button type="button" class="link" :aria-pressed="phase==='listening'" :disabled="phase==='finishing'||(!phase&&disabled)" @click="toggle">
      {{phase==='loading'?'Zrušit':phase==='finishing'?'Přepisuji…':phase?'Ukončit diktování':'Diktovat'}}
    </button>
    <small v-if="message" role="status">{{message}}</small>
  </span>`,
};
