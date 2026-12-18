import { useEffect, useState } from 'react';
import { api } from '../api';
import type { Cell, ColorProfile, ExportOptions, InfoField, InfoOptions, Issue, Page, PageAnalysis, Photo, Profile, SizeDef } from '../types';
import { IN, INFO_FIELDS, effectiveDpi, fmtDate, fmtMm, sizeLabel, withZoom, zoomOf } from '../util';

export function Num({ label, value, onCommit, step = 1, min = 0, unit = 'mm' }: { label: string; value: number; onCommit: (v: number) => void; step?: number; min?: number; unit?: string }) {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(Math.round(value * 100) / 100)), [value]);
  const commit = () => { const n = parseFloat(v); if (!isNaN(n) && n !== value) onCommit(Math.max(min, n)); else setV(String(value)); };
  return (
    <label className="field"><span>{label}</span>
      <input type="number" value={v} step={step} min={min} onChange={(e) => setV(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} />
      <em>{unit}</em></label>
  );
}

export function SizePicker({ sizes, value, onChange }: { sizes: SizeDef[]; value: string; onChange: (id: string) => void }) {
  const groups = Array.from(new Set(sizes.map((s) => s.group)));
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {groups.map((g) => (
        <optgroup key={g} label={g}>
          {sizes.filter((s) => s.group === g).map((s) => <option key={s.id} value={s.id}>{s.label}  ·  {fmtMm(Math.min(s.w_mm, s.h_mm))}×{fmtMm(Math.max(s.w_mm, s.h_mm))} mm</option>)}
        </optgroup>
      ))}
    </select>
  );
}

/* ------------------------------------------------------------------ issues */
export function IssueList({ issues, onPick, onFixPage, onFixCell }: { issues: Issue[]; onPick: (cell: number) => void; onFixPage: () => void; onFixCell: (cell: number) => void }) {
  const shown = issues.filter((i) => i.severity !== 'info' || issues.length < 8);
  return (
    <div className="issues">
      <div className="issuehead"><b>Print safety</b>
        <button className="small accent" onClick={onFixPage} disabled={!issues.some((i) => i.severity !== 'info')}>Auto-fix page</button></div>
      {issues.length === 0 && <div className="ok">✓ No faces on folds or cut lines, resolution is fine.</div>}
      {shown.map((i, k) => (
        <div key={k} className={`issue ${i.severity}`} onClick={() => i.cell != null && onPick(i.cell)}>
          <span className="sev">{i.severity === 'critical' ? '⛔' : i.severity === 'warning' ? '⚠' : 'ℹ'}</span>
          <span className="msg">{i.message}</span>
          {i.fix === 'pan_crop' && i.cell != null && <button className="small" onClick={(e) => { e.stopPropagation(); onFixCell(i.cell!); }}>Re-pan</button>}
        </div>
      ))}
    </div>
  );
}

/* -------------------------------------------------------------------- page */
interface PageTabProps {
  page: Page; sizes: SizeDef[];
  onStyle: (patch: Partial<Page>) => void;      // instant, no re-layout
  onGeometry: (patch: Partial<Page>) => void;   // re-layout
  onResize: (sizeId: string, orientation?: string) => void;
  onApplyAll: () => void; onRelayout: () => void; onDelete: () => void;
}
export function PageTab({ page, sizes, onStyle, onGeometry, onResize, onApplyAll, onRelayout, onDelete }: PageTabProps) {
  const landscape = page.width_mm >= page.height_mm;
  const m = page.margin;
  const setMargin = (k: 'l' | 't' | 'r' | 'b', v: number) => onGeometry({ margin: { ...m, [k]: v } });
  const allSame = m.l === m.r && m.r === m.t && m.t === m.b;
  return (
    <div className="tab">
      <label className="field wide"><span>Title</span><input value={page.title} onChange={(e) => onStyle({ title: e.target.value })} /></label>
      <h4>Print size</h4>
      <SizePicker sizes={sizes} value={page.size_id} onChange={(id) => onResize(id)} />
      <div className="row">
        <button className={`seg ${!landscape ? 'on' : ''}`} onClick={() => landscape && onResize(page.size_id, 'portrait')}>Portrait</button>
        <button className={`seg ${landscape ? 'on' : ''}`} onClick={() => !landscape && onResize(page.size_id, 'landscape')}>Landscape</button>
      </div>
      <div className="hint">{page.kind === 'spread' ? 'Spread (two pages). ' : ''}{sizeLabel(page)}</div>

      <h4>Margins &amp; spacing</h4>
      <div className="grid2">
        <Num label="Left" value={m.l} onCommit={(v) => setMargin('l', v)} />
        <Num label="Right" value={m.r} onCommit={(v) => setMargin('r', v)} />
        <Num label="Top" value={m.t} onCommit={(v) => setMargin('t', v)} />
        <Num label="Bottom" value={m.b} onCommit={(v) => setMargin('b', v)} />
        <Num label="Gap between photos" value={page.gutter_mm} onCommit={(v) => onGeometry({ gutter_mm: v })} step={0.5} />
        <Num label="Bleed" value={page.bleed_mm} onCommit={(v) => onStyle({ bleed_mm: v })} step={0.5} />
      </div>
      <div className="row">
        <button className="small" onClick={() => { const v = m.l; onGeometry({ margin: { l: v, r: v, t: v, b: v } }); }} disabled={allSame}>Make margins equal</button>
        <label className="check"><input type="checkbox" checked={page.full_bleed} onChange={(e) => onGeometry({ full_bleed: e.target.checked })} /> Full-bleed</label>
      </div>

      <h4>Look</h4>
      <div className="grid2">
        <label className="field"><span>Background</span><input type="color" value={page.bg} onChange={(e) => onStyle({ bg: e.target.value })} /></label>
        <label className="field"><span>Border colour</span><input type="color" value={page.border_color} onChange={(e) => onStyle({ border_color: e.target.value })} /></label>
        <Num label="Photo border" value={page.border_mm} onCommit={(v) => onStyle({ border_mm: v })} step={0.5} />
        <Num label="Corner radius" value={page.radius_mm} onCommit={(v) => onStyle({ radius_mm: v })} step={0.5} />
      </div>
      <label className="field wide"><span>Caption</span><input value={page.caption} placeholder="optional text at the bottom" onChange={(e) => onStyle({ caption: e.target.value })} /></label>

      <h4>Fold &amp; cut safety</h4>
      <div className="grid2">
        <Num label="Edge safety (trim)" value={page.trim_safety_mm} onCommit={(v) => onStyle({ trim_safety_mm: v })} step={0.5} />
        <Num label="Min. dpi" value={page.min_dpi} onCommit={(v) => onStyle({ min_dpi: v })} unit="dpi" step={10} />
      </div>
      {page.folds.map((f, i) => (
        <div key={i} className="grid2">
          <Num label={`${f.label ?? 'Fold'} position`} value={f.pos_mm} onCommit={(v) => onGeometry({ folds: page.folds.map((x, k) => (k === i ? { ...x, pos_mm: v } : x)) })} />
          <Num label="Keep faces clear" value={f.safety_mm} onCommit={(v) => onStyle({ folds: page.folds.map((x, k) => (k === i ? { ...x, safety_mm: v } : x)) })} />
        </div>
      ))}
      <div className="row">
        <button className="small" onClick={() => onGeometry({ folds: [...page.folds, { orient: 'v', pos_mm: Math.round(page.width_mm / 2), safety_mm: 8, kind: 'fold', label: 'fold' }] })}>+ Vertical fold / cut</button>
        <button className="small" onClick={() => onGeometry({ folds: [...page.folds, { orient: 'h', pos_mm: Math.round(page.height_mm / 2), safety_mm: 8, kind: 'fold', label: 'fold' }] })}>+ Horizontal</button>
        {page.folds.length > 0 && <button className="small" onClick={() => onGeometry({ folds: page.folds.slice(0, -1) })}>Remove last</button>}
      </div>
      {page.kind === 'spread' && <label className="check"><input type="checkbox" checked={page.allow_cross_fold} onChange={(e) => onGeometry({ allow_cross_fold: e.target.checked })} /> Allow photos to span the fold (when no face is near it)</label>}

      <h4>This print only</h4>
      <Num label="Export dpi override" value={page.overrides.dpi ?? 0} unit="dpi (0 = use export setting)" onCommit={(v) => onStyle({ overrides: { ...page.overrides, dpi: v || undefined } })} step={50} />
      <div className="row wrap">
        <button className="small" onClick={onRelayout}>Re-layout photos</button>
        <button className="small" onClick={onApplyAll}>Apply margins/look to all pages</button>
        <button className="small danger" onClick={onDelete}>Delete page</button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------- photo */
interface PhotoTabProps {
  page: Page; cellIdx: number; photo: Photo;
  onCell: (patch: Partial<Cell>) => void; onZoom: (z: number, final: boolean) => void;
  onRecrop: () => void; onRemove: () => void; onSetSize: (sizeId: string) => void; singlePrint: boolean;
}
export function PhotoTab({ page, cellIdx, photo, onCell, onZoom, onRecrop, onRemove, onSetSize, singlePrint }: PhotoTabProps) {
  const cell = page.cells[cellIdx];
  const [sugg, setSugg] = useState<Awaited<ReturnType<typeof api.suggest>>>([]);
  useEffect(() => { api.suggest(photo).then((r) => setSugg(r.slice(0, 5))).catch(() => setSugg([])); }, [photo.id]);
  const dpi = effectiveDpi(cell, photo);
  const dpiClass = dpi < page.min_dpi ? 'bad' : dpi < 240 ? 'meh' : 'good';
  return (
    <div className="tab">
      <div className="photoinfo">
        <b>{photo.name}</b>
        <div>{fmtDate(photo.taken_at)} {photo.time_source !== 'exif' && <em className="warn">({photo.time_source})</em>}</div>
        <div>{photo.w}×{photo.h} px · {photo.megapixels} MP{photo.camera ? ` · ${photo.camera}` : ''}</div>
        <div>{photo.faces.length} face(s){photo.eyes_closed ? ` · ${photo.eyes_closed} eyes closed` : ''}{photo.blurry ? ' · soft' : ''}{photo.exposure !== 'ok' ? ` · ${photo.exposure}` : ''}</div>
        <div className={`dpi ${dpiClass}`}>{Math.round(dpi)} dpi at this size</div>
      </div>
      <h4>Fit</h4>
      <div className="row">
        <button className={`seg ${cell.fit === 'cover' ? 'on' : ''}`} onClick={() => onCell({ fit: 'cover' })}>Fill (crop)</button>
        <button className={`seg ${cell.fit === 'contain' ? 'on' : ''}`} onClick={() => onCell({ fit: 'contain' })}>Fit (no crop)</button>
      </div>
      {cell.fit === 'cover' && (
        <>
          <label className="field wide"><span>Zoom</span>
            <input type="range" min={1} max={4} step={0.01} value={zoomOf(cell, photo)} onChange={(e) => onZoom(parseFloat(e.target.value), false)} onMouseUp={(e) => onZoom(parseFloat((e.target as HTMLInputElement).value), true)} /></label>
          <div className="hint">Drag the photo on the page to reposition. Faces are protected from folds when you press Re-centre.</div>
          <div className="row"><button className="small" onClick={onRecrop}>Re-centre on faces</button>
            <label className="check"><input type="checkbox" checked={!!cell.locked_crop} onChange={(e) => onCell({ locked_crop: e.target.checked })} /> Lock crop</label></div>
        </>
      )}
      <h4>This photo only</h4>
      <div className="grid2">
        <Num label="Border" value={cell.border_mm ?? page.border_mm} onCommit={(v) => onCell({ border_mm: v })} step={0.5} />
        <Num label="Corner radius" value={cell.radius_mm ?? page.radius_mm} onCommit={(v) => onCell({ radius_mm: v })} step={0.5} />
      </div>
      <h4>Best print sizes for this photo</h4>
      {sugg.map((s) => (
        <div key={s.size_id} className="sugg">
          <span>{s.label}</span><span>{Math.round(s.effective_dpi)} dpi</span><span>{Math.round(s.crop_loss * 100)}% cropped</span>
          {singlePrint && <button className="small" onClick={() => onSetSize(s.size_id)}>Use</button>}
        </div>
      ))}
      <div className="row"><button className="small danger" onClick={onRemove}>Remove from page</button></div>
    </div>
  );
}

/* ------------------------------------------------------------------ export */
interface ExportTabProps {
  opts: ExportOptions; setOpts: (o: ExportOptions) => void; pages: Page[]; pageIdx: number; analyses: Record<string, PageAnalysis | undefined>;
  busy: string | null; onExport: () => void; onPickDir: () => void; onPickIcc: () => void; isElectron: boolean; lastFiles: string | null;
  onReveal: () => void; onGoto: (i: number) => void; projectName: string; profiles: { profiles: ColorProfile[]; default_cmyk: string | null };
  profile: Profile | null; info: InfoOptions; setInfo: (i: InfoOptions) => void; customer: string; setCustomer: (v: string) => void;
  notes: string; setNotes: (v: string) => void; onEditProfile: () => void;
}
export function ExportTab({ opts, setOpts, pages, pageIdx, analyses, busy, onExport, onPickDir, onPickIcc, isElectron, lastFiles, onReveal, onGoto, projectName, profiles, profile, info, setInfo, customer, setCustomer, notes, setNotes, onEditProfile }: ExportTabProps) {
  const set = <K extends keyof ExportOptions>(k: K, v: ExportOptions[K]) => setOpts({ ...opts, [k]: v });
  const [plan, setPlan] = useState<{ page_id: string; dpi: number; w_px: number; h_px: number; w_mm: number; h_mm: number }[]>([]);
  useEffect(() => { api.exportPlan(pages, opts).then(setPlan).catch(() => setPlan([])); }, [pages, opts.dpi, opts.mode, opts.long_edge_px, opts.include_bleed, opts.crop_marks]);
  const planFor = (i: number) => plan.find((p) => p.page_id === pages[i]?.id);
  const cur = planFor(pageIdx);
  const rgbProfiles = profiles.profiles.filter((p) => p.space === 'RGB' && !/^srgb/i.test(p.name.replace(/\s/g, '')));
  const cmykProfiles = profiles.profiles.filter((p) => p.space === 'CMYK');
  const stem = (opts.base_name.trim() || projectName || 'album').replace(/[^\p{L}\p{N}._-]+/gu, '_');
  const ext = { jpeg: 'jpg', tiff: 'tif', png: 'png', pdf: 'pdf' }[opts.format];
  const sizeTag = opts.include_size ? '_' + (pages[pageIdx]?.print_label ?? pages[pageIdx]?.size_id ?? 'A4').replace(/[^\w.-]+/g, '_') : '';
  const w = Math.max(2, String(pages.length).length);
  const crit = pages.reduce((n, p) => n + (analyses[p.id]?.summary.critical ?? 0), 0);
  return (
    <div className="tab">
      <h4>Resolution</h4>
      <div className="row">
        <button className={`seg ${opts.mode === 'dpi' ? 'on' : ''}`} onClick={() => set('mode', 'dpi')}>By dpi</button>
        <button className={`seg ${opts.mode === 'pixels' ? 'on' : ''}`} onClick={() => set('mode', 'pixels')}>By pixels</button>
      </div>
      {opts.mode === 'dpi' ? (
        <div className="row wrap">
          {[150, 200, 300, 400, 600].map((d) => <button key={d} className={`chip ${opts.dpi === d ? 'on' : ''}`} onClick={() => set('dpi', d)}>{d}</button>)}
          <Num label="Custom" value={opts.dpi} onCommit={(v) => set('dpi', Math.max(30, v))} unit="dpi" step={10} min={30} />
        </div>
      ) : (
        <Num label="Long edge" value={opts.long_edge_px} onCommit={(v) => set('long_edge_px', Math.max(100, Math.round(v)))} unit="px" step={100} min={100} />
      )}
      {cur && <div className="hint strong">Current page → {cur.w_px} × {cur.h_px} px at {Math.round(cur.dpi)} dpi ({fmtMm(cur.w_mm)} × {fmtMm(cur.h_mm)} mm incl. {opts.include_bleed ? 'bleed' : 'no bleed'})</div>}

      <h4>File</h4>
      <div className="grid2">
        <label className="field"><span>Format</span>
          <select value={opts.format} onChange={(e) => set('format', e.target.value as ExportOptions['format'])}>
            <option value="jpeg">JPEG (labs)</option><option value="tiff">TIFF (lossless)</option><option value="png" disabled={opts.color_mode === 'cmyk'}>PNG (sRGB only)</option><option value="pdf">PDF (one file)</option>
          </select></label>
        {(opts.format === 'jpeg' || opts.format === 'pdf') && <Num label="Quality" value={opts.quality} onCommit={(v) => set('quality', Math.min(100, v))} unit="%" min={50} />}
      </div>
      <label className="check"><input type="checkbox" checked={opts.include_bleed} onChange={(e) => set('include_bleed', e.target.checked)} /> Include bleed</label>
      <label className="check"><input type="checkbox" checked={opts.crop_marks} onChange={(e) => set('crop_marks', e.target.checked)} /> Crop marks &amp; fold ticks</label>
      <h4>File names</h4>
      <label className="field wide"><span>Name (default: project name)</span>
        <input value={opts.base_name} placeholder={projectName} onChange={(e) => set('base_name', e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={opts.include_size} onChange={(e) => set('include_size', e.target.checked)} /> Add print size to the name</label>
      <div className="hint strong">{opts.format === 'pdf' ? `${stem}.pdf (one file, pages in order)` : `${stem}_${'1'.padStart(w, '0')}${sizeTag}.${ext}, ${stem}_${'2'.padStart(w, '0')}${sizeTag}.${ext} …`}</div>
      <div className="hint">Each print keeps its number from the album, even when you export only some pages.</div>

      <h4>Colour</h4>
      <div className="row">
        <button className={`seg ${opts.color_mode === 'srgb' ? 'on' : ''}`} onClick={() => setOpts({ ...opts, color_mode: 'srgb', icc_path: '' })}>sRGB</button>
        <button className={`seg ${opts.color_mode === 'cmyk' ? 'on' : ''}`} onClick={() => setOpts({ ...opts, color_mode: 'cmyk', icc_path: '', format: opts.format === 'png' ? 'tiff' : opts.format })}>CMYK</button>
      </div>
      {opts.color_mode === 'srgb' ? (
        <label className="field wide"><span>RGB profile</span>
          <select value={opts.icc_path === 'none' || opts.icc_path === '' ? opts.icc_path : opts.icc_path} onChange={(e) => e.target.value === '__browse' ? onPickIcc() : set('icc_path', e.target.value)}>
            <option value="">sRGB (embedded) – best for most labs</option>
            <option value="none">No profile embedded</option>
            {rgbProfiles.map((p) => <option key={p.path} value={p.path}>{p.name}</option>)}
            {opts.icc_path && !['none', ''].includes(opts.icc_path) && !rgbProfiles.some((p) => p.path === opts.icc_path) && <option value={opts.icc_path}>{opts.icc_path.split(/[\\/]/).pop()}</option>}
            <option value="__browse">Choose an ICC file…</option>
          </select></label>
      ) : (
        <>
          <label className="field wide"><span>CMYK profile</span>
            <select value={opts.icc_path} onChange={(e) => e.target.value === '__browse' ? onPickIcc() : set('icc_path', e.target.value)}>
              <option value="">{profiles.default_cmyk ? `Automatic – ${cmykProfiles.find((p) => p.path === profiles.default_cmyk)?.name ?? 'system profile'}` : 'Automatic – none found on this computer'}</option>
              {cmykProfiles.map((p) => <option key={p.path} value={p.path}>{p.name}</option>)}
              {opts.icc_path && opts.icc_path !== 'basic' && !cmykProfiles.some((p) => p.path === opts.icc_path) && <option value={opts.icc_path}>{opts.icc_path.split(/[\\/]/).pop()}</option>}
              <option value="basic">Basic conversion (no ICC profile)</option>
              <option value="__browse">Choose your lab's ICC file…</option>
            </select></label>
          {(opts.icc_path === 'basic' || (!opts.icc_path && !profiles.default_cmyk)) && <div className="hint warn">No CMYK profile: colours are converted with a basic formula and will not match a proof. Ask your print lab for their ICC profile and choose it above.</div>}
          {opts.icc_path === '' && profiles.default_cmyk && <div className="hint">Best accuracy: use the profile your print lab recommends. Use Preview to see a CMYK soft-proof.</div>}
        </>
      )}

      <h4>Pages</h4>
      <div className="row wrap">
        {(['current', 'all', 'range'] as const).map((s) => <button key={s} className={`seg ${opts.scope === s ? 'on' : ''}`} onClick={() => set('scope', s)}>{s === 'current' ? 'This page' : s === 'all' ? `All (${pages.length})` : 'Range'}</button>)}
      </div>
      {opts.scope === 'range' && <label className="field wide"><span>Pages</span><input value={opts.range} placeholder="e.g. 1-3, 5, 8" onChange={(e) => set('range', e.target.value)} /></label>}

      <h4>Destination</h4>
      <div className="row">
        <input className="grow" value={opts.out_dir} placeholder={isElectron ? 'Choose an export folder' : '/path/to/export/folder'} onChange={(e) => set('out_dir', e.target.value)} />
        {isElectron && <button className="small" onClick={onPickDir}>Browse…</button>}
      </div>
      <h4>Album info sheet (PDF)</h4>
      <label className="check"><input type="checkbox" checked={info.enabled} onChange={(e) => setInfo({ ...info, enabled: e.target.checked })} /> Also create an info sheet to send to the print lab</label>
      {info.enabled && (
        <div className="infobox">
          <div className="hint">A one-page PDF saved next to the prints: album, customer, print sizes and counts, your details. Tick what to include.</div>
          <label className="field wide"><span>Customer's name</span><input value={customer} placeholder="optional" onChange={(e) => setCustomer(e.target.value)} /></label>
          <label className="field wide"><span>Additional notes for the lab</span>
            <textarea rows={3} value={notes} placeholder="e.g. matte paper, mount on foam board, deliver by Friday" onChange={(e) => setNotes(e.target.value)} /></label>
          <div className="infochecks">
            {INFO_FIELDS.map((f) => {
              const missing = f.profile && !(f.profile === 'logo' ? profile?.logo : profile?.[f.profile]);
              const empty = (f.key === 'customer' && !customer.trim()) || (f.key === 'notes' && !notes.trim());
              return (
                <label key={f.key} className={`check ${missing || empty ? 'dimmed' : ''}`} title={missing ? 'Not filled in your photographer profile' : empty ? 'Nothing entered above' : ''}>
                  <input type="checkbox" checked={info.include[f.key as InfoField] && !missing} disabled={!!missing}
                    onChange={(e) => setInfo({ ...info, include: { ...info.include, [f.key]: e.target.checked } })} />{f.label}
                </label>
              );
            })}
          </div>
          <div className="hint">Language: <b>{profile?.languages[profile.language] ?? 'English'}</b> · <button className="linkbtn" onClick={onEditProfile}>edit photographer profile</button>{INFO_FIELDS.some((f) => f.profile && !(f.profile === 'logo' ? profile?.logo : profile?.[f.profile])) ? ' (greyed-out items are empty there)' : ''}</div>
        </div>
      )}

      {pages.some((p) => (analyses[p.id]?.summary.critical ?? 0) + (analyses[p.id]?.summary.warning ?? 0) > 0) && (
        <>
          <h4>Print-safety report</h4>
          {pages.map((p, i) => {
            const s = analyses[p.id]?.summary; if (!s || (s.critical + s.warning) === 0) return null;
            const first = analyses[p.id]!.issues.find((x) => x.severity !== 'info');
            return (
              <div key={p.id} className={`issue ${s.critical ? 'critical' : 'warning'}`} onClick={() => onGoto(i)}>
                <span className="sev">{s.critical ? '⛔' : '⚠'}</span>
                <span className="msg"><b>Page {i + 1}</b> – {s.critical} critical, {s.warning} warning · {first?.message}</span>
              </div>
            );
          })}
        </>
      )}
      {crit > 0 && <div className="hint bad">Fix critical issues (faces on folds / cut lines, low resolution) before sending to a lab.</div>}
      <button className="primary big" disabled={!!busy || !opts.out_dir} onClick={onExport}>{busy ?? (info.enabled ? 'Export prints + info sheet' : 'Export print-ready files')}</button>
      {lastFiles && <div className="hint">Saved to {lastFiles} <button className="small" onClick={onReveal}>Show in folder</button></div>}
    </div>
  );
}
