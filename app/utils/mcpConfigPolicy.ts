export interface UiMCPPolicy {
  allowedOrigins: string[];
  unsafeLocal: boolean;
}

export interface StdioConfig {
  command: string;
  args: string[];
  transport: "stdio";
}

export interface SSEConfig {
  url: string;
  transport: "sse";
}

export type ServerConfig = StdioConfig | SSEConfig;

// A usability filter, never an authorization boundary. The agent checks again,
// including DNS and every outgoing request. A missing UI policy activates none.
export function partitionConfigs(value: unknown, policy: UiMCPPolicy | null) {
  const allowed: Record<string, ServerConfig> = {};
  const quarantined: Record<string, unknown> = {};
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { allowed, quarantined };
  }
  for (const [name, config] of Object.entries(value)) {
    let valid = false;
    if (policy && name && config && typeof config === "object") {
      const keys = Object.keys(config).sort().join(",");
      if (config.transport === "stdio") {
        valid = policy.unsafeLocal && keys === "args,command,transport" &&
          typeof config.command === "string" && Boolean(config.command) &&
          Array.isArray(config.args) && config.args.every((arg: unknown) => typeof arg === "string");
      } else if (config.transport === "sse" && keys === "transport,url" && typeof config.url === "string") {
        try {
          const url = new URL(config.url);
          valid = ["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !url.hash && url.port !== "0" &&
            (policy.unsafeLocal || policy.allowedOrigins.includes(url.origin));
        } catch { /* Invalid saved values stay quarantined. */ }
      }
    }
    if (valid && Object.keys(allowed).length < 8) {
      Object.defineProperty(allowed, name, { value: config, enumerable: true, configurable: true, writable: true });
    } else {
      Object.defineProperty(quarantined, name, { value: config, enumerable: true, configurable: true, writable: true });
    }
  }
  return { allowed, quarantined };
}

// Only explicitly requested entries can become active. Existing active names
// get capacity first, regardless of JavaScript's numeric-key enumeration order.
export function prepareConfigSave(
  active: Record<string, ServerConfig>,
  quarantined: Record<string, unknown>,
  requested: Record<string, ServerConfig>,
  policy: UiMCPPolicy | null,
) {
  const hasOwn = (value: object, name: string) => Object.prototype.hasOwnProperty.call(value, name);
  const names = [
    ...Object.keys(active).filter((name) => hasOwn(requested, name)),
    ...Object.keys(requested).filter((name) => !hasOwn(active, name)),
  ];
  const allowedEntries: [string, ServerConfig][] = [];
  const quarantinedEntries: [string, unknown][] = Object.entries(quarantined)
    .filter(([name]) => !hasOwn(requested, name));
  for (const name of names) {
    const checked = partitionConfigs({ [name]: requested[name] }, policy);
    if (Object.keys(checked.allowed).length && allowedEntries.length < 8) {
      allowedEntries.push([name, requested[name]]);
    } else {
      quarantinedEntries.push([name, requested[name]]);
    }
  }
  return { allowed: Object.fromEntries(allowedEntries), quarantined: Object.fromEntries(quarantinedEntries) };
}

export function savedConfigState(checked: ReturnType<typeof partitionConfigs>) {
  // Preserve inactive status across saves and reloads instead of relying on
  // property insertion order in a flat legacy configuration object.
  return { version: 1, active: checked.allowed, quarantined: checked.quarantined };
}

const isRecord = (input: unknown): input is Record<string, unknown> =>
  Boolean(input) && typeof input === "object" && !Array.isArray(input);

export function hasSavedDesignations(value: unknown): value is {
  version: 1; active: Record<string, unknown>; quarantined: Record<string, unknown>;
} {
  return isRecord(value) && value.version === 1 && isRecord(value.active) && isRecord(value.quarantined);
}

export function loadSavedConfigs(value: unknown, policy: UiMCPPolicy | null) {
  if (hasSavedDesignations(value)) {
    const checked = partitionConfigs(value.active, policy);
    const inactive = Object.fromEntries(Object.entries(value.quarantined)
      .filter(([name]) => !Object.prototype.hasOwnProperty.call(checked.allowed, name)));
    return { allowed: checked.allowed, quarantined: { ...inactive, ...checked.quarantined } };
  }
  return partitionConfigs(value, policy);
}

export function removeSavedConfig(value: unknown, name: string, policy: UiMCPPolicy | null): unknown {
  // An outage blocks activation, not the saved designation. Never serialize
  // the policy-filtered view back into persistence when removing an entry.
  // Legacy maps lack designations: defer their mutation until policy returns.
  if (!hasSavedDesignations(value) && !policy) return value;
  const stored = hasSavedDesignations(value) && !policy ? value : savedConfigState(loadSavedConfigs(value, policy));
  const without = (entries: Record<string, unknown>) => Object.fromEntries(
    Object.entries(entries).filter(([key]) => key !== name),
  );
  return { ...stored, active: without(stored.active), quarantined: without(stored.quarantined) };
}

export function displayMCPUrl(value: string): string {
  try {
    const url = new URL(value);
    if (!["https:", "http:"].includes(url.protocol)) return "Invalid URL";
    return `${url.origin}${url.pathname}${url.search ? "?[hidden]" : ""}${url.hash ? "#[hidden]" : ""}`;
  } catch {
    return "Invalid URL";
  }
}
