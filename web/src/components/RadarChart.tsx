import { useState } from "react";
import { ComparePlayer } from "../api";
import { useWidth } from "../hooks";
import { fmt, Marker, SERIES_VARS, Swatch } from "../series";

/** Percentile radar (0-100, within each player's own position group). */
export function RadarChart({ players, axes }: { players: ComparePlayer[]; axes: string[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [focus, setFocus] = useState<number | null>(null);
  const size = Math.min(Math.max(width, 260), 420);
  const pad = size < 340 ? 58 : 70;
  const r = size / 2 - pad;
  const cx = size / 2;
  const cy = size / 2;
  const angle = (i: number) => -Math.PI / 2 + (i / axes.length) * Math.PI * 2;
  const pt = (i: number, pct: number) => [cx + Math.cos(angle(i)) * r * (pct / 100), cy + Math.sin(angle(i)) * r * (pct / 100)];
  const withRadar = players.filter((p) => p.radar);

  return (
    <div>
      <ul className="legend" aria-label="Legend">
        {players.map((p, i) => (
          <li key={p.player_id}>
            <Swatch slot={i} /> {p.name}{" "}
            <span className="hint" style={{ margin: 0 }}>
              vs {p.radar?.pool_size ?? 0} {p.position_group}s
            </span>
          </li>
        ))}
      </ul>
      <div className="chart" ref={ref}>
        {width > 0 && (
          <svg width={width} height={size} role="img" aria-label="Radar of within-position percentiles; the table below lists every value.">
            <g transform={`translate(${(width - size) / 2},0)`}>
              {[25, 50, 75, 100].map((ring) => (
                <polygon
                  key={ring}
                  points={axes.map((_, i) => pt(i, ring).join(",")).join(" ")}
                  fill="none"
                  className={ring === 100 ? "baseline" : "gridline"}
                  stroke={ring === 100 ? "var(--axis)" : "var(--grid)"}
                />
              ))}
              {[50, 100].map((ring) => (
                <text key={ring} x={cx + 4} y={cy - (r * ring) / 100 - 3} style={{ fontSize: 10 }}>
                  {ring}
                </text>
              ))}
              {axes.map((a, i) => {
                const [ex, ey] = pt(i, 100);
                const [lx, ly] = pt(i, 100 + (pad - 14) * (100 / r) * 0.6);
                const anchor = Math.abs(lx - cx) < 8 ? "middle" : lx > cx ? "start" : "end";
                return (
                  <g key={a}>
                    <line x1={cx} y1={cy} x2={ex} y2={ey} stroke="var(--grid)" />
                    <text className="axis-title" x={lx} y={ly} dy="0.32em" textAnchor={anchor}>
                      {a}
                    </text>
                  </g>
                );
              })}
              {withRadar.map((p) => {
                const i = players.indexOf(p);
                const pts = axes.map((a, k) => pt(k, p.radar!.percentiles[a] ?? 0));
                const dim = focus !== null && focus !== i;
                return (
                  <g key={p.player_id} opacity={dim ? 0.25 : 1} onPointerEnter={() => setFocus(i)} onPointerLeave={() => setFocus(null)}>
                    <polygon
                      points={pts.map((q) => q.join(",")).join(" ")}
                      fill={SERIES_VARS[i]}
                      fillOpacity={0.1}
                      stroke={SERIES_VARS[i]}
                      strokeWidth={2}
                      strokeLinejoin="round"
                    />
                    {pts.map(([px, py], k) => (
                      <g key={k}>
                        <Marker slot={i} x={px} y={py} size={9} />
                        <title>{`${p.name}: ${axes[k]} ${fmt(p.radar!.values[axes[k]], 2)} (${fmt(p.radar!.percentiles[axes[k]], 0)}th pct)`}</title>
                      </g>
                    ))}
                  </g>
                );
              })}
            </g>
          </svg>
        )}
      </div>
      <div className="table-wrap">
        <table className="box">
          <caption>Percentile within position group (value in brackets). Pool: same group, at least 4 games.</caption>
          <thead>
            <tr>
              <th scope="col" className="left">
                Metric
              </th>
              {players.map((p, i) => (
                <th scope="col" key={p.player_id}>
                  <span className="player-head">
                    <span className="nm">
                      <Swatch slot={i} size={11} />
                      {p.short_name}
                    </span>
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {axes.map((a) => (
              <tr key={a}>
                <th scope="row">{a}</th>
                {players.map((p) => (
                  <td key={p.player_id}>
                    {p.radar ? `${fmt(p.radar.percentiles[a], 0)} (${fmt(p.radar.values[a], 2)})` : "–"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
