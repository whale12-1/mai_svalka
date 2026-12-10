import { Link } from "react-router-dom";
import { ExternalLink, FileText, Sparkles, UserRound } from "lucide-react";
import type { AiArticleRef, AiContext, AiSourceItem, AiTeacherRef } from "../api";

/**
 * Общий рендер ответа ИИ: текст без markdown-библиотек, кликабельные источники
 * (`source_items` → `/m/:id`) и преподаватели (`teachers` → `/teachers/:id`).
 * Используется на главной (`AiSearchWidget`) и на полноэкранном `/ai`.
 */

const PROVIDER_LABELS: Record<string, string> = {
  deepseek: "DeepSeek",
  gigachat: "GigaChat",
};

export function providerLabel(provider?: string | null): string | null {
  if (!provider) return null;
  return PROVIDER_LABELS[provider.toLowerCase()] ?? provider;
}

const CONTEXT_LABELS: Record<string, string> = {
  institute_id: "Институт",
  subject_id: "Предмет",
  teacher_id: "Преподаватель",
  material_type: "Тип материала",
};

const FALLBACK_LABELS: Record<string, string> = {
  without_type: "контекст расширен: без фильтра по типу",
  without_institute: "контекст расширен: без фильтра по институту",
  teacher_only: "контекст сужен до преподавателя",
  subject_only: "контекст сужен до предмета",
  global: "контекст расширен до всей библиотеки",
};

/** `**жирный**` внутри строки → `<strong>` (без dangerouslySetInnerHTML). */
function InlineText({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g).filter((part) => part !== "");
  return (
    <>
      {parts.map((part, index) =>
        part.startsWith("**") && part.endsWith("**") ? (
          <strong key={index} className="font-semibold text-ink">
            {part.slice(2, -2)}
          </strong>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </>
  );
}

/** Абзацы, списки и `###`-заголовки — чистый рендер текста LLM. */
export function RichText({ text }: { text: string }) {
  const blocks = (text ?? "")
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter(Boolean);

  if (blocks.length === 0) return null;

  return (
    <div className="space-y-3 text-sm leading-relaxed text-ink">
      {blocks.map((block, blockIndex) => {
        const isHeading = /^#{1,6}\s+/.test(block);
        if (isHeading) {
          return (
            <p
              key={blockIndex}
              className="pt-1 font-mono text-[11px] uppercase tracking-[0.12em] text-cyan"
            >
              <InlineText text={block.replace(/^#{1,6}\s+/, "")} />
            </p>
          );
        }

        const lines = block
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean);
        const isList =
          lines.length > 0 && lines.every((line) => /^([-*•]|\d+[.)])\s+/.test(line));

        if (isList) {
          return (
            <ul key={blockIndex} className="list-disc space-y-1 pl-5 marker:text-cyan">
              {lines.map((line, lineIndex) => (
                <li key={lineIndex}>
                  <InlineText text={line.replace(/^([-*•]|\d+[.)])\s+/, "")} />
                </li>
              ))}
            </ul>
          );
        }

        return (
          <p key={blockIndex} className="whitespace-pre-wrap">
            <InlineText text={block} />
          </p>
        );
      })}
    </div>
  );
}


/** Источники ответа: с `id` — ссылки на `/m/:id`, без — просто плашки с названием. */
export function SourceChips({
  items,
  titles = [],
}: {
  items?: AiSourceItem[];
  titles?: string[];
}) {
  const linked = items ?? [];

  if (linked.length === 0 && titles.length === 0) return null;

  return (
    <div>
      <p className="tech-kicker mb-2">Источники</p>
      <div className="flex flex-wrap gap-2">
        {linked.length > 0
          ? linked.map((item) => (
              <Link
                key={item.id}
                to={`/m/${item.id}`}
                className="tech-badge max-w-full border-line bg-surface-2 text-ink-muted transition-colors hover:border-cyan/50 hover:text-cyan"
                title={item.title}
              >
                <FileText size={12} className="shrink-0" />
                <span className="max-w-[22rem] truncate normal-case">{item.title}</span>
              </Link>
            ))
          : titles.map((title) => (
              <span
                key={title}
                className="tech-badge max-w-full border-line bg-surface-2 text-ink-muted"
                title={title}
              >
                <FileText size={12} className="shrink-0" />
                <span className="max-w-[22rem] truncate normal-case">{title}</span>
              </span>
            ))}
      </div>
    </div>
  );
}

/** Преподаватели из ответа: кликабельные чипсы с кодом кафедры. */
export function TeacherChips({ teachers }: { teachers: AiTeacherRef[] }) {
  if (teachers.length === 0) return null;

  return (
    <div>
      <p className="tech-kicker mb-2">Найденные преподаватели</p>
      <div className="flex flex-wrap gap-2">
        {teachers.map((teacher) => (
          <Link
            key={teacher.id}
            to={`/teachers/${teacher.id}`}
            className="tech-badge border-ai/40 bg-ai/10 text-ink transition-colors hover:border-ai/80 hover:bg-ai/15"
            title={
              teacher.aliases.length > 0 ? `Прозвища: ${teacher.aliases.join(", ")}` : undefined
            }
          >
            <UserRound size={12} className="shrink-0 text-ai" />
            <span className="normal-case">{teacher.full_name}</span>
            {teacher.department_code && (
              <span className="normal-case text-ink-dim">· Каф. {teacher.department_code}</span>
            )}
            {teacher.aliases.length > 0 && (
              <span className="normal-case text-ai">«{teacher.aliases[0]}»</span>
            )}
          </Link>
        ))}
      </div>
    </div>
  );
}

/** Статьи базы знаний (внешние ссылки). */
export function KnowledgeArticleChips({ articles }: { articles: AiArticleRef[] }) {
  if (articles.length === 0) return null;

  return (
    <div>
      <p className="tech-kicker mb-2">Статьи базы знаний</p>
      <div className="flex flex-wrap gap-2">
        {articles.map((article) => (
          <a
            key={article.id}
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            className="tech-badge max-w-full border-line bg-surface-2 text-ink-muted transition-colors hover:border-cyan/50 hover:text-cyan"
          >
            <ExternalLink size={11} className="shrink-0" />
            <span className="max-w-[22rem] truncate normal-case">{article.title}</span>
          </a>
        ))}
      </div>
    </div>
  );
}

export function ProviderBadge({ provider }: { provider?: string | null }) {
  const label = providerLabel(provider);
  if (!label) return null;
  return (
    <span className="tech-badge border-ai/40 bg-ai/10 text-ai">
      <Sparkles size={11} />
      {label}
    </span>
  );
}

/** Применённый контекст + индикатор расширения (`context_fallback`). */
export function ContextBadges({
  applied,
  fallback,
}: {
  applied?: AiContext;
  fallback?: string;
}) {
  const chips = Object.entries(applied ?? {}).filter(
    ([, value]) => value !== null && value !== undefined && value !== "",
  ) as [string, string | number][];
  const fallbackLabel = fallback && fallback !== "none" ? FALLBACK_LABELS[fallback] : null;

  if (chips.length === 0 && !fallbackLabel) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chips.map(([key, value]) => (
        <span key={key} className="tech-badge border-line bg-surface-2 text-ink-muted">
          <span className="normal-case">{CONTEXT_LABELS[key] ?? key}</span>
          <span className="text-cyan">{String(value)}</span>
        </span>
      ))}
      {fallbackLabel && (
        <span className="tech-badge border-signal-amber/40 bg-signal-amber/10 text-signal-amber">
          <span className="normal-case">{fallbackLabel}</span>
        </span>
      )}
    </div>
  );
}
