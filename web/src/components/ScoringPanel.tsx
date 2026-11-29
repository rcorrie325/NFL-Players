import { useEffect, useId, useState } from "react";
import type { Meta } from "../api";
import { customFrom, DEFAULT_STATE, effectiveValues, FIELDS, FieldDef, MODES, SCORE_MAX, SCORE_MIN, ScoringMode, ScoringState, validateValue } from "../scoring";

const fmtNum = (n: number) => String(Math.round(n * 10000) / 10000);

function NumField({ def, value, onCommit }: { def: FieldDef; value: number; onCommit: (v: number) => void }) {
  const id = useId();
  const [draft, setDraft] = useState(fmtNum(value));
  // Follow outside changes (preset switch, reset) but never fight what the user is typing.
  useEffect(() => {
    setDraft((d) => (d !== "" && Number(d) === value ? d : fmtNum(value)));
  }, [value]);
  const err = validateValue(draft.trim() === "" ? NaN : Number(draft));
  const hint = def.perYards && value > 0 && !err ? `1 pt per ${fmtNum(1 / value)} yds` : def.unit;
  return (
    <div className="field">
      <label htmlFor={id}>{def.label}</label>
      <div className="num-row">
        <input
          id={id}
          type="number"
          inputMode="decimal"
          step={def.step}
          min={SCORE_MIN}
          max={SCORE_MAX}
          value={draft}
          aria-invalid={err ? true : undefined}
          aria-describedby={`${id}-h`}
          onChange={(e) => {
            setDraft(e.target.value);
            const v = e.target.value.trim() === "" ? NaN : Number(e.target.value);
            if (!validateValue(v)) onCommit(v);
          }}
          onBlur={() => err && setDraft(fmtNum(value))}
        />
        <span className="unit" id={`${id}-h`} role={err ? "alert" : undefined}>
          {err ? <span className="err">{err}</span> : hint}
        </span>
      </div>
    </div>
  );
}

export function ScoringPanel({ meta, state, setState }: { meta: Meta; state: ScoringState; setState: (s: ScoringState) => void }) {
  const [open, setOpen] = useState(state.mode === "custom");
  const values = effectiveValues(meta, state);
  const selectId = useId();
  const nCustom = state.mode === "custom" ? Object.keys(state.overrides).length : 0;
  const choose = (mode: ScoringMode) => {
    if (mode === "custom") {
      setState(customFrom(meta, values));
      setOpen(true);
    } else setState({ mode, overrides: {} });
  };
  const groups = ["Passing", "Rushing", "Receiving", "Other"] as const;
  return (
    <section className="scoring-panel" aria-labelledby="scoring-h">
      <div className="scoring-head">
        <h2 id="scoring-h">League scoring</h2>
        <div className="field">
          <label htmlFor={selectId}>Scoring system</label>
          <select id={selectId} value={state.mode} onChange={(e) => choose(e.target.value as ScoringMode)}>
            {MODES.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
        </div>
        <button className="btn" type="button" aria-expanded={open} aria-controls="scoring-fields" onClick={() => setOpen(!open)}>
          {open ? "Hide" : "Edit"} all scoring values{nCustom ? ` (${nCustom} changed)` : ""}
        </button>
        <button className="btn" type="button" disabled={state.mode === "default"} onClick={() => setState(DEFAULT_STATE)}>
          Reset to default
        </button>
      </div>
      <p className="hint scoring-note" role="status">
        Applies to every view. Editing any value switches to Custom. Settings are saved in this browser and included in the page link.
      </p>
      {open && (
        <div id="scoring-fields" className="scoring-fields">
          {groups.map((g) => (
            <fieldset key={g} className="score-group">
              <legend className="label">{g}</legend>
              <div className="custom-grid">
                {FIELDS.filter((f) => f.group === g).map((f) => (
                  <NumField key={f.key} def={f} value={values[f.key]} onCommit={(v) => setState(customFrom(meta, { ...values, [f.key]: v }))} />
                ))}
              </div>
            </fieldset>
          ))}
        </div>
      )}
    </section>
  );
}
