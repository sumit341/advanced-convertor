import { NextResponse } from "next/server";
import { proxyJson } from "@/lib/backend-proxy";

export async function GET(request: Request): Promise<Response> {
  const requestUrl = new URL(request.url);
  const rawLimit = requestUrl.searchParams.get("limit") ?? "20";
  const rawOffset = requestUrl.searchParams.get("offset") ?? "0";

  if (!/^\d+$/.test(rawLimit) || !/^\d+$/.test(rawOffset)) {
    return NextResponse.json(
      { detail: "Invalid pagination parameters." },
      { status: 400 },
    );
  }

  const limit = Number(rawLimit);
  const offset = Number(rawOffset);

  if (
    !Number.isSafeInteger(limit) ||
    limit < 1 ||
    limit > 100 ||
    !Number.isSafeInteger(offset) ||
    offset < 0
  ) {
    return NextResponse.json(
      { detail: "Pagination must use limit 1–100 and offset 0 or greater." },
      { status: 400 },
    );
  }

  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  return proxyJson(`/api/v1/jobs?${query.toString()}`);
}
