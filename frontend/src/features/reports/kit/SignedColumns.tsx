import { Mono } from "@/features/finance/expenses/bits";
import { cn } from "@/lib/utils";

/** One column per month from a zero line, a loss below it in red, with its value written under the name. */
export function SignedColumns({ rows, height = 140 }: { rows: { key: string; label: string; value: number; short: string; said: string }[]; height?: number }) {
  const up = Math.max(0, ...rows.map((row) => row.value));
  const down = Math.max(0, ...rows.map((row) => -row.value));
  const span = up + down || 1;
  const step = Math.ceil(rows.length / 8);
  return (
    <div className="@container flex flex-col gap-2 pt-1.5">
      <div className="relative flex" style={{ height }}>
        <div aria-hidden="true" className="absolute inset-x-0 h-px bg-line-panel" style={{ bottom: `${(down / span) * 100}%` }} />
        {rows.map((row) => (
          <div key={row.key} role="img" aria-label={`${row.label}: ${row.said}`} title={row.said} className="relative min-w-0 flex-1">
            <span className={cn("absolute inset-x-0 mx-auto block w-[30px] max-w-[70%]", row.value < 0 ? "rounded-b-[3px] bg-bad-fill" : "rounded-t-[3px] bg-primary")}
              style={{ height: `${(Math.abs(row.value) / span) * 100}%`, ...(row.value < 0 ? { top: `${(up / span) * 100}%` } : { bottom: `${(down / span) * 100}%` }) }} />
          </div>
        ))}
      </div>
      <div aria-hidden="true" className="flex">
        {rows.map((row, index) => (
          <span key={row.key} className={cn("flex min-w-0 flex-1 flex-col items-center gap-1 whitespace-nowrap text-[11.5px] text-t3", rows.length > 4 && step === 1 && (rows.length - 1 - index) % 2 === 1 && "@max-[300px]:invisible")}>
            {(rows.length - 1 - index) % step === 0 && <>{row.label}<Mono className={cn("text-[11.5px] font-semibold", row.value < 0 ? "text-bad" : "text-t1")}>{row.short}</Mono></>}
          </span>
        ))}
      </div>
    </div>
  );
}
