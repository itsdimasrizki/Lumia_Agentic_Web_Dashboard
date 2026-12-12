export type PendingActionInfo = {
  status: "pending_confirmation";
  action_id: string;
  kind: string;
  summary: string;
  surface: string;
  expires_at: string;
};

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export class ETagConflictError extends ApiError {
  constructor(message = "ETag tidak cocok (konflik penulisan paralel)") {
    super(409, "conflict", message);
  }
}

export type ApiResponse<T> = {
  status: number;
  data: T;
  etag: string | null;
  pendingAction: PendingActionInfo | null;
};

export async function apiRequest<T = unknown>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    ifMatch?: string | null;
    headers?: Record<string, string>;
  } = {},
): Promise<ApiResponse<T>> {
  const headers: Record<string, string> = { ...(options.headers || {}) };
  if (options.ifMatch) {
    headers["If-Match"] = options.ifMatch;
  }
  let body: BodyInit | undefined;
  if (options.body !== undefined) {
    if (options.body instanceof FormData) {
      body = options.body;
    } else {
      headers["Content-Type"] = headers["Content-Type"] || "application/json";
      body = typeof options.body === 'string' ? options.body : JSON.stringify(options.body);
    }
  }

  const res = await fetch(path, {
    method: options.method || "GET",
    headers,
    body,
    cache: "no-store",
  });

  const etag = res.headers.get("etag");
  const text = await res.text();
  let parsed: any = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }

  if (res.status === 409) {
    throw new ETagConflictError(parsed?.error?.message || "ETag tidak cocok");
  }

  if (res.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('lumia:auth-required'));
  }
  if (!res.ok) {
    throw new ApiError(
      res.status,
      parsed?.error?.code || "internal",
      parsed?.error?.message || `HTTP ${res.status}`,
    );
  }

  const pendingAction =
    res.status === 202 && parsed?.status === "pending_confirmation"
      ? (parsed as PendingActionInfo)
      : null;

  return { status: res.status, data: parsed as T, etag, pendingAction };
}

export async function confirmAction(actionId: string) {
  return apiRequest<{ status: string; executed: boolean; result?: unknown }>(
    `/api/actions/${encodeURIComponent(actionId)}/confirm`,
    { method: "POST" },
  );
}

export async function rejectAction(actionId: string) {
  return apiRequest<{ status: string; executed: boolean }>(
    `/api/actions/${encodeURIComponent(actionId)}/reject`,
    { method: "POST" },
  );
}
