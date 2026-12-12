import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

// Mirror the agent's public policy for UI migration only. These values cannot
// grant agent access; deployments must configure the agent independently.
export async function GET() {
  const allowedOrigins: string[] = [];
  for (const value of (process.env.MCP_ALLOWED_ORIGINS || "").split(",")) {
    if (!value.trim()) continue;
    try {
      const url = new URL(value.trim());
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password ||
          url.search || url.hash || !["", "/"].includes(url.pathname) || url.port === "0") {
        return NextResponse.json({ allowedOrigins: [], unsafeLocal: false });
      }
      allowedOrigins.push(url.origin);
    } catch {
      return NextResponse.json({ allowedOrigins: [], unsafeLocal: false });
    }
  }
  return NextResponse.json({ allowedOrigins, unsafeLocal: process.env.MCP_UNSAFE_ALLOW_LOCAL_CONFIG === "1" },
    { headers: { "Cache-Control": "no-store" } });
}
