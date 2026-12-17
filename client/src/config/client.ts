export type PublicConfig = Readonly<{
  appName: string;
  personaName: string;
  specialties: readonly Readonly<{
    id: string;
    name: string;
    status: "active" | "coming_soon";
  }>[];
  styles: readonly Readonly<{
    id: "traditional" | "behavioral" | "situational_ethics";
    name: string;
  }>[];
  targetMinutesOptions: readonly (15 | 30)[];
  features: Readonly<{
    mockMode: boolean;
    eyeTrackingEnabled: boolean;
    showDomainScores: boolean;
    showWeightedAverage: boolean;
    showGlobalRating: boolean;
  }>;
}>;

// The release state travels in a response header, outside the public JSON contract.
export type LoadedConfig = PublicConfig & { readonly interviewsPaused?: true };

export interface ConfigClient {
  readonly kind: "http" | "development-mock";
  load(signal?: AbortSignal): Promise<LoadedConfig>;
}

const invalidConfig = () =>
  new Error("Application configuration is unavailable.");

function record(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (
    value === null ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  ) {
    throw invalidConfig();
  }
  return value as Record<string, unknown>;
}

function text(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) throw invalidConfig();
  return value;
}

function boolean(value: unknown): boolean {
  if (typeof value !== "boolean") throw invalidConfig();
  return value;
}

function unique<T>(items: readonly T[], id: (item: T) => unknown): void {
  if (new Set(items.map(id)).size !== items.length) throw invalidConfig();
}

function parseConfig(value: unknown): PublicConfig {
  const config = record(value, [
    "appName",
    "personaName",
    "specialties",
    "styles",
    "targetMinutesOptions",
    "features",
  ]);
  if (!Array.isArray(config.specialties) || !config.specialties.length) {
    throw invalidConfig();
  }
  const specialties = config.specialties.map(
    (value): PublicConfig["specialties"][number] => {
      const item = record(value, ["id", "name", "status"]);
      const id = text(item.id);
      if (
        !/^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/.test(id) ||
        (item.status !== "active" && item.status !== "coming_soon")
      ) {
        throw invalidConfig();
      }
      return { id, name: text(item.name), status: item.status };
    },
  );
  unique(specialties, (item) => item.id);

  if (!Array.isArray(config.styles) || config.styles.length !== 3) {
    throw invalidConfig();
  }
  const styles = config.styles.map((value): PublicConfig["styles"][number] => {
    const item = record(value, ["id", "name"]);
    if (
      item.id !== "traditional" &&
      item.id !== "behavioral" &&
      item.id !== "situational_ethics"
    ) {
      throw invalidConfig();
    }
    return { id: item.id, name: text(item.name) };
  });
  unique(styles, (item) => item.id);

  if (
    !Array.isArray(config.targetMinutesOptions) ||
    !config.targetMinutesOptions.length ||
    config.targetMinutesOptions.length > 2
  ) {
    throw invalidConfig();
  }
  const targetMinutesOptions = config.targetMinutesOptions.map((value) => {
    if (value !== 15 && value !== 30) throw invalidConfig();
    return value;
  });
  unique(targetMinutesOptions, (item) => item);

  const features = record(config.features, [
    "mockMode",
    "eyeTrackingEnabled",
    "showDomainScores",
    "showWeightedAverage",
    "showGlobalRating",
  ]);
  return {
    appName: text(config.appName),
    personaName: text(config.personaName),
    specialties,
    styles,
    targetMinutesOptions,
    features: {
      mockMode: boolean(features.mockMode),
      eyeTrackingEnabled: boolean(features.eyeTrackingEnabled),
      showDomainScores: boolean(features.showDomainScores),
      showWeightedAverage: boolean(features.showWeightedAverage),
      showGlobalRating: boolean(features.showGlobalRating),
    },
  };
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new DOMException("Configuration request cancelled.", "AbortError");
  }
}

export function createConfigClient(): ConfigClient {
  if (
    import.meta.env.DEV &&
    new URLSearchParams(window.location.search).get("mock") === "1"
  ) {
    return {
      kind: "development-mock",
      async load(signal) {
        throwIfAborted(signal);
        const { mockConfig } = await import("./mock");
        throwIfAborted(signal);
        return parseConfig(mockConfig);
      },
    };
  }
  return {
    kind: "http",
    async load(signal) {
      try {
        throwIfAborted(signal);
        const response = await fetch("/api/config", {
          signal,
          credentials: "same-origin",
          redirect: "error",
          headers: { Accept: "application/json" },
        });
        if (!response.ok) throw invalidConfig();
        const state = response.headers.get("X-ShortCoat-Interviews");
        if (state !== null && state !== "paused") throw invalidConfig();
        const value: unknown = await response.json();
        throwIfAborted(signal);
        const config = parseConfig(value);
        return state === "paused"
          ? { ...config, interviewsPaused: true }
          : config;
      } catch {
        throwIfAborted(signal);
        throw invalidConfig();
      }
    },
  };
}
