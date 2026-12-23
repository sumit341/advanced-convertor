import {
  isValidJobId,
  proxyJson,
} from "@/lib/backend-proxy";
import { NextResponse } from "next/server";

type RouteContext = {
  params: Promise<{ jobId: string }>;
};

export async function POST(
  _request: Request,
  context: RouteContext,
): Promise<Response> {
  const { jobId } = await context.params;

  if (!isValidJobId(jobId)) {
    return NextResponse.json(
      { detail: "Invalid job identifier." },
      { status: 400 },
    );
  }

  return proxyJson(`/api/v1/jobs/${jobId}/process`, {
    method: "POST",
    signal: AbortSignal.timeout(135000),
  });
}
