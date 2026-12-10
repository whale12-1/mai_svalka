/** Пульсирующие заглушки: заменяют «Загрузка…» и не сносят страницу. */

export function SkeletonLine({ className = "" }: { className?: string }) {
  return <div className={`h-3 animate-pulse rounded-[2px] bg-surface-2 ${className}`} />;
}

export function MaterialCardSkeleton() {
  return (
    <div className="tech-panel flex items-start gap-4 p-4">
      <div className="h-11 w-11 shrink-0 animate-pulse rounded-[2px] bg-surface-2" />
      <div className="flex-1 space-y-3">
        <SkeletonLine className="w-3/4" />
        <SkeletonLine className="w-1/2" />
        <div className="flex gap-2 pt-1">
          <div className="h-4 w-16 animate-pulse rounded-[2px] bg-surface-2" />
          <div className="h-4 w-20 animate-pulse rounded-[2px] bg-surface-2" />
        </div>
      </div>
    </div>
  );
}

export function MaterialListSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div className="grid gap-3" aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <MaterialCardSkeleton key={index} />
      ))}
    </div>
  );
}

export function ThreadListSkeleton({ count = 3 }: { count?: number }) {
  return (
    <div className="grid gap-3" aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="tech-panel flex items-center gap-4 p-4">
          <div className="h-9 w-9 shrink-0 animate-pulse rounded-[2px] bg-surface-2" />
          <div className="flex-1 space-y-2">
            <SkeletonLine className="w-2/3" />
            <SkeletonLine className="w-1/3" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function AiAnswerSkeleton({ status }: { status: string }) {
  return (
    <div className="tech-panel p-5" aria-busy="true" aria-live="polite">
      <div className="flex items-center justify-between gap-3 border-b border-line pb-3">
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ai">AI RESPONSE</span>
        <span className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.1em] text-ink-dim">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-ai" />
          {status}
        </span>
      </div>
      <div className="mt-4 space-y-3">
        <SkeletonLine className="w-full" />
        <SkeletonLine className="w-11/12" />
        <SkeletonLine className="w-4/5" />
        <SkeletonLine className="w-2/3" />
      </div>
    </div>
  );
}
