import { cn } from "@/components/ui/cn";

export type BarSeries = {
  key: string;
  label: string;
  /** A background token class, e.g. `bg-info`. */
  colorClass: string;
};

export type BarDatum = { label: string; values: Record<string, number> };

/**
 * A small grouped bar chart drawn with plain elements, so it needs no chart library and
 * follows the light and dark tokens. Screen readers get one summary sentence; the caller
 * shows the same numbers as a table for anyone who wants them exact.
 */
export function BarChart({
  title,
  series,
  data,
  className,
}: {
  title: string;
  series: BarSeries[];
  data: BarDatum[];
  className?: string;
}) {
  const max = Math.max(1, ...data.flatMap((datum) => series.map((s) => datum.values[s.key] ?? 0)));
  const totals = series.map(
    (s) => `${s.label} ${data.reduce((sum, datum) => sum + (datum.values[s.key] ?? 0), 0)}`,
  );
  const summary = `${title}: ${data.length} days, ${totals.join(", ")}, highest day ${max}.`;

  return (
    <figure className={cn("m-0", className)}>
      <figcaption className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="text-fg text-sm font-medium">{title}</span>
        <span className="text-fg-muted flex gap-3 text-xs" aria-hidden="true">
          {series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className={cn("size-2 rounded-sm", s.colorClass)} />
              {s.label}
            </span>
          ))}
        </span>
      </figcaption>
      <div
        role="img"
        aria-label={summary}
        className="border-line-subtle flex h-36 items-end gap-1 border-b"
      >
        {data.map((datum) => (
          <div
            key={datum.label}
            className="flex h-full min-w-0 flex-1 items-end justify-center gap-px"
            title={`${datum.label}: ${series
              .map((s) => `${s.label} ${datum.values[s.key] ?? 0}`)
              .join(", ")}`}
          >
            {series.map((s) => {
              const value = datum.values[s.key] ?? 0;
              return (
                <span
                  key={s.key}
                  data-value={value}
                  className={cn("w-full max-w-3 rounded-t-sm", s.colorClass)}
                  style={{ height: value === 0 ? 0 : `max(2px, ${(value / max) * 100}%)` }}
                />
              );
            })}
          </div>
        ))}
      </div>
      {data.length > 0 ? (
        <div className="text-fg-muted mt-1 flex justify-between text-[11px] tabular-nums">
          <span>{data[0]?.label}</span>
          {data.length > 1 ? <span>{data[data.length - 1]?.label}</span> : null}
        </div>
      ) : null}
    </figure>
  );
}
