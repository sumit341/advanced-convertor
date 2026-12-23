import { proxyPdfMerge } from "@/lib/backend-proxy";

export const maxDuration = 180;

export async function POST(request: Request): Promise<Response> {
  return proxyPdfMerge(request);
}
