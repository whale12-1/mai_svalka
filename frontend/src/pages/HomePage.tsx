import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Database,
  Library,
  MessagesSquare,
  Network,
  Search,
  Sparkles,
  UserRound,
} from "lucide-react";
import AiSearchWidget, { type AiSearchWidgetHandle } from "../components/AiSearchWidget";
import { getTreeInstitutes, isAbortError } from "../api";

interface Stats {
  institutes: number;
  teachers: number;
}

/** Фолбэк совпадает с фактическими данными стенда (Фаза 4.2). */
const FALLBACK_STATS: Stats = { institutes: 12, teachers: 288 };

const ENTRIES = [
  {
    code: "01",
    title: "Дерево МАИ",
    description:
      "Институт → предмет → преподаватель. Весь учебный граф МАИ со счётчиками кафедр и материалов.",
    to: "/tree",
    action: "Открыть дерево",
    icon: Network,
    accent: "border-t-cyan",
  },
  {
    code: "02",
    title: "Преподаватели и досье",
    description:
      "286+ досье: требования, стиль преподавания, советы к экзамену и студенческие прозвища.",
    to: "/teachers",
    action: "Открыть каталог",
    icon: UserRound,
    accent: "border-t-ai",
  },
  {
    code: "03",
    title: "Библиотека",
    description:
      "Методички, лабораторные и пособия кафедр МАИ — с фильтрами по институту и предмету.",
    to: "/library",
    action: "Открыть библиотеку",
    icon: Library,
    accent: "border-t-mai",
  },
  {
    code: "04",
    title: "Форум студентов",
    description:
      "Разборы решений, вопросы по преподавателям и обмен опытом в четырёх разделах.",
    to: "/forum",
    action: "Перейти на форум",
    icon: MessagesSquare,
    accent: "border-t-signal-emerald",
  },
];

export default function HomePage() {
  const widgetRef = useRef<AiSearchWidgetHandle | null>(null);
  const [stats, setStats] = useState<Stats>(FALLBACK_STATS);

  useEffect(() => {
    const controller = new AbortController();
    getTreeInstitutes(controller.signal)
      .then((institutes) => {
        const teachers = institutes.reduce((sum, item) => sum + (item.teachers_count ?? 0), 0);
        setStats({ institutes: institutes.length, teachers });
      })
      .catch((error) => {
        if (!isAbortError(error)) {
          console.warn("[home] живые счётчики недоступны, используем фолбэк", error);
        }
      });
    return () => controller.abort();
  }, []);

  return (
    <div className="mx-auto max-w-[1440px] px-5 pb-20 sm:px-8">
      <section className="hero-section">
        <div className="hero-copy">
          <p className="tech-kicker flex items-center">
            <span className="status-dot" />
            ЦИФРОВАЯ СРЕДА СТУДЕНТОВ МАИ
          </p>
          <h1 className="hero-title">
            ТВОЯ УЧЁБА.
            <br />
            <span>ТВОЯ ТЕРРИТОРИЯ.</span>
          </h1>
          <p className="hero-description">
            Материалы, решения и знания — в одном месте. Находи нужное по методичкам МАИ,
            спрашивай ИИ по досье преподавателей и делись своим.
          </p>

          <div className="mt-8 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => widgetRef.current?.focus("files")}
              className="tech-btn-primary"
            >
              <Search size={15} />
              Найти материал
              <ArrowRight size={15} />
            </button>
            <button
              type="button"
              onClick={() => widgetRef.current?.focus("ai")}
              className="inline-flex items-center justify-center gap-2 rounded-[3px] border border-ai/40 bg-ai/5 px-4 py-2.5 text-sm font-semibold text-ai transition-colors hover:border-ai/70 hover:bg-ai/10"
            >
              <Sparkles size={15} />
              Спросить ИИ
            </button>
          </div>

          <div className="hero-meta">
            <div>
              <strong>{stats.institutes}</strong>
              <span>ИНСТИТУТОВ</span>
            </div>
            <div>
              <strong>{stats.teachers}</strong>
              <span>ПРЕПОДАВАТЕЛЕЙ</span>
            </div>
            <div>
              <strong className="flex items-center gap-1.5">
                <Database size={14} className="text-cyan" />
                PDF &amp; RAG
              </strong>
              <span>РЕАЛЬНАЯ БАЗА</span>
            </div>
          </div>
        </div>

        <div className="hero-visual" aria-label="Неоновое изображение самолёта с гербом МАИ">
          <img
            src="/su57-hero.png"
            alt="Су-57 в неоновой сине-красной цифровой визуализации с гербом МАИ"
            loading="eager"
            decoding="async"
          />
          <div className="visual-vignette" />
          <span className="visual-cross cross-one">＋</span>
          <span className="visual-cross cross-two">＋</span>
          <span className="visual-index">МАИ / 01</span>
          <span className="visual-caption">
            ENGINEERED FOR
            <br />
            THE NEXT GENERATION
          </span>
        </div>
      </section>

      <section className="mx-auto mt-14 w-full max-w-[1000px]">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="tech-kicker">02 / ПОИСК ПО БАЗЕ</p>
            <h2 className="mt-2 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
              Найди то, что нужно
            </h2>
          </div>
          <p className="max-w-xs text-xs leading-relaxed text-ink-muted sm:text-right">
            Лекции, лабораторные, конспекты
            <br />
            и ответы по досье преподавателей.
          </p>
        </div>
        <AiSearchWidget ref={widgetRef} />
      </section>

      <section className="mt-14 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {ENTRIES.map((entry) => {
          const Icon = entry.icon;
          return (
            <Link
              key={entry.to}
              to={entry.to}
              className={`tech-card group flex flex-col border-t-2 p-5 ${entry.accent}`}
            >
              <span className="flex items-center justify-between">
                <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-dim">
                  {entry.code} / РАЗДЕЛ
                </span>
                <Icon size={17} className="text-cyan" />
              </span>
              <span className="mt-4 text-base font-bold text-ink">{entry.title}</span>
              <span className="mt-2 flex-1 text-xs leading-relaxed text-ink-muted">
                {entry.description}
              </span>
              <span className="mt-4 inline-flex items-center gap-1.5 text-xs font-semibold text-cyan transition-transform group-hover:translate-x-0.5">
                {entry.action}
                <ArrowRight size={13} />
              </span>
            </Link>
          );
        })}
      </section>
    </div>
  );
}
