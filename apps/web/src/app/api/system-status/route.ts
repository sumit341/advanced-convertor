import { NextResponse } from "next/server";



async function checkEndpoint(url: string): Promise<boolean> {
  try {
    const response = await fetch(url, {
      cache: "no-store",
      signal: AbortSignal.timeout(4000),
    });
    return response.ok;
  } catch {
    return false;
  }
}

export async function GET() {
  const backendUrl = (
    process.env.BACKEND_URL || "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");

  const [apiOnline, databaseOnline] = await Promise.all([
    checkEndpoint(`${backendUrl}/api/v1/health`),
    checkEndpoint(`${backendUrl}/api/v1/health/database`),
  ]);

  return NextResponse.json(
    {
      api: apiOnline ? "online" : "offline",
      database: databaseOnline ? "online" : "offline",
      checkedAt: new Date().toISOString(),
    },
    {
      headers: { "Cache-Control": "no-store, max-age=0" },
    },
  );
}

