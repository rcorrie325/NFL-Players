import { useEffect, useRef, useState } from "react";

export function useWidth<T extends HTMLElement>(): [React.RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => setWidth(Math.floor(entries[0].contentRect.width)));
    ro.observe(el);
    setWidth(Math.floor(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);
  return [ref, width];
}

export function useDebounced<T>(value: T, ms = 160): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Run an async loader whenever deps change; aborts stale requests. */
export function useAsync<T>(fn: (signal: AbortSignal) => Promise<T> | null, deps: unknown[]) {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: false });
  useEffect(() => {
    const ctrl = new AbortController();
    const p = fn(ctrl.signal);
    if (!p) {
      setState({ data: null, error: null, loading: false });
      return () => ctrl.abort();
    }
    setState((s) => ({ ...s, loading: true, error: null }));
    p.then(
      (data) => !ctrl.signal.aborted && setState({ data, error: null, loading: false }),
      (err: Error) => !ctrl.signal.aborted && err.name !== "AbortError" && setState((s) => ({ data: s.data, error: err.message, loading: false })),
    );
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}
