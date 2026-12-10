/**
 * Типизированный слой API (MAI Aerospace UI).
 *
 * Все запросы идут через `request<T>()`:
 *  * `credentials: 'include'` — анонимная HttpOnly-cookie `anon_token`;
 *  * строгая проверка `res.ok` + разбор FastAPI `detail` (строка | массив Pydantic);
 *  * `AbortError` пробрасывается как есть (вызывающий код его игнорирует);
 *  * любая ветка ошибки — `ApiError(status, message)`, а не «тихий» JSON `{detail}`.
 *
 * Типы повторяют backend/app/schemas.py и backend/app/schemas_knowledge.py.
 */

export type MaterialType =
  | "lecture"
  | "lab"
  | "homework"
  | "coursework"
  | "exam"
  | "test"
  | "report"
  | "other";

export type MaterialStatus = "ready" | "processing" | "failed";

export interface MaterialListItem {
  id: number;
  title: string;
  teacher: string;
  discipline: string;
  type: MaterialType | string;
  tags: string[];
  score: number;
  created_at: string;
  institute: string;
  course: number | null;
  downloads: number;
  status: MaterialStatus | string;
}

export interface MaterialPage {
  items: MaterialListItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface SearchResponse extends MaterialPage {
  message?: string | null;
}

export interface MaterialFile {
  id: number;
  filename: string;
  size: number;
  mime_type: string;
  /** Относительный URL вида `/api/materials/download/<key>`. */
  url: string;
}

export interface Material {
  id: number;
  title: string;
  description: string;
  discipline: string;
  institute: string;
  course: number | null;
  semester: number | null;
  teacher: string;
  type: MaterialType | string;
  tags: string[];
  score: number;
  views: number;
  downloads: number;
  created_at: string;
  institute_id: number | null;
  subject_id: number | null;
  teacher_id: number | null;
  status: MaterialStatus | string;
  error_message: string | null;
  updated_at: string | null;
  files: MaterialFile[];
}

export interface Institute {
  id: number;
  number: number;
  name: string;
  short_name: string | null;
}

export interface Subject {
  id: number;
  canonical_name: string;
  aliases: string[];
  department_id: number | null;
}

export interface TreeInstitute extends Institute {
  departments_count: number;
  subjects_count: number;
  teachers_count: number;
  materials_count: number;
}

export interface AiTeacherRef {
  id: number;
  full_name: string;
  aliases: string[];
}

export interface AiArticleRef {
  id: number;
  title: string;
  url: string;
}

/** `GET /search/ai`: `sources` — только названия документов (id бэкенд не отдаёт). */
export interface AiSearchResponse {
  answer: string;
  llm_provider: string | null;
  sources: string[];
  teachers: AiTeacherRef[];
  knowledge_articles: AiArticleRef[];
  applied_context?: Record<string, number | null>;
  requested_context?: Record<string, number | null>;
  context_fallback?: string;
}

export interface Post {
  id: number;
  content: string;
  created_at: string;
}

export interface Thread {
  id: number;
  title: string;
  category: string;
  created_at: string;
  updated_at: string;
  posts: Post[];
}

export interface MaterialsQuery {
  q?: string;
  status?: string;
  type?: string;
  institute_id?: number | string | null;
  subject_id?: number | string | null;
  page?: number;
  page_size?: number;
  course?: number | string | null;
}

export interface SearchQuery {
  discipline?: string;
  type?: string;
  course?: number | string | null;
  institute?: string;
  semester?: number | string | null;
  teacher?: string;
  page?: number;
  page_size?: number;
}

export interface AiQuery {
  q: string;
  institute_id?: number | string | null;
  subject_id?: number | string | null;
  teacher_id?: number | string | null;
  material_type?: string;
}

export interface SubjectQuery {
  q?: string;
  department_code?: string;
  limit?: number;
}

export interface CreateThreadInput {
  title: string;
  category: string;
  first_post: string;
}

/** Ошибка API с HTTP-статусом (0 — сеть недоступна). */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Отмена запроса (AbortController) — не ошибка для UI. */
export function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

const API_PREFIX = "/api";

type QueryValue = string | number | boolean | null | undefined;

function toQuery(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null) continue;
    const text = String(value).trim();
    if (!text) continue;
    search.set(key, text);
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

async function extractDetail(res: Response): Promise<string> {
  const fallback = res.statusText?.trim() || `Ошибка ${res.status}`;
  try {
    const payload: unknown = await res.json();
    if (payload && typeof payload === "object" && "detail" in payload) {
      const detail = (payload as { detail: unknown }).detail;
      if (typeof detail === "string" && detail.trim()) return detail;
      if (Array.isArray(detail)) {
        const messages = detail
          .map((item) => {
            if (item && typeof item === "object" && "msg" in item) {
              return String((item as { msg: unknown }).msg);
            }
            return String(item);
          })
          .filter((message) => message.trim().length > 0);
        if (messages.length > 0) return messages.join("; ");
      }
    }
  } catch {
    // Ответ не JSON (например, HTML-страница) — остаётся текст статуса.
  }
  return fallback;
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  body?: BodyInit | null;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { headers, ...rest } = options;
  let res: Response;
  try {
    res = await fetch(`${API_PREFIX}${path}`, {
      credentials: "include",
      ...rest,
      headers: {
        Accept: "application/json",
        ...(headers as Record<string, string> | undefined),
      },
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(0, "Сервер недоступен. Проверьте соединение и попробуйте снова.");
  }

  if (!res.ok) {
    throw new ApiError(res.status, await extractDetail(res));
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

/** Добавляет `?download=true`, чтобы backend отдал файл как вложение (`attachment`). */
export function getDownloadUrl(fileUrl: string, forceDownload = true): string {
  if (!fileUrl) return fileUrl;
  if (!forceDownload) return fileUrl;

  const [base, hash] = fileUrl.split("#");
  if (/[?&]download=/.test(base)) {
    return fileUrl;
  }
  const separator = base.includes("?") ? "&" : "?";
  const url = `${base}${separator}download=true`;
  return hash ? `${url}#${hash}` : url;
}

// --- Материалы ---------------------------------------------------------------

export function getMaterials(params: MaterialsQuery = {}, signal?: AbortSignal): Promise<MaterialPage> {
  return request<MaterialPage>(`/materials${toQuery({ ...params })}`, { signal });
}

export function searchMaterials(
  q: string,
  params: SearchQuery = {},
  signal?: AbortSignal,
): Promise<SearchResponse> {
  return request<SearchResponse>(`/search${toQuery({ q, ...params })}`, { signal });
}

export function getMaterial(id: number, signal?: AbortSignal): Promise<Material> {
  return request<Material>(`/materials/${id}`, { signal });
}

export function uploadMaterial(formData: FormData): Promise<Material> {
  // Content-Type не задаём: браузер сам выставит multipart/form-data с boundary.
  return request<Material>("/materials", { method: "POST", body: formData });
}

// --- ИИ-поиск ---------------------------------------------------------------

export function askAi(params: AiQuery, signal?: AbortSignal): Promise<AiSearchResponse> {
  return request<AiSearchResponse>(`/search/ai${toQuery({ ...params })}`, { signal });
}

// --- Справочники ------------------------------------------------------------

export function getInstitutes(signal?: AbortSignal): Promise<Institute[]> {
  return request<Institute[]>("/directory/institutes", { signal });
}

export function getSubjects(params: SubjectQuery = {}, signal?: AbortSignal): Promise<Subject[]> {
  return request<Subject[]>(`/directory/subjects${toQuery({ ...params })}`, { signal });
}

export function getTreeInstitutes(signal?: AbortSignal): Promise<TreeInstitute[]> {
  return request<TreeInstitute[]>("/tree/institutes", { signal });
}

// --- Форум ------------------------------------------------------------------

export function getThreads(category?: string, signal?: AbortSignal): Promise<Thread[]> {
  const query = category ? `?category=${encodeURIComponent(category)}` : "";
  return request<Thread[]>(`/threads${query}`, { signal });
}

export function getThread(id: number, signal?: AbortSignal): Promise<Thread> {
  return request<Thread>(`/threads/${id}`, { signal });
}

export function createThread(data: CreateThreadInput): Promise<Thread> {
  return request<Thread>("/threads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export function createPost(threadId: number, content: string): Promise<Post> {
  return request<Post>(`/threads/${threadId}/posts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
}
