import { MediaError } from "./errors";

export function getMediaDevices(): Pick<MediaDevices, "getUserMedia"> {
  if (
    typeof navigator === "undefined" ||
    globalThis.isSecureContext === false ||
    typeof navigator.mediaDevices?.getUserMedia !== "function"
  ) {
    throw new MediaError("media_unavailable");
  }
  return navigator.mediaDevices;
}

export function stopStream(stream: MediaStream): boolean {
  let released = true;
  try {
    for (const track of stream.getTracks()) {
      try {
        track.stop();
      } catch {
        released = false;
      }
    }
  } catch {
    released = false;
  }
  return released;
}
