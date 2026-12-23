import { proxyJson } from "@/lib/backend-proxy";

export async function GET(): Promise<Response> {
  return proxyJson("/api/v1/conversions/capabilities");
}
