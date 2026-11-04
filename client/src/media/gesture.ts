import { MediaError } from "./errors";

export function requireUserGesture(event: Event): void {
  if (
    typeof Event === "undefined" ||
    !(event instanceof Event) ||
    !event.isTrusted ||
    event.type !== "click"
  ) {
    throw new MediaError("user_gesture_required");
  }
  // Native button clicks cover pointer and keyboard activation. Firefox may
  // lack userActivation; when present, also require its transient activation.
  const activation =
    typeof navigator === "undefined" ? undefined : navigator.userActivation;
  if (activation && !activation.isActive) {
    throw new MediaError("user_gesture_required");
  }
}
