import { useMemo, useState } from 'react';
import type { Photo, Settings, SizeDef } from '../types';
import { Num, SizePicker } from './Inspector';

const MODES = [
  { id: 'collage', title: 'Collage pages', desc: 'Several photos per page, grouped by event and kept in time order. Great for A4 / Letter / A3 prints.' },
  { id: 'spread', title: 'Photobook spreads', desc: 'Two-page spreads with a centre fold. Faces are kept off the fold / gutter.' },
  { id: 'prints', title: 'Single prints', desc: 'One photo per print. The best print size (4×6, 5×7, 8×10, 10×15…) is chosen for each photo.' },
] as const;

export default function ArrangeDialog({ initial, sizes, photos, onRun, onClose }: { initial: Settings; sizes: SizeDef[]; photos: Photo[]; onRun: (s: Settings) => void; onClose: () => void }) {
  const [s, setS] = useState<Settings>(initial);
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setS((o) => ({ ...o, [k]: v }));
  const cameras = useMemo(() => Array.from(new Set(photos.map((p) => p.camera).filter(Boolean))) as string[], [photos]);
  const printSizes = sizes.filter((z) => z.group.startsWith('Photo prints'));
  const sheetSizes = sizes.filter((z) => z.group !== 'Photo prints (inch)' || true);
  const isPrints = s.mode === 'prints';
  const noExif = photos.filter((p) => p.time_source !== 'exif').length;

  return (
    <div className="modal" onMouseDown={onClose}>
      <div className="dialog" onMouseDown={(e) => e.stopPropagation()}>
        <h2>Auto-arrange {photos.length} photos</h2>
        <div className="modes">
          {MODES.map((m) => (
            <button key={m.id} className={`mode ${s.mode === m.id ? 'on' : ''}`} onClick={() => setS((o) => ({ ...o, mode: m.id, size_id: m.id === 'spread' && o.mode !== 'spread' ? 'book-sq-10' : m.id === 'collage' && o.mode !== 'collage' ? 'A4' : o.size_id, min_per_page: m.id === 'spread' ? 4 : 3, max_per_page: m.id === 'spread' ? 8 : 6, margin_mm: m.id === 'prints' ? 0 : o.mode === 'prints' ? 10 : o.margin_mm, gutter_mm: m.id === 'prints' ? 0 : o.mode === 'prints' ? 4 : o.gutter_mm }))}>
              <b>{m.title}</b><span>{m.desc}</span>
            </button>
          ))}
        </div>

        <div className="cols">
          <div>
            <h4>{isPrints ? 'Allowed print sizes' : s.mode === 'spread' ? 'Page size (one side of the spread)' : 'Page size'}</h4>
            {isPrints ? (
              <div className="chips">
                {printSizes.map((z) => (
                  <button key={z.id} className={`chip ${s.print_sizes.includes(z.id) ? 'on' : ''}`}
                    onClick={() => set('print_sizes', s.print_sizes.includes(z.id) ? s.print_sizes.filter((x) => x !== z.id) : [...s.print_sizes, z.id])}>{z.label}</button>
                ))}
              </div>
            ) : (
              <>
                <SizePicker sizes={sheetSizes} value={s.size_id} onChange={(v) => set('size_id', v)} />
                <div className="row">
                  {(['auto', 'portrait', 'landscape'] as const).map((o) => <button key={o} className={`seg ${s.orientation === o ? 'on' : ''}`} onClick={() => set('orientation', o)}>{o}</button>)}
                </div>
              </>
            )}
            <h4>Margins</h4>
            <div className="grid2">
              <Num label="Margin" value={s.margin_mm} onCommit={(v) => set('margin_mm', v)} step={1} />
              <Num label="Gap between photos" value={s.gutter_mm} onCommit={(v) => set('gutter_mm', v)} step={0.5} />
              <Num label="Bleed" value={s.bleed_mm} onCommit={(v) => set('bleed_mm', v)} step={0.5} />
              <label className="field"><span>Background</span><input type="color" value={s.bg} onChange={(e) => set('bg', e.target.value)} /></label>
            </div>
            <label className="check"><input type="checkbox" checked={s.full_bleed} onChange={(e) => set('full_bleed', e.target.checked)} /> Full-bleed (photos run to the page edge)</label>
            {isPrints && <label className="check"><input type="checkbox" checked={s.prints_fit === 'contain'} onChange={(e) => set('prints_fit', e.target.checked ? 'contain' : 'cover')} /> Never crop – leave a border instead</label>}
          </div>
          <div>
            {!isPrints && (
              <>
                <h4>Photos per {s.mode === 'spread' ? 'spread' : 'page'}</h4>
                <div className="grid2">
                  <Num label="At least" value={s.min_per_page} onCommit={(v) => set('min_per_page', Math.round(v))} unit="" min={1} />
                  <Num label="At most" value={s.max_per_page} onCommit={(v) => set('max_per_page', Math.min(12, Math.round(v)))} unit="" min={1} />
                </div>
                <label className="check"><input type="checkbox" checked={s.merge_small_events} onChange={(e) => set('merge_small_events', e.target.checked)} /> Merge tiny events so pages are not nearly empty</label>
              </>
            )}
            <h4>Timeline</h4>
            <Num label="New event after a gap of" value={s.min_event_gap_minutes} onCommit={(v) => set('min_event_gap_minutes', v)} unit="min" step={15} />
            {noExif > 0 && <div className="hint warn">{noExif} photo(s) have no EXIF capture time – their filename or file date is used.</div>}
            {cameras.length > 1 && (
              <>
                <div className="hint">Several cameras: fix an unsynchronised clock so photos interleave correctly.</div>
                {cameras.map((c) => <Num key={c} label={c} value={s.camera_offsets_hours[c] ?? 0} unit="h" step={0.5} min={-48} onCommit={(v) => set('camera_offsets_hours', { ...s.camera_offsets_hours, [c]: v })} />)}
              </>
            )}
            <h4>Smart clean-up</h4>
            <label className="check"><input type="checkbox" checked={s.skip_duplicates} onChange={(e) => set('skip_duplicates', e.target.checked)} /> Keep only the best of near-duplicate bursts</label>
            <label className="check"><input type="checkbox" checked={s.skip_blurry} onChange={(e) => set('skip_blurry', e.target.checked)} /> Leave out blurry photos</label>
            <label className="check"><input type="checkbox" checked={s.skip_eyes_closed} onChange={(e) => set('skip_eyes_closed', e.target.checked)} /> Leave out photos with closed eyes</label>
            <h4>Fold &amp; resolution safety</h4>
            <div className="grid2">
              {s.mode === 'spread' && <Num label="Keep faces clear of fold" value={s.fold_safety_mm} onCommit={(v) => set('fold_safety_mm', v)} step={1} />}
              <Num label="Keep faces from trim edge" value={s.trim_safety_mm} onCommit={(v) => set('trim_safety_mm', v)} step={0.5} />
              <Num label="Minimum dpi" value={s.min_dpi} onCommit={(v) => set('min_dpi', v)} unit="dpi" step={10} />
              {s.mode === 'spread' && <Num label="Inner binding margin" value={s.inner_margin_mm} onCommit={(v) => set('inner_margin_mm', v)} step={1} />}
            </div>
            {s.mode === 'spread' && <label className="check"><input type="checkbox" checked={s.allow_cross_fold} onChange={(e) => set('allow_cross_fold', e.target.checked)} /> Let photos span the fold when no face is near it</label>}
          </div>
        </div>
        <div className="dialogfoot">
          <span className="hint">Re-arranging replaces all pages. Your photos and flags are kept.</span>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" onClick={() => onRun(s)} disabled={isPrints && s.print_sizes.length === 0}>Arrange</button>
        </div>
      </div>
    </div>
  );
}
