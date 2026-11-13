import { useEffect, useRef, useState } from "react";

/**
 * Device check (#114, PRD section 6 step 6): a speaker tone, a local microphone
 * level meter and phone tips. The microphone test is local only: its track is
 * never published, nothing is recorded or sent, and it stops after 10 seconds,
 * on Stop, and when the device check is left.
 */
type AudioContextLike = Pick<
  AudioContext,
  | "createOscillator"
  | "createGain"
  | "createAnalyser"
  | "createMediaStreamSource"
  | "close"
  | "destination"
  | "currentTime"
>;

export type DeviceTestEnvironment = Readonly<{
  audioContext: () => AudioContextLike;
  getUserMedia: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  phone: () => boolean;
}>;

const defaultEnvironment: DeviceTestEnvironment = {
  audioContext: () => new AudioContext(),
  getUserMedia: (constraints) =>
    navigator.mediaDevices.getUserMedia(constraints),
  phone: () => {
    try {
      return window.matchMedia("(pointer: coarse)").matches;
    } catch {
      return false;
    }
  },
};

const MIC_TEST_MS = 10_000;

export function DeviceTests({
  environment = defaultEnvironment,
}: {
  environment?: DeviceTestEnvironment;
}) {
  const [speaker, setSpeaker] = useState<
    "idle" | "playing" | "played" | "failed"
  >("idle");
  const [mic, setMic] = useState<
    "idle" | "listening" | "heard" | "quiet" | "failed"
  >("idle");
  const [level, setLevel] = useState(0);
  const stopMic = useRef<(() => void) | null>(null);

  useEffect(() => () => stopMic.current?.(), []);

  function playTone() {
    let context: AudioContextLike | null = null;
    try {
      context = environment.audioContext();
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      gain.gain.value = 0.08;
      oscillator.frequency.value = 440;
      oscillator.connect(gain);
      gain.connect(context.destination);
      setSpeaker("playing");
      oscillator.start();
      oscillator.stop(context.currentTime + 0.6);
      const owned = context;
      oscillator.onended = () => {
        void owned.close().catch(() => undefined);
        setSpeaker("played");
      };
    } catch {
      void context?.close().catch(() => undefined);
      setSpeaker("failed");
    }
  }

  async function testMicrophone() {
    stopMic.current?.();
    setMic("listening");
    setLevel(0);
    let stream: MediaStream;
    try {
      stream = await environment.getUserMedia({ audio: true, video: false });
    } catch {
      setMic("failed");
      return;
    }
    let context: AudioContextLike;
    try {
      context = environment.audioContext();
    } catch {
      for (const track of stream.getTracks()) track.stop();
      setMic("failed");
      return;
    }
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    let heard = false;
    let peak = 0;
    const interval = setInterval(() => {
      analyser.getByteTimeDomainData(samples);
      let sum = 0;
      for (const value of samples) sum += ((value - 128) / 128) ** 2;
      const rms = Math.sqrt(sum / samples.length);
      peak = Math.max(peak, rms);
      setLevel(Math.min(1, rms * 4));
      if (rms > 0.04) heard = true;
    }, 100);
    const timeout = setTimeout(() => stopMic.current?.(), MIC_TEST_MS);
    stopMic.current = () => {
      clearInterval(interval);
      clearTimeout(timeout);
      for (const track of stream.getTracks()) track.stop();
      void context.close().catch(() => undefined);
      stopMic.current = null;
      setLevel(0);
      setMic(heard || peak > 0.04 ? "heard" : "quiet");
    };
  }

  return (
    <div className="device-check-card device-tests">
      <span className="device-number" aria-hidden="true">
        00
      </span>
      <h2>Test your speaker and microphone</h2>
      <p>
        <button
          className="button button-small button-outline"
          type="button"
          onClick={playTone}
        >
          Play a test sound
        </button>{" "}
        <span role="status">
          {speaker === "playing"
            ? "Playing a short tone…"
            : speaker === "played"
              ? "Did you hear a short tone? If not, check your volume or earphones."
              : speaker === "failed"
                ? "This browser could not play a test sound."
                : ""}
        </span>
      </p>
      <p>
        {mic === "listening" ? (
          <button
            className="button button-small button-outline"
            type="button"
            onClick={() => stopMic.current?.()}
          >
            Stop microphone test
          </button>
        ) : (
          <button
            className="button button-small button-outline"
            type="button"
            onClick={() => void testMicrophone()}
          >
            Test microphone
          </button>
        )}{" "}
        <span role="status">
          {mic === "listening"
            ? "Say a few words. Nothing is recorded or sent."
            : mic === "heard"
              ? "We could hear you."
              : mic === "quiet"
                ? "We could not hear you. Check your microphone, or type your answers instead."
                : mic === "failed"
                  ? "Microphone access was not available. You can type your answers."
                  : ""}
        </span>
      </p>
      {mic === "listening" && (
        <meter min={0} max={1} value={level} aria-label="Microphone level" />
      )}
      {environment.phone() && (
        <p className="device-phone-tips">
          On a phone: use earphones and Wi-Fi if you can. Keep this tab open and
          your screen on during the interview.
        </p>
      )}
    </div>
  );
}
