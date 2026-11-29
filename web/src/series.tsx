// Series identity: fixed slot order (validated palette, see README), plus a
// marker shape per slot so identity never rests on color alone.
export const SERIES_VARS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
export const SHAPES = ["circle", "square", "triangle", "diamond"] as const;
export const SHAPE_NAMES = ["circle", "square", "triangle", "diamond"];

export function Marker({ slot, x, y, size = 9, ring = true }: { slot: number; x: number; y: number; size?: number; ring?: boolean }) {
  const color = SERIES_VARS[slot % 4];
  const r = size / 2;
  const common = {
    fill: color,
    stroke: ring ? "var(--surface)" : "none",
    strokeWidth: ring ? 2 : 0,
    paintOrder: "stroke" as const,
  };
  switch (SHAPES[slot % 4]) {
    case "square":
      return <rect x={x - r * 0.9} y={y - r * 0.9} width={r * 1.8} height={r * 1.8} rx={1.5} {...common} />;
    case "triangle":
      return <path d={`M${x},${y - r * 1.15} L${x + r * 1.1},${y + r * 0.85} L${x - r * 1.1},${y + r * 0.85} Z`} {...common} />;
    case "diamond":
      return <path d={`M${x},${y - r * 1.2} L${x + r * 1.1},${y} L${x},${y + r * 1.2} L${x - r * 1.1},${y} Z`} {...common} />;
    default:
      return <circle cx={x} cy={y} r={r} {...common} />;
  }
}

export function Swatch({ slot, size = 14 }: { slot: number; size?: number }) {
  return (
    <svg className="swatch" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      <Marker slot={slot} x={size / 2} y={size / 2} size={size - 4} ring={false} />
    </svg>
  );
}

export const fmt = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? "–" : v.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });

export const fmtDate = (iso: string | null | undefined) => {
  if (!iso) return "unknown";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
};

export function niceMax(v: number): { max: number; step: number } {
  if (v <= 0) return { max: 10, step: 2 };
  const raw = v / 5;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  return { max: Math.ceil(v / step) * step, step };
}
