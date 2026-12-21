export type Role = "CLIENT" | "REVIEWER" | "ADMIN";
export type Status =
  | "DRAFT" | "SUBMITTED" | "IN_REVIEW" | "CHANGES_REQUESTED" | "COMPLETED" | "REJECTED";

export interface User { id: string; email: string; role: Role; active: boolean }
export interface Category { id: string; name: string; description: string; active: boolean }
export interface IntakeRequest {
  id: string; category_id: string; category_name: string; client_id: string;
  reviewer_id: string | null; title: string; description: string; status: Status;
  created_at: string; updated_at: string;
}
export interface Comment {
  id: string; author_id: string; body: string; internal: boolean; created_at: string;
}
export interface Attachment { id: string; filename: string; size: number }
export interface Audit {
  id: string; actor_id: string | null; target_id: string; action: string; created_at: string;
}
export interface Page<T> { items: T[]; total: number; limit: number; offset: number }

export const STATUS_NAMES: Record<Status, string> = {
  DRAFT: "Черновик",
  SUBMITTED: "Отправлена",
  IN_REVIEW: "На проверке",
  CHANGES_REQUESTED: "Нужны уточнения",
  COMPLETED: "Завершена",
  REJECTED: "Отклонена",
};
export const ROLE_NAMES: Record<Role, string> = {
  CLIENT: "Клиент",
  REVIEWER: "Проверяющий",
  ADMIN: "Администратор",
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: { field: string; message: string }[] = [],
  ) {
    super(message);
  }
}

// CSRF-токен живёт только в памяти; cookie сессии браузер отправляет сам.
let csrfToken: string | null = null;
let onSessionLost = () => {};

export function setSessionLostHandler(handler: () => void) {
  onSessionLost = handler;
}

export function forgetCsrf() {
  csrfToken = null;
}

async function send(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, { ...init, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "NETWORK", "Нет связи с сервером. Повторите попытку.");
  }
  if (response.ok) return response;
  // Прокси может ответить HTML или пустым телом (413, 502).
  const body = await response.json().catch(() => null);
  const error = new ApiError(
    response.status,
    body?.code ?? "HTTP_ERROR",
    body?.message ?? (response.status === 413 ? "Файл слишком большой" : "Ошибка сервера"),
    body?.fields,
  );
  if (error.code === "AUTH_REQUIRED" && path !== "/auth/me") onSessionLost();
  if (error.code === "CSRF_INVALID") forgetCsrf();
  throw error;
}

export async function get<T>(path: string): Promise<T> {
  return (await send(path, { method: "GET" })).json();
}

export async function mutate<T = void>(
  method: "POST" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  csrfToken ??= (await get<{ csrf_token: string }>("/auth/csrf")).csrf_token;
  const headers: Record<string, string> = { "X-CSRF-Token": csrfToken };
  let payload: BodyInit | undefined;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const response = await send(path, { method, headers, body: payload });
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export async function download(path: string, filename: string) {
  const blob = await (await send(path, { method: "GET" })).blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}
