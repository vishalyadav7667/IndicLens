import type {
  ApiErrorDetail,
  BhashiniStatusResponse,
  HealthResponse,
  LanguagesResponse,
  OCRResponse,
  TranslationRequest,
  TranslationResponse,
} from "@/types";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL?.trim().replace(/\/+$/, "") || "";

function buildApiUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE_URL}${normalizedPath}`;
}

function getUnreachableBackendMessage(): string {
  if (API_BASE_URL) {
    return `Unable to reach the IndicLens backend at ${API_BASE_URL}. Ensure the FastAPI server is running.`;
  }
  return "Unable to reach the IndicLens backend via the same-origin /api proxy. Ensure the FastAPI server is running.";
}

export class ApiClientError extends Error {
  status: number;
  detail?: string;

  constructor(message: string, status: number, detail?: string) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.detail = detail;
  }
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  try {
    const body = await response.json();
    const detailObj = body?.detail as ApiErrorDetail | string | undefined;
    if (typeof detailObj === "object" && detailObj !== null && "message" in detailObj) {
      return new ApiClientError(detailObj.message, response.status, detailObj.detail);
    }
    if (typeof detailObj === "string") {
      return new ApiClientError(detailObj, response.status);
    }
    if (typeof body?.message === "string") {
      return new ApiClientError(body.message, response.status);
    }
  } catch {
    // Fall through to status text
  }
  return new ApiClientError(
    response.statusText || `Request failed with status ${response.status}`,
    response.status
  );
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(buildApiUrl(path), {
      ...init,
      headers: {
        Accept: "application/json",
        ...init?.headers,
      },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(getUnreachableBackendMessage(), 0);
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as T;
}

export async function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export async function fetchLanguages(): Promise<LanguagesResponse> {
  return requestJson<LanguagesResponse>("/api/languages");
}

export async function fetchBhashiniStatus(): Promise<BhashiniStatusResponse> {
  return requestJson<BhashiniStatusResponse>("/api/integrations/bhashini/status");
}

export async function extractTextFromImage(
  file: File,
  sourceLanguage: string,
  signal?: AbortSignal
): Promise<OCRResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("source_language", sourceLanguage);

  let response: Response;
  try {
    response = await fetch(buildApiUrl("/api/ocr/extract"), {
      method: "POST",
      body: formData,
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiClientError(getUnreachableBackendMessage(), 0);
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as OCRResponse;
}

export async function translateText(
  payload: TranslationRequest,
  signal?: AbortSignal
): Promise<TranslationResponse> {
  return requestJson<TranslationResponse>("/api/translate", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
    signal,
  });
}
