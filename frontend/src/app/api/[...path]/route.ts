import { NextRequest, NextResponse } from "next/server";

const ALLOWED_BACKEND_PATHS = new Set([
  "health",
  "languages",
  "ocr/extract",
  "translate",
  "integrations/bhashini/status",
]);

const DEFAULT_MAX_PROXY_BODY_BYTES = 11 * 1024 * 1024; // 10 MB file + multipart envelope
const DEFAULT_MAX_PROXY_JSON_BYTES = 256 * 1024; // 256 KB for JSON endpoints
const PROXY_TIMEOUT_MS = 45_000;

function getBackendInternalUrl(): string {
  const raw =
    process.env.BACKEND_INTERNAL_URL ||
    process.env.API_PROXY_TARGET ||
    "http://127.0.0.1:8000";
  return raw.trim().replace(/\/+$/, "").replace(/\/api$/, "");
}

function getMaxProxyBodyBytes(subPath: string): number {
  if (subPath === "ocr/extract") {
    const raw = Number(process.env.MAX_PROXY_BODY_BYTES);
    if (Number.isFinite(raw) && raw > 0) {
      return Math.floor(raw);
    }
    return DEFAULT_MAX_PROXY_BODY_BYTES;
  }
  const rawJson = Number(process.env.MAX_PROXY_JSON_BYTES);
  if (Number.isFinite(rawJson) && rawJson > 0) {
    return Math.floor(rawJson);
  }
  return DEFAULT_MAX_PROXY_JSON_BYTES;
}

async function readBoundedRequestBody(
  request: NextRequest,
  maxBytes: number
): Promise<Uint8Array | null> {
  const contentLengthHeader = request.headers.get("content-length");
  if (contentLengthHeader) {
    const parsedLength = Number(contentLengthHeader);
    if (!Number.isFinite(parsedLength) || parsedLength < 0) {
      throw new ResponseError("Invalid Content-Length header.", 400);
    }
    if (parsedLength > maxBytes) {
      throw new ResponseError(
        "Request exceeds the maximum allowed upload envelope (~10 MB + multipart overhead).",
        413
      );
    }
  }

  if (!request.body) {
    return null;
  }

  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      if (!value) {
        continue;
      }
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel();
        throw new ResponseError(
          "Request exceeds the maximum allowed upload envelope (~10 MB + multipart overhead).",
          413
        );
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }

  const combined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return combined;
}

class ResponseError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function forwardToBackend(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await context.params;
  const subPath = (path || []).join("/");

  if (!ALLOWED_BACKEND_PATHS.has(subPath)) {
    return NextResponse.json(
      { detail: { message: "API endpoint not found." } },
      { status: 404 }
    );
  }

  const backendBase = getBackendInternalUrl();
  const targetUrl = `${backendBase}/api/${subPath}${request.nextUrl.search}`;

  let bodyBytes: Uint8Array | null = null;
  if (request.method !== "GET" && request.method !== "HEAD") {
    try {
      bodyBytes = await readBoundedRequestBody(request, getMaxProxyBodyBytes(subPath));
    } catch (err) {
      if (err instanceof ResponseError) {
        return NextResponse.json(
          { detail: { message: err.message } },
          { status: err.status }
        );
      }
      throw err;
    }
  }

  const forwardHeaders = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) {
    forwardHeaders.set("content-type", contentType);
  }
  const accept = request.headers.get("accept");
  if (accept) {
    forwardHeaders.set("accept", accept);
  }

  // Only pass forwarded IP headers when Next.js itself sits behind a trusted ingress proxy.
  if (process.env.TRUST_UPSTREAM_PROXY === "true") {
    const forwardedFor = request.headers.get("x-forwarded-for");
    if (forwardedFor) {
      forwardHeaders.set("x-forwarded-for", forwardedFor);
    }
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PROXY_TIMEOUT_MS);

  try {
    const upstream = await fetch(targetUrl, {
      method: request.method,
      headers: forwardHeaders,
      body: bodyBytes ? Buffer.from(bodyBytes) : undefined,
      cache: "no-store",
      signal: controller.signal,
    });

    const responseHeaders = new Headers();
    for (const headerName of [
      "content-type",
      "retry-after",
      "x-ratelimit-limit",
      "x-ratelimit-remaining",
    ]) {
      const val = upstream.headers.get(headerName);
      if (val) {
        responseHeaders.set(headerName, val);
      }
    }
    responseHeaders.set("cache-control", "no-store");

    const responseBuffer = await upstream.arrayBuffer();
    return new NextResponse(responseBuffer, {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return NextResponse.json(
        { detail: { message: "Backend API proxy request timed out." } },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        detail: {
          message:
            "Unable to reach the IndicLens backend service via the server proxy.",
        },
      },
      { status: 502 }
    );
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  return forwardToBackend(request, context);
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  return forwardToBackend(request, context);
}
