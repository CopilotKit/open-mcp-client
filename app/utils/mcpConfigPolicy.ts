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

export function displayMCPUrl(value: string): string {
  try {
    const url = new URL(value);
    if (!["https:", "http:"].includes(url.protocol)) return "Invalid URL";
    return `${url.origin}${url.pathname}${url.search ? "?[hidden]" : ""}${url.hash ? "#[hidden]" : ""}`;
  } catch {
    return "Invalid URL";
  }
}
