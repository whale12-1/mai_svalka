import { MessageSquare, UserSearch, Users, Workflow, type LucideIcon } from "lucide-react";

/** Единый словарь русских меток: никаких `other`/`new_subject` в интерфейсе. */

export interface BadgeMeta {
  label: string;
  /** Классы цветного бейджа (граница + фон + текст). */
  badge: string;
}

/** Порядок совпадает с `MATERIAL_TYPE_LABELS` в backend/app/services/material_types.py. */
const MATERIAL_TYPE_ORDER = [
  "lecture",
  "lab",
  "homework",
  "coursework",
  "exam",
  "test",
  "report",
  "other",
] as const;

export type MaterialTypeCode = (typeof MATERIAL_TYPE_ORDER)[number];

export const MATERIAL_TYPE_META: Record<MaterialTypeCode, BadgeMeta> = {
  lecture: { label: "Лекции", badge: "border-sky-400/30 bg-sky-400/10 text-sky-300" },
  lab: { label: "Лабы", badge: "border-emerald-400/30 bg-emerald-400/10 text-emerald-300" },
  homework: { label: "ДЗ", badge: "border-amber-400/30 bg-amber-400/10 text-amber-300" },
  coursework: { label: "Курсовая", badge: "border-violet-400/30 bg-violet-400/10 text-violet-300" },
  exam: { label: "Билеты", badge: "border-rose-400/30 bg-rose-400/10 text-rose-300" },
  test: { label: "РК / КР", badge: "border-orange-400/30 bg-orange-400/10 text-orange-300" },
  report: { label: "Отчёт", badge: "border-teal-400/30 bg-teal-400/10 text-teal-300" },
  other: { label: "Пособие", badge: "border-slate-400/30 bg-slate-400/10 text-slate-300" },
};

export interface MaterialTypeOption {
  value: MaterialTypeCode;
  label: string;
}

export const MATERIAL_TYPE_OPTIONS: MaterialTypeOption[] = MATERIAL_TYPE_ORDER.map((value) => ({
  value,
  label: MATERIAL_TYPE_META[value].label,
}));

/** Мета типа материала; неизвестное значение не теряется, а показывается «как есть». */
export function materialTypeMeta(type?: string | null): BadgeMeta {
  const key = (type ?? "").trim().toLowerCase() as MaterialTypeCode;
  return MATERIAL_TYPE_META[key] ?? { label: type?.trim() || "Пособие", badge: MATERIAL_TYPE_META.other.badge };
}

export type MaterialStatusCode = "ready" | "processing" | "failed";

export const MATERIAL_STATUS_META: Record<MaterialStatusCode, BadgeMeta> = {
  ready: { label: "Готов", badge: "border-emerald-400/30 bg-emerald-400/10 text-emerald-300" },
  processing: { label: "Индексация…", badge: "border-amber-400/30 bg-amber-400/10 text-amber-300" },
  failed: { label: "Ошибка", badge: "border-signal-red/40 bg-signal-red/10 text-signal-red" },
};

export function materialStatusMeta(status?: string | null): BadgeMeta | null {
  const key = (status ?? "").trim().toLowerCase() as MaterialStatusCode;
  return MATERIAL_STATUS_META[key] ?? null;
}

/** Технические заглушки бэкенда, которые нельзя показывать пользователю. */
const TECHNICAL_DISCIPLINES = new Set(["new_subject", "new subject", "new-subject", "none", "null"]);

/**
 * Название предмета для UI. `null` → бейдж не рендерим вовсе
 * (в БД встречается техническое `new_subject`).
 */
export function formatDiscipline(name?: string | null): string | null {
  const value = (name ?? "").trim();
  if (!value) return null;
  if (TECHNICAL_DISCIPLINES.has(value.toLowerCase())) return null;
  return value;
}

export interface ForumCategory {
  id: string;
  label: string;
  short: string;
  code: string;
  description: string;
  /** Класс цвета плитки из index.css. */
  tile: "tile-cyan" | "tile-violet" | "tile-orange" | "tile-emerald";
  icon: LucideIcon;
}

/** Единственный источник правды по разделам форума (было продублировано в 2 страницах). */
export const FORUM_CATEGORIES: ForumCategory[] = [
  {
    id: "free",
    label: "Свободное общение",
    short: "ОБЩЕНИЕ",
    code: "01",
    description: "Обсуждения обо всём",
    tile: "tile-cyan",
    icon: MessageSquare,
  },
  {
    id: "teachers",
    label: "Преподаватели",
    short: "ПРЕПОДАВАТЕЛИ",
    code: "02",
    description: "Вопросы и отзывы",
    tile: "tile-violet",
    icon: UserSearch,
  },
  {
    id: "solutions",
    label: "Разбор решений",
    short: "РАЗБОР РЕШЕНИЙ",
    code: "03",
    description: "Задачи вместе",
    tile: "tile-orange",
    icon: Workflow,
  },
  {
    id: "specific_people",
    label: "Конкретные люди",
    short: "ЛЮДИ",
    code: "04",
    description: "Поиск и обсуждения",
    tile: "tile-emerald",
    icon: Users,
  },
];

export function forumCategoryById(id?: string | null): ForumCategory | undefined {
  return FORUM_CATEGORIES.find((category) => category.id === id);
}

/** Человеческий размер файла: байты → КБ → МБ. */
export function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes < 1) return "—";
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

/** Дата в формате ru-RU (только дата). */
export function formatDate(iso?: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric" });
}

/** Дата и время в формате ru-RU. */
export function formatDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
