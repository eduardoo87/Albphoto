import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { LayoutSuggestion, Page, Photo } from '../types';
import MiniPage from './MiniPage';

const sigOf = (cells: Page['cells'], p: Page) =>
  JSON.stringify(cells.map((c) => [c.photo_id, Math.round((c.x / p.width_mm) * 40), Math.round((c.y / p.height_mm) * 40), Math.round((c.w / p.width_mm) * 40), Math.round((c.h / p.height_mm) * 40)]).sort());

/** Alternative layouts for the photos on the current page. Click one to apply it (Undo brings the old one back). */
export default function LayoutsTab({ page, photos, onApply }: { page: Page; photos: Map<string, Photo>; onApply: (s: LayoutSuggestion) => void }) {
  const [items, setItems] = useState<LayoutSuggestion[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  // the inputs that change which layouts are possible: the photos, page size, margins, gap, folds
  const key = JSON.stringify([page.id, page.width_mm, page.height_mm, page.margin, page.gutter_mm, page.folds, page.full_bleed, page.allow_cross_fold, page.cells.map((c) => c.photo_id)]);

  const load = async (offset: number) => {
    const my = ++seq.current;
    setLoading(true); setError(null);
    try {
      const r = await api.suggestLayouts(page, photos, 12, offset);
      if (my !== seq.current) return;
      setItems((cur) => (offset ? [...cur, ...r.suggestions] : r.suggestions)); setTotal(r.total);
    } catch (e: any) { if (my === seq.current) setError(String(e.message ?? e)); }
    finally { if (my === seq.current) setLoading(false); }
  };
  useEffect(() => { setItems([]); setTotal(0); const t = setTimeout(() => load(0), 150); return () => clearTimeout(t); }, [key]);

  const current = sigOf(page.cells, page);
  return (
    <div className="tab">
      <div className="hint">Other ways to arrange the {page.cells.length} photo{page.cells.length === 1 ? '' : 's'} on this {page.kind === 'spread' ? 'spread' : 'page'}. Faces are kept off folds and cut lines; the badge shows what the print-safety check says. Click one to use it – Undo brings the previous layout back.</div>
      {page.cells.length === 0 && <div className="empty">Put photos on this page first.</div>}
      <div className="layoutgrid">
        {items.map((s) => {
          const np = { ...page, cells: s.cells };
          const active = sigOf(s.cells, page) === current;
          const sev = s.summary.critical ? 'critical' : s.summary.warning ? 'warning' : null;
          return (
            <button key={s.id} className={`layouttile ${active ? 'on' : ''}`} onClick={() => !active && onApply(s)} title={active ? 'Current layout' : s.label}>
              <div className="tilepic"><MiniPage page={np} photos={photos} maxW={138} maxH={104} issues={sev} /></div>
              <div className="tilename">{s.label}</div>
              <div className={`tilebadge ${sev ?? 'ok'}`}>{active ? 'Current' : s.summary.critical ? `⛔ ${s.summary.critical} critical` : s.summary.warning ? `⚠ ${s.summary.warning} warning${s.summary.warning > 1 ? 's' : ''}` : '✓ faces safe'}</div>
            </button>
          );
        })}
      </div>
      {loading && <div className="hint">Finding layouts…</div>}
      {error && <div className="hint bad">{error}</div>}
      {!loading && items.length > 0 && items.length < total && <button className="small" onClick={() => load(items.length)}>Show more layouts ({total - items.length} left)</button>}
    </div>
  );
}
