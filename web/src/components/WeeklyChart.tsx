import { useMemo, useState } from "react";
import { ComparePlayer } from "../api";
import { useWidth } from "../hooks";
import { fmt, Marker, niceMax, SERIES_VARS, Swatch } from "../series";

const H = 300;

/** Weekly fantasy points: one 2px line per player, gaps for weeks not played,
 * y axis from 0, crosshair + tooltip on hover/keyboard, table view below. */
export function WeeklyChart({ players, maxWeek }: { players: ComparePlayer[]; maxWeek: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const narrow = width < 560;
  const m = { top: 12, right: narrow ? 12 : 120, bottom: 40, left: 44 };
  const w = Math.max(width - m.left - m.right, 50);
  const h = H - m.top - m.bottom;
  const weeks = Math.max(maxWeek, 1);
  const all = players.flatMap((p) => p.weekly.map((pt) => pt.points ?? 0));
  const { max, step } = niceMax(Math.max(0, ...all));
  const lo = Math.min(0, ...all) < 0 ? -Math.ceil(-Math.min(...all) / step) * step : 0; // negative weeks stay to scale
  const x = (wk: number) => (weeks === 1 ? w / 2 : ((wk - 1) / (weeks - 1)) * w);
  const y = (v: number) => h - ((v - lo) / (max - lo)) * h;
  const yNeg = y;

  const paths = useMemo(
    () =>
      players.map((p) => {
        let d = "";
        let pen = false;
        for (const pt of p.weekly) {
          if (pt.points === null) {
            pen = false;
            continue;
          }
          d += `${pen ? "L" : "M"}${x(pt.week).toFixed(1)},${yNeg(pt.points).toFixed(1)}`;
          pen = true;
        }
        return d;
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [players, w, h, max, lo],
  );

  // Direct labels at each line's last played week, nudged apart vertically.
  const labels = useMemo(() => {
    const items = players
      .map((p, i) => {
        const last = [...p.weekly].reverse().find((pt) => pt.points !== null);
        return last ? { i, name: p.short_name, y: yNeg(last.points as number) } : null;
      })
      .filter(Boolean) as { i: number; name: string; y: number }[];
    items.sort((a, b) => a.y - b.y);
    for (let k = 1; k < items.length; k++) if (items[k].y - items[k - 1].y < 15) items[k].y = items[k - 1].y + 15;
    return items;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [players, w, h, max, lo]);

  const ticks = Array.from({ length: Math.round((max - lo) / step) + 1 }, (_, i) => lo + i * step);
  const weekTicks = Array.from({ length: weeks }, (_, i) => i + 1).filter((wk) => weeks <= 10 || !narrow || wk % 2 === 1);

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const rel = (e.clientX - r.left) / r.width;
    setHover(Math.min(weeks, Math.max(1, Math.round(rel * (weeks - 1)) + 1)));
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowRight") setHover((v) => Math.min(weeks, (v ?? 0) + 1));
    else if (e.key === "ArrowLeft") setHover((v) => Math.max(1, (v ?? 2) - 1));
    else if (e.key === "Escape") setHover(null);
    else return;
    e.preventDefault();
  };

  const tipLeft = hover !== null ? m.left + x(hover) : 0;
  return (
    <div>
      <ul className="legend" aria-label="Legend">
        {players.map((p, i) => (
          <li key={p.player_id}>
            <Swatch slot={i} /> {p.name}
          </li>
        ))}
      </ul>
      <div className="chart" ref={ref}>
        {width > 0 && (
          <svg
            width={width}
            height={H}
            role="img"
            aria-label={`Weekly fantasy points, weeks 1 to ${weeks}, for ${players.map((p) => p.name).join(", ")}. Use left and right arrow keys to read each week.`}
            tabIndex={0}
            onKeyDown={onKey}
            onBlur={() => setHover(null)}
          >
            <g transform={`translate(${m.left},${m.top})`}>
              {ticks.map((t) => (
                <g key={t}>
                  <line className={t === 0 ? "baseline" : "gridline"} x1={0} x2={w} y1={y(t)} y2={y(t)} />
                  <text x={-8} y={y(t)} dy="0.32em" textAnchor="end">
                    {t}
                  </text>
                </g>
              ))}
              {weekTicks.map((wk) => (
                <text key={wk} x={x(wk)} y={h + 18} textAnchor="middle">
                  {wk}
                </text>
              ))}
              <text className="axis-title" x={w / 2} y={h + 35} textAnchor="middle">
                Week
              </text>
              <text className="axis-title" transform={`translate(${-34},${h / 2}) rotate(-90)`} textAnchor="middle">
                Fantasy points
              </text>
              {hover !== null && <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={0} y2={h} />}
              {paths.map((d, i) => (
                <path key={i} d={d} fill="none" stroke={SERIES_VARS[i]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              ))}
              {players.map((p, i) =>
                p.weekly.map((pt) =>
                  pt.points === null ? null : (
                    <Marker key={`${i}-${pt.week}`} slot={i} x={x(pt.week)} y={yNeg(pt.points)} size={hover === pt.week ? 11 : 8} />
                  ),
                ),
              )}
              {!narrow &&
                labels.map((l) => (
                  <text key={l.i} className="direct-label" x={w + 10} y={l.y} dy="0.32em">
                    {l.name}
                  </text>
                ))}
              <rect
                x={0}
                y={0}
                width={w}
                height={h}
                fill="transparent"
                onPointerMove={onMove}
                onPointerDown={onMove}
                onPointerLeave={() => setHover(null)}
              />
            </g>
          </svg>
        )}
        {hover !== null && (
          <div
            className="tooltip"
            role="status"
            style={{ left: Math.min(Math.max(tipLeft - 80, 0), Math.max(width - 190, 0)), top: 4 }}
          >
            <strong>Week {hover}</strong>
            {players.map((p, i) => {
              const pt = p.weekly[hover - 1];
              return (
                <div className="row" key={p.player_id}>
                  <span>
                    <Swatch slot={i} size={11} /> {p.short_name}
                    {pt?.opponent ? ` v ${pt.opponent}` : ""}
                  </span>
                  <b>{pt?.points === null || pt === undefined ? "DNP" : fmt(pt.points)}</b>
                </div>
              );
            })}
          </div>
        )}
      </div>
      <details className="table-view">
        <summary>Show weekly points as a table</summary>
        <div className="table-wrap">
          <table className="box">
            <caption>Fantasy points by week (– = did not play)</caption>
            <thead>
              <tr>
                <th scope="col" className="left">
                  Week
                </th>
                {players.map((p) => (
                  <th scope="col" key={p.player_id}>
                    {p.short_name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: weeks }, (_, k) => (
                <tr key={k}>
                  <th scope="row">{k + 1}</th>
                  {players.map((p) => (
                    <td key={p.player_id}>{fmt(p.weekly[k]?.points ?? null)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
