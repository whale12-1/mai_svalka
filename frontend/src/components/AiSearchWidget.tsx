import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ExternalLink, FileText, Search, Sparkles, UserRound } from "lucide-react";
import {
  askAi,
  getMaterials,
  isAbortError,
  type AiSearchResponse,
  type MaterialListItem,
} from "../api";
import { AiAnswerSkeleton, MaterialListSkeleton } from "./Skeleton";
import MaterialCard from "./MaterialCard";
import { useToast } from "./ToastProvider";

export type AiWidgetMode = "files" | "ai";

export interface AiSearchWidgetHandle {
  /** Прокрутить к виджету, переключить режим и сфокусировать ввод. */
  focus: (mode?: AiWidgetMode) => void;
}

const PREVIEW_LIMIT = 6;

const EXAMPLES = [
  "Кто такой светлый джедай?",
  "Лабораторные работы по физике, часть 1",
  "Паттерны проектирования сложных систем",
];

const PROVIDER_LABELS: Record<string, string> = {
  deepseek: "DeepSeek",
  gigachat: "GigaChat",
};

function providerLabel(provider: string | null): string | null {
  if (!provider) return null;
  return PROVIDER_LABELS[provider.toLowerCase()] ?? provider;
}

/** Абзацы и простые списки из текста ответа (без markdown-парсера). */
function AnswerText({ text }: { text: string }) {
  const blocks = text
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter(Boolean);

  if (blocks.length === 0) return null;

  return (
    <div className="space-y-3 text-sm leading-relaxed text-ink">
      {blocks.map((block, blockIndex) => {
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
                <li key={lineIndex}>{line.replace(/^([-*•]|\d+[.)])\s+/, "")}</li>
              ))}
            </ul>
          );
        }

        return (
          <p key={blockIndex} className="whitespace-pre-wrap">
            {block}
          </p>
        );
      })}
    </div>
  );
}

export interface AiSearchWidgetProps {
  /** id для anchor-ссылок. */
  id?: string;
}

const AiSearchWidget = forwardRef<AiSearchWidgetHandle, AiSearchWidgetProps>(
  function AiSearchWidget({ id = "ai-widget" }, ref) {
    const [mode, setMode] = useState<AiWidgetMode>("files");
    const [query, setQuery] = useState("");
    const [loading, setLoading] = useState(false);
    const [searched, setSearched] = useState(false);
    const [items, setItems] = useState<MaterialListItem[]>([]);
    const [answer, setAnswer] = useState<AiSearchResponse | null>(null);

    const rootRef = useRef<HTMLDivElement | null>(null);
    const inputRef = useRef<HTMLInputElement | null>(null);
    const controllerRef = useRef<AbortController | null>(null);
    const toast = useToast();

    useImperativeHandle(
      ref,
      () => ({
        focus: (nextMode?: AiWidgetMode) => {
          if (nextMode) {
            setMode(nextMode);
            setAnswer(null);
            setItems([]);
            setSearched(false);
          }
          rootRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
          window.setTimeout(() => inputRef.current?.focus(), 280);
        },
      }),
      [],
    );

    // Отменяем висящий запрос при размонтировании (StrictMode в dev монтирует дважды).
    useEffect(() => () => controllerRef.current?.abort(), []);

    const run = useCallback(
      async (rawQuery: string, nextMode: AiWidgetMode) => {
        const q = rawQuery.trim();

        controllerRef.current?.abort();
        setAnswer(null);
        setItems([]);
        setSearched(false);

        if (!q) {
          setSearched(true);
          toast.info("Введите запрос — например, «лабораторные по физике».");
          inputRef.current?.focus();
          return;
        }

        const controller = new AbortController();
        controllerRef.current = controller;
        setLoading(true);

        try {
          if (nextMode === "ai") {
            const response = await askAi({ q }, controller.signal);
            setAnswer(response);
          } else {
            const page = await getMaterials({ q, page_size: PREVIEW_LIMIT }, controller.signal);
            setItems(page.items);
          }
          setSearched(true);
        } catch (error) {
          if (isAbortError(error)) return;
          toast.error(error instanceof Error ? error.message : "Не удалось выполнить запрос");
          setSearched(true);
        } finally {
          if (controllerRef.current === controller) {
            controllerRef.current = null;
            setLoading(false);
          }
        }
      },
      [toast],
    );

    const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      void run(query, mode);
    };

    const switchMode = (nextMode: AiWidgetMode) => {
      if (nextMode === mode) return;
      controllerRef.current?.abort();
      controllerRef.current = null;
      setMode(nextMode);
      setAnswer(null);
      setItems([]);
      setSearched(false);
      setLoading(false);
    };

    const handleExample = (example: string) => {
      setQuery(example);
      setMode("ai");
      void run(example, "ai");
    };

    const provider = providerLabel(answer?.llm_provider ?? null);
    const showEmptyState =
      !loading && searched && (mode === "ai" ? !answer : items.length === 0);

    return (
      <div id={id} ref={rootRef} className="scroll-mt-24">
        <div className="tech-panel p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
            <div className="flex flex-wrap gap-1" role="tablist" aria-label="Режим поиска">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "files"}
                onClick={() => switchMode("files")}
                className={`inline-flex items-center gap-2 border px-3 py-2 font-mono text-[11px] uppercase tracking-[0.1em] transition-colors ${
                  mode === "files"
                    ? "border-line-strong bg-surface-2 text-ink"
                    : "border-transparent text-ink-dim hover:text-ink"
                }`}
              >
                <Search size={14} />
                Поиск по файлам
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "ai"}
                onClick={() => switchMode("ai")}
                className={`inline-flex items-center gap-2 border px-3 py-2 font-mono text-[11px] uppercase tracking-[0.1em] transition-colors ${
                  mode === "ai"
                    ? "border-ai/50 bg-ai/10 text-ai"
                    : "border-transparent text-ink-dim hover:text-ink"
                }`}
              >
                <Sparkles size={14} />
                Спросить ИИ
              </button>
            </div>
            <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-dim">
              RAG · методички + досье МАИ
            </span>
          </div>

          <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              <Search
                size={16}
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-dim"
              />
              <input
                ref={inputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="tech-input pl-9"
                placeholder={
                  mode === "ai"
                    ? "Спросите про преподавателя, предмет или методичку…"
                    : "Например: лабораторная по матанализу…"
                }
                aria-label="Поисковый запрос"
                autoComplete="off"
              />
            </div>
            <button type="submit" disabled={loading} className="tech-btn-primary shrink-0">
              {mode === "ai" ? <Sparkles size={15} /> : <Search size={15} />}
              {loading ? "Ищем…" : mode === "ai" ? "Спросить ИИ" : "Найти"}
            </button>
          </form>

          {mode === "ai" && !answer && !loading && (
            <div className="mt-3 flex flex-wrap gap-2">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => handleExample(example)}
                  className="border border-line px-2.5 py-1.5 text-left font-mono text-[11px] text-ink-muted transition-colors hover:border-ai/50 hover:text-ink"
                >
                  «{example}»
                </button>
              ))}
            </div>
          )}

          <div className="mt-4">
            {loading && mode === "ai" && (
              <AiAnswerSkeleton status="Поиск по методичкам и досье МАИ…" />
            )}
            {loading && mode === "files" && <MaterialListSkeleton count={3} />}

            {!loading && mode === "files" && items.length > 0 && (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="tech-kicker">Найдено в библиотеке</span>
                  <Link
                    to={`/library?q=${encodeURIComponent(query.trim())}`}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-cyan transition-colors hover:text-ink"
                  >
                    Открыть все результаты в библиотеке
                    <ArrowRight size={13} />
                  </Link>
                </div>
                <div className="grid gap-2.5">
                  {items.map((item) => (
                    <MaterialCard key={item.id} item={item} />
                  ))}
                </div>
              </div>
            )}

            {!loading && mode === "ai" && answer && (
              <div className="tech-panel overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-4 py-2.5">
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ai">
                    AI RESPONSE
                  </span>
                  {provider && (
                    <span className="tech-badge border-ai/40 bg-ai/10 text-ai">{provider}</span>
                  )}
                </div>

                <div className="space-y-5 px-4 py-4">
                  <AnswerText text={answer.answer} />

                  {answer.sources.length > 0 && (
                    <div>
                      <p className="tech-kicker mb-2">Источники</p>
                      <div className="flex flex-wrap gap-2">
                        {answer.sources.map((source) => (
                          <span
                            key={source}
                            className="tech-badge max-w-full border-line bg-surface-2 text-ink-muted"
                          >
                            <FileText size={12} />
                            <span className="truncate normal-case">{source}</span>
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {answer.knowledge_articles.length > 0 && (
                    <div>
                      <p className="tech-kicker mb-2">Статьи базы знаний</p>
                      <div className="flex flex-wrap gap-2">
                        {answer.knowledge_articles.map((article) => (
                          <a
                            key={article.id}
                            href={article.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="tech-badge border-line bg-surface-2 text-ink-muted transition-colors hover:border-cyan/50 hover:text-cyan"
                          >
                            <ExternalLink size={11} />
                            <span className="truncate normal-case">{article.title}</span>
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {answer.teachers.length > 0 && (
                    <div>
                      <p className="tech-kicker mb-2">Найденные преподаватели</p>
                      <div className="flex flex-wrap gap-2">
                        {answer.teachers.map((teacher) => (
                          <span
                            key={teacher.id}
                            className="tech-badge border-line bg-surface-2 text-ink"
                          >
                            <UserRound size={12} className="text-cyan" />
                            <span className="normal-case">{teacher.full_name}</span>
                            {teacher.aliases.length > 0 && (
                              <span className="text-ink-dim normal-case">
                                · {teacher.aliases.join(", ")}
                              </span>
                            )}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {showEmptyState && (
              <div className="border border-dashed border-line px-4 py-6 text-center text-sm text-ink-muted">
                {mode === "ai"
                  ? "ИИ не нашёл информации по этому запросу. Попробуйте переформулировать."
                  : "Ничего не найдено. Попробуйте изменить запрос."}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  },
);

export default AiSearchWidget;
