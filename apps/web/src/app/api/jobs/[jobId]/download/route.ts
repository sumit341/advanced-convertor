import {
  isValidJobId,
  proxyDownload,
} from "@/lib/backend-proxy";
import { NextResponse } from "next/server";

type RouteContext = {
  params: Promise<{ jobId: string }>;
};

export async function GET(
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

  return proxyDownload(`/api/v1/jobs/${jobId}/download`);
}
