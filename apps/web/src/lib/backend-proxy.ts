import { NextResponse } from "next/server";

const MAX_REQUEST_BYTES = 101 * 1024 * 1024;

function backendBaseUrl(): string {
  return (
    process.env.BACKEND_URL || "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
}

function noStoreHeaders(): HeadersInit {
  return {
    "Cache-Control": "no-store, max-age=0",
  };
}

export function isValidJobId(jobId: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
    jobId,
  );
}

export async function proxyJson(
  path: string,
  init: RequestInit = {},
): Promise<NextResponse> {
  try {
    const upstream = await fetch(`${backendBaseUrl()}${path}`, {
      ...init,
      cache: "no-store",
      signal: init.signal ?? AbortSignal.timeout(15000),
    });

    const text = await upstream.text();

    let payload: unknown;

    try {
      payload = text ? JSON.parse(text) : {};
    } catch {
      payload = {
        detail: "The backend returned an invalid response.",
      };
    }

    return NextResponse.json(payload, {
      status: upstream.status,
      headers: noStoreHeaders(),
    });
  } catch {
    return NextResponse.json(
      { detail: "The conversion backend is unavailable." },
      { status: 502, headers: noStoreHeaders() },
    );
  }
}

export async function proxyUpload(
  request: Request,
): Promise<NextResponse> {
  const contentType = request.headers.get("content-type");

  if (!contentType?.toLowerCase().startsWith("multipart/form-data;")) {
    return NextResponse.json(
      { detail: "A multipart file upload is required." },
      { status: 415, headers: noStoreHeaders() },
    );
  }

  const declaredLength = request.headers.get("content-length");

  if (declaredLength !== null) {
    const parsedLength = Number(declaredLength);

    if (
      !Number.isSafeInteger(parsedLength) ||
      parsedLength < 0 ||
      parsedLength > MAX_REQUEST_BYTES
    ) {
      return NextResponse.json(
        { detail: "Upload request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }
  }

  if (!request.body) {
    return NextResponse.json(
      { detail: "Upload request body is empty." },
      { status: 400, headers: noStoreHeaders() },
    );
  }

  let exceededLimit = false;
  let streamedBytes = 0;

  const limitedBody = request.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        streamedBytes += chunk.byteLength;

        if (streamedBytes > MAX_REQUEST_BYTES) {
          exceededLimit = true;
          controller.error(new Error("Upload request too large."));
          return;
        }

        controller.enqueue(chunk);
      },
    }),
  );

  const headers = new Headers({
    "Content-Type": contentType,
  });

  if (declaredLength !== null) {
    headers.set("Content-Length", declaredLength);
  }

  try {
    const upstream = await fetch(
      `${backendBaseUrl()}/api/v1/uploads`,
      {
        method: "POST",
        headers,
        body: limitedBody,
        cache: "no-store",
        signal: AbortSignal.timeout(120000),
        duplex: "half",
      } as RequestInit & { duplex: "half" },
    );

    const text = await upstream.text();

    let payload: unknown;

    try {
      payload = text ? JSON.parse(text) : {};
    } catch {
      payload = {
        detail: "The backend returned an invalid upload response.",
      };
    }

    return NextResponse.json(payload, {
      status: upstream.status,
      headers: noStoreHeaders(),
    });
  } catch {
    if (exceededLimit) {
      return NextResponse.json(
        { detail: "Upload request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }

    return NextResponse.json(
      { detail: "Upload could not reach the conversion backend." },
      { status: 502, headers: noStoreHeaders() },
    );
  }
}

export async function proxyDownload(
  path: string,
): Promise<Response> {
  try {
    const upstream = await fetch(`${backendBaseUrl()}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(30000),
    });

    if (!upstream.ok) {
      const text = await upstream.text();

      let payload: unknown;

      try {
        payload = text ? JSON.parse(text) : {};
      } catch {
        payload = { detail: "Download is unavailable." };
      }

      return NextResponse.json(payload, {
        status: upstream.status,
        headers: noStoreHeaders(),
      });
    }

    const headers = new Headers(noStoreHeaders());
    const contentType = upstream.headers.get("content-type");
    const contentDisposition = upstream.headers.get("content-disposition");

    if (contentType) {
      headers.set("Content-Type", contentType);
    }

    if (contentDisposition) {
      headers.set("Content-Disposition", contentDisposition);
    }

    return new Response(upstream.body, {
      status: upstream.status,
      headers,
    });
  } catch {
    return NextResponse.json(
      { detail: "The conversion backend is unavailable." },
      { status: 502, headers: noStoreHeaders() },
    );
  }
}

// Dedicated streaming proxy for multi-file PDF merge.
// Keeps the binary PDF response intact instead of parsing it as JSON.
export async function proxyPdfMerge(request: Request): Promise<Response> {
  const contentType = request.headers.get("content-type");

  if (!contentType?.toLowerCase().startsWith("multipart/form-data;")) {
    return NextResponse.json(
      { detail: "A multipart PDF upload is required." },
      { status: 415, headers: noStoreHeaders() },
    );
  }

  const declaredLength = request.headers.get("content-length");

  if (declaredLength !== null) {
    const parsedLength = Number(declaredLength);

    if (
      !Number.isSafeInteger(parsedLength) ||
      parsedLength < 0 ||
      parsedLength > MAX_REQUEST_BYTES
    ) {
      return NextResponse.json(
        { detail: "PDF merge request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }
  }

  if (!request.body) {
    return NextResponse.json(
      { detail: "PDF merge request body is empty." },
      { status: 400, headers: noStoreHeaders() },
    );
  }

  let exceededLimit = false;
  let streamedBytes = 0;

  const limitedBody = request.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        streamedBytes += chunk.byteLength;

        if (streamedBytes > MAX_REQUEST_BYTES) {
          exceededLimit = true;
          controller.error(new Error("PDF merge request too large."));
          return;
        }

        controller.enqueue(chunk);
      },
    }),
  );

  const headers = new Headers({
    "Content-Type": contentType,
  });

  if (declaredLength !== null) {
    headers.set("Content-Length", declaredLength);
  }

  try {
    const upstream = await fetch(
      `${backendBaseUrl()}/api/v1/pdf-tools/merge`,
      {
        method: "POST",
        headers,
        body: limitedBody,
        cache: "no-store",
        signal: AbortSignal.timeout(180000),
        duplex: "half",
      } as RequestInit & { duplex: "half" },
    );

    if (!upstream.ok) {
      const text = await upstream.text();
      let payload: unknown;

      try {
        payload = text ? JSON.parse(text) : {};
      } catch {
        payload = { detail: "PDF merge failed on the backend." };
      }

      return NextResponse.json(payload, {
        status: upstream.status,
        headers: noStoreHeaders(),
      });
    }

    if (!upstream.body) {
      return NextResponse.json(
        { detail: "The backend returned an empty PDF response." },
        { status: 502, headers: noStoreHeaders() },
      );
    }

    const responseHeaders = new Headers(noStoreHeaders());

    for (const name of [
      "content-type",
      "content-disposition",
      "content-length",
      "x-merged-page-count",
      "x-merged-file-count",
    ]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }

    return new Response(upstream.body, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch {
    if (exceededLimit) {
      return NextResponse.json(
        { detail: "PDF merge request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }

    return NextResponse.json(
      { detail: "PDF merge could not reach the conversion backend." },
      { status: 502, headers: noStoreHeaders() },
    );
  }
}


// Dedicated streaming proxy for the three PDF Split operations.
export async function proxyPdfSplit(
  request: Request,
  operation: "extract" | "ranges" | "every-page" | "compress",
): Promise<Response> {
  const endpointByOperation = {
    extract: "/api/v1/pdf-tools/split/extract",
    ranges: "/api/v1/pdf-tools/split/ranges",
    "every-page": "/api/v1/pdf-tools/split/every-page",
    compress: "/api/v1/pdf-tools/compress",
  } as const;

  const contentType = request.headers.get("content-type");

  if (!contentType?.toLowerCase().startsWith("multipart/form-data;")) {
    return NextResponse.json(
      { detail: "A multipart PDF upload is required." },
      { status: 415, headers: noStoreHeaders() },
    );
  }

  const declaredLength = request.headers.get("content-length");

  if (declaredLength !== null) {
    const parsedLength = Number(declaredLength);

    if (
      !Number.isSafeInteger(parsedLength) ||
      parsedLength < 0 ||
      parsedLength > MAX_REQUEST_BYTES
    ) {
      return NextResponse.json(
        { detail: "PDF split request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }
  }

  if (!request.body) {
    return NextResponse.json(
      { detail: "PDF split request body is empty." },
      { status: 400, headers: noStoreHeaders() },
    );
  }

  let exceededLimit = false;
  let streamedBytes = 0;

  const limitedBody = request.body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(chunk, controller) {
        streamedBytes += chunk.byteLength;

        if (streamedBytes > MAX_REQUEST_BYTES) {
          exceededLimit = true;
          controller.error(new Error("PDF split request too large."));
          return;
        }

        controller.enqueue(chunk);
      },
    }),
  );

  const headers = new Headers({
    "Content-Type": contentType,
  });

  if (declaredLength !== null) {
    headers.set("Content-Length", declaredLength);
  }

  try {
    const upstream = await fetch(
      `${backendBaseUrl()}${endpointByOperation[operation]}`,
      {
        method: "POST",
        headers,
        body: limitedBody,
        cache: "no-store",
        signal: AbortSignal.timeout(180000),
        duplex: "half",
      } as RequestInit & { duplex: "half" },
    );

    if (!upstream.ok) {
      const text = await upstream.text();
      let payload: unknown;

      try {
        payload = text ? JSON.parse(text) : {};
      } catch {
        payload = { detail: "PDF split failed on the backend." };
      }

      return NextResponse.json(payload, {
        status: upstream.status,
        headers: noStoreHeaders(),
      });
    }

    if (!upstream.body) {
      return NextResponse.json(
        { detail: "The backend returned an empty PDF split response." },
        { status: 502, headers: noStoreHeaders() },
      );
    }

    const responseHeaders = new Headers(noStoreHeaders());

    for (const name of [
      "content-type",
      "content-disposition",
      "content-length",
      "x-extracted-page-count",
      "x-split-file-count",
      "x-split-page-count",
    ]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }

    return new Response(upstream.body, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch {
    if (exceededLimit) {
      return NextResponse.json(
        { detail: "PDF split request exceeds the maximum allowed size." },
        { status: 413, headers: noStoreHeaders() },
      );
    }

    return NextResponse.json(
      { detail: "PDF split could not reach the conversion backend." },
      { status: 502, headers: noStoreHeaders() },
    );
  }
}
