export type MediaErrorCode =
  | "user_gesture_required"
  | "media_unavailable"
  | "microphone_denied"
  | "microphone_unavailable"
  | "invalid_microphone"
  | "microphone_ended"
  | "microphone_in_use"
  | "publication_failed"
  | "replacement_failed"
  | "room_disconnected"
  | "release_failed"
  | "camera_disabled"
  | "camera_denied"
  | "camera_unavailable"
  | "invalid_camera"
  | "camera_ended"
  | "preview_failed"
  | "disposed"
  | "cancelled";

export class MediaError extends Error {
  readonly code: MediaErrorCode;

  constructor(code: MediaErrorCode) {
    super(`Media operation failed: ${code}`);
    this.name = "MediaError";
    this.code = code;
  }
}
