import { useId, useMemo, useState } from "react";
import { api, PlayerSummary, PositionGroup } from "../api";
import { useAsync, useDebounced } from "../hooks";
import { fmt } from "../series";

interface Props {
  season: number;
  positions: PositionGroup[];
  selectedIds: string[];
  disabled?: boolean;
  label: string;
  placeholder?: string;
  onPick: (p: PlayerSummary) => void;
}

/** Search box + position filter, ARIA 1.2 combobox with a listbox popup. */
export function PlayerPicker({ season, positions, selectedIds, disabled, label, placeholder, onPick }: Props) {
  const id = useId();
  const [q, setQ] = useState("");
  const [position, setPosition] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const dq = useDebounced(q);
  const { data, loading, error } = useAsync((signal) => (open ? api.search(dq, season, position, signal) : null), [dq, season, position, open]);
  const results = useMemo(() => data?.results ?? [], [data]);
  const listId = `${id}-list`;

  const choose = (p: PlayerSummary | undefined) => {
    if (!p || selectedIds.includes(p.player_id)) return;
    onPick(p);
    setQ("");
    setActive(0);
    setOpen(false);
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActive((a) => Math.min(a + 1, Math.max(results.length - 1, 0)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter" && open) {
      e.preventDefault();
      choose(results[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div className="picker">
      <div className="field grow">
        <label htmlFor={`${id}-q`}>{label}</label>
        <input
          id={`${id}-q`}
          type="search"
          role="combobox"
          aria-expanded={open && results.length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={open && results[active] ? `${id}-opt-${active}` : undefined}
          autoComplete="off"
          placeholder={placeholder ?? "Search players, e.g. Gibbs"}
          value={q}
          disabled={disabled}
          maxLength={60}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
            setActive(0);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={onKey}
        />
        {open && results.length > 0 && (
          <ul className="listbox" id={listId} role="listbox" aria-label={`${label} results`}>
            {results.map((p, i) => {
              const taken = selectedIds.includes(p.player_id);
              return (
                <li
                  key={p.player_id}
                  id={`${id}-opt-${i}`}
                  role="option"
                  aria-selected={i === active}
                  aria-disabled={taken || undefined}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    choose(p);
                  }}
                >
                  <span>
                    {p.name} {taken && <span className="meta">(added)</span>}
                  </span>
                  <span className="meta num">
                    {p.position} · {p.team ?? "FA"} · {fmt(p.ppg_ppr)} PPR/G
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        <span className="sr-only" aria-live="polite">
          {open && !loading && dq ? `${results.length} players found` : ""}
        </span>
      </div>
      <div className="field">
        <label htmlFor={`${id}-pos`}>Position</label>
        <select id={`${id}-pos`} value={position} onChange={(e) => setPosition(e.target.value)} disabled={disabled}>
          <option value="">All</option>
          {positions.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
      </div>
      {error && <p className="error">Search failed: {error}</p>}
    </div>
  );
}
