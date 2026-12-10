import { Link } from "react-router-dom";
import { ArrowUpRight, Download, FileText } from "lucide-react";
import type { MaterialCardItem } from "../api";
import { formatDiscipline, materialStatusMeta, materialTypeMeta } from "../lib/labels";

/** Единая карточка материала для главной, ИИ-виджета, `/library` и карточки преподавателя. */
export default function MaterialCard({ item }: { item: MaterialCardItem }) {
  const type = materialTypeMeta(item.type);
  const status = materialStatusMeta(item.status);
  const discipline = formatDiscipline(item.discipline);
  const institute = (item.institute ?? "").trim();
  const teacher = (item.teacher ?? "").trim();
  const downloads = item.downloads ?? 0;
  const showStatus = status !== null && item.status !== "ready";

  return (
    <Link
      to={`/m/${item.id}`}
      className="tech-card group flex items-start gap-4 p-4"
      aria-label={`Открыть материал «${item.title}»`}
    >
      <span className="grid h-11 w-11 shrink-0 place-items-center border border-mai/30 bg-[#0B172B] text-cyan transition-colors group-hover:border-cyan/60">
        <FileText size={18} />
      </span>

      <span className="min-w-0 flex-1">
        <span className="flex items-start justify-between gap-3">
          <span className="line-clamp-2 text-sm font-semibold leading-snug text-ink">
            {item.title || "Без названия"}
          </span>
          <ArrowUpRight
            size={16}
            className="mt-0.5 shrink-0 text-ink-dim transition-transform duration-150 group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-cyan"
          />
        </span>

        <span className="mt-3 flex flex-wrap items-center gap-1.5">
          {discipline && (
            <span className="tech-badge max-w-[16rem] truncate border-line bg-surface-2 text-ink-muted">
              {discipline}
            </span>
          )}
          <span className={`tech-badge ${type.badge}`}>{type.label}</span>
          {showStatus && status && <span className={`tech-badge ${status.badge}`}>{status.label}</span>}

          {institute && (
            <span className="tech-badge border-line text-ink-dim" title={institute}>
              <span className="max-w-[9rem] truncate normal-case">{institute}</span>
            </span>
          )}
          {item.course ? (
            <span className="tech-badge border-line text-ink-dim">Курс {item.course}</span>
          ) : null}
          {teacher && (
            <span className="tech-badge max-w-[260px] truncate border-line text-ink-dim" title={teacher}>
              <span className="truncate normal-case">{teacher}</span>
            </span>
          )}
          {downloads > 0 && (
            <span className="tech-badge border-line text-ink-dim">
              <Download size={11} />
              {downloads}
            </span>
          )}
        </span>
      </span>
    </Link>
  );
}
