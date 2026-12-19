import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, selFace, selImg } from '../api';
import type { AutoResult, ScanItem, ScanResult, SelStyle, ShotRow, SmartStatus } from '../types';

type Poll = <R,>(id: string, label: string, unit?: string) => Promise<{ status: string; result: R; errors: any[]; took: number }>;
interface Props {
  folder: string;
  poll: Poll;
  onCancelJob: () => void;
  announce: (title: string, body: string, tookMs: number) => void;
  notify: (msg: string, kind?: 'info' | 'error') => void;
  onImport: (paths: string[]) => void;
  onClose: () => void;
}

const fmtBytes = (b: number) => (b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`);
const fmtTime = (iso: string) => { const d = new Date(iso); return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }); };
const fmtDay = (iso: string) => new Date(iso).toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
const baseName = (p: string) => p.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || p;

export default function Selector({ folder, poll, onCancelJob, announce, notify, onImport, onClose }: Props) {
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [stage, setStage] = useState<'scanning' | 'choose' | 'manual' | 'auto'>('scanning');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [startAt, setStartAt] = useState(0);
  const [reviewNote, setReviewNote] = useState<string | null>(null);

  useEffect(() => {
    let dead = false;
    (async () => {
      try {
        const r = await api.selectorScan(folder);
        const j = await poll<ScanResult>(r.job, 'Reading the folder…', 'files');
        if (dead) return;
        if (j.status !== 'done' || !j.result?.items?.length) {
          notify(j.status === 'cancelled' ? 'Cancelled' : 'No supported photos found in that folder', j.status === 'cancelled' ? 'info' : 'error');
          return onClose();
        }
        setScan(j.result); setStage('choose');
      } catch (e: any) { if (!dead) { notify(`Could not read the folder: ${e.message ?? e}`, 'error'); onClose(); } }
    })();
    return () => { dead = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [folder]);

  const finish = (ids: Set<string>) => {
    if (!scan) return;
    const paths = scan.items.filter((i) => ids.has(i.id)).map((i) => i.path);
    if (!paths.length) return notify('Nothing selected yet – press ENTER on a photo to select it.', 'error');
    onImport(paths);
  };

  if (stage === 'scanning' || !scan) return <div className="selector"><div className="selcenter dim">Reading the folder…</div></div>;

  if (stage === 'choose') {
    return (
      <div className="selector">
        <header className="selbar">
          <button onClick={onClose}>← Cancel</button>
          <b className="seltitle">Select photos from “{baseName(folder)}”</b>
          <span className="dim">{scan.items.length} photos · {scan.days.length} day{scan.days.length === 1 ? '' : 's'}</span>
        </header>
        <div className="selchoose">
          <h2>How do you want to choose?</h2>
          <div className="selcards">
            <button className="selcard" onClick={() => { setStartAt(0); setStage('manual'); }}>
              <span className="selico">👆</span><b>Manual</b>
              <span>Look through every photo full-screen. Scroll or use the arrow keys, press <kbd>ENTER</kbd> to keep a photo, then Finish.</span>
            </button>
            <button className="selcard" onClick={() => setStage('auto')}>
              <span className="selico">✨</span><b>Auto selection</b>
              <span>Pick a style (wedding, party…) and how many photos – Albphoto chooses the best ones for you. <em>Takes a while.</em></span>
            </button>
          </div>
          <button className="linklike" onClick={() => { if (window.confirm(`Import all ${scan.items.length} photos from this folder?`)) onImport(scan.items.map((i) => i.path)); }}>Or import all {scan.items.length} photos</button>
        </div>
      </div>
    );
  }

  if (stage === 'auto') {
    return <AutoPanel scan={scan} poll={poll} onCancelJob={onCancelJob} announce={announce} notify={notify}
      onBack={() => setStage('choose')} onFinish={finish}
      onReview={(ids, note) => { setSelected(new Set(ids)); setReviewNote(note); setStartAt(Math.max(0, scan.items.findIndex((i) => ids.includes(i.id)))); setStage('manual'); }} />;
  }

  return <Viewer scan={scan} selected={selected} setSelected={setSelected} startAt={startAt} note={reviewNote}
    onBack={() => { setReviewNote(null); setStage('choose'); }} onFinish={() => finish(selected)} />;
}

/* ============================================================================================ manual viewer */
const TW = 96;       // film-strip cell width

function Viewer({ scan, selected, setSelected, startAt, note, onBack, onFinish }: {
  scan: ScanResult; selected: Set<string>; setSelected: (s: Set<string>) => void; startAt: number; note: string | null; onBack: () => void; onFinish: () => void;
}) {
  const items = scan.items;
  const n = items.length;
  const [cur, setCur] = useState(Math.min(startAt, n - 1));
  const [advance, setAdvance] = useState(false);
  const [onlySel, setOnlySel] = useState(false);
  const curRef = useRef(cur); curRef.current = cur;
  const selRef = useRef(selected); selRef.current = selected;

  const it = items[cur];
  const order = useMemo(() => { const m = new Map<string, number>(); let k = 0; for (const i of items) if (selected.has(i.id)) m.set(i.id, ++k); return m; }, [items, selected]);

  const go = useCallback((to: number, dir = 0) => {
    if (onlySel && dir) {                              // "selected only": arrows hop between the photos you kept
      let k = curRef.current + dir;
      while (k >= 0 && k < n && !selRef.current.has(items[k].id)) k += dir;
      if (k >= 0 && k < n) setCur(k);
      return;
    }
    setCur(Math.max(0, Math.min(n - 1, to)));
  }, [n, onlySel, items]);

  const toggle = useCallback((id: string) => {
    const s = new Set(selRef.current); s.has(id) ? s.delete(id) : s.add(id); setSelected(s);
  }, [setSelected]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA')) return;
      const c = curRef.current;
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { go(c + 1, 1); e.preventDefault(); }
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { go(c - 1, -1); e.preventDefault(); }
      else if (e.key === 'PageDown') { go(c + 10); e.preventDefault(); }
      else if (e.key === 'PageUp') { go(c - 10); e.preventDefault(); }
      else if (e.key === 'Home') { go(0); e.preventDefault(); }
      else if (e.key === 'End') { go(n - 1); e.preventDefault(); }
      else if (e.key === 'Enter') {
        toggle(items[c].id); e.preventDefault();
        if (advance) go(c + 1, 1);
      } else if (e.key === 'Escape') onBack();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [go, toggle, items, n, advance, onBack]);

  // mouse wheel anywhere over the viewer or the strip = previous / next photo
  const wheelAcc = useRef(0), wheelAt = useRef(0);
  const onWheel = (e: React.WheelEvent) => {
    const d = Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
    wheelAcc.current += d;
    const now = performance.now();
    if (Math.abs(wheelAcc.current) >= 40 && now - wheelAt.current > 45) {
      const dir = wheelAcc.current > 0 ? 1 : -1;
      wheelAcc.current = 0; wheelAt.current = now;
      go(curRef.current + dir, dir);
    }
  };

  // preload neighbours so scrolling feels instant
  useEffect(() => {
    for (const k of [cur + 1, cur - 1, cur + 2]) if (items[k]) { const im = new Image(); im.src = selImg(scan.scan_id, items[k].id, 'p'); }
  }, [cur, items, scan.scan_id]);

  const isSel = selected.has(it.id);
  return (
    <div className="selector" onWheel={onWheel}>
      <header className="selbar">
        <button onClick={onBack} title="Esc">← Back</button>
        <b className="seltitle">{baseName(scan.folder)}</b>
        <span className="selcount"><b>{selected.size}</b> selected <span className="dim">of {n}</span></span>
        <button className="small" onClick={() => setSelected(new Set(items.map((i) => i.id)))}>Select all</button>
        <button className="small" onClick={() => setSelected(new Set())} disabled={!selected.size}>Clear</button>
        <label className="check"><input type="checkbox" checked={onlySel} onChange={(e) => setOnlySel(e.target.checked)} />Arrows jump between selected</label>
        <label className="check"><input type="checkbox" checked={advance} onChange={(e) => setAdvance(e.target.checked)} />Next after ENTER</label>
        <span className="grow" />
        <button className="primary" disabled={!selected.size} onClick={onFinish}>Finish – import {selected.size} photo{selected.size === 1 ? '' : 's'}</button>
      </header>
      {note && <div className="selnote">{note}</div>}

      <div className={`selstage ${isSel ? 'sel' : ''}`} onClick={() => toggle(it.id)} title="Click or press ENTER to select / unselect">
        <img key={it.id} className="selbig" src={selImg(scan.scan_id, it.id, 'p')} alt={it.name} draggable={false} />
        <div className="selinfo">
          <div className="selfile">{it.name}</div>
          <div className="dim">{fmtDay(it.taken_at)} · {fmtTime(it.taken_at)}{it.time_source !== 'exif' ? ` (from ${it.time_source === 'file' ? 'file date' : 'file name'})` : ''}</div>
          <div className="dim">{it.w}×{it.h} · {fmtBytes(it.bytes)}{it.rel !== it.name ? ` · ${it.rel.slice(0, it.rel.length - it.name.length)}` : ''}</div>
        </div>
        <div className="selpos">{cur + 1} / {n}</div>
        <div className={`selmark ${isSel ? 'on' : ''}`}>{isSel ? <>✓ Selected <b>#{order.get(it.id)}</b> of {selected.size}</> : <>Press <kbd>ENTER</kbd> to select</>}</div>
        <button className="selnav l" onClick={(e) => { e.stopPropagation(); go(cur - 1, -1); }} disabled={cur === 0} aria-label="Previous photo">‹</button>
        <button className="selnav r" onClick={(e) => { e.stopPropagation(); go(cur + 1, 1); }} disabled={cur === n - 1} aria-label="Next photo">›</button>
      </div>

      <Timeline scan={scan} cur={cur} selected={selected} onJump={(i) => setCur(i)} />
      <Filmstrip scan={scan} cur={cur} selected={selected} onJump={(i) => setCur(i)} onToggle={toggle} />
      <div className="selhelp dim">Scroll or <kbd>←</kbd> <kbd>→</kbd> to move · <kbd>ENTER</kbd> select · <kbd>PgUp</kbd>/<kbd>PgDn</kbd> ±10 · <kbd>Home</kbd>/<kbd>End</kbd> · <kbd>Esc</kbd> back</div>
    </div>
  );
}

/** Lightroom-style ruler: the whole folder in capture order, split by day, green ticks where you have selected, white marker = you are here. */
function Timeline({ scan, cur, selected, onJump }: { scan: ScanResult; cur: number; selected: Set<string>; onJump: (i: number) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  const n = scan.items.length;
  useEffect(() => {
    const el = wrap.current; if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth)); ro.observe(el); setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const cv = ref.current; if (!cv) return;
    const dpr = window.devicePixelRatio || 1, h = 46;
    cv.width = w * dpr; cv.height = h * dpr; cv.style.width = `${w}px`; cv.style.height = `${h}px`;
    const g = cv.getContext('2d')!; g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    g.font = '11px system-ui, sans-serif'; g.textBaseline = 'top';
    scan.days.forEach((d, k) => {
      const x0 = (d.start / n) * w, x1 = ((d.start + d.count) / n) * w;
      g.fillStyle = k % 2 ? '#1b1f27' : '#232832'; g.fillRect(x0, 0, x1 - x0, h);
      g.fillStyle = '#2f3542'; g.fillRect(x0, 0, 1, h);
      if (x1 - x0 > 64) { g.fillStyle = '#9aa3b2'; g.save(); g.beginPath(); g.rect(x0 + 1, 0, x1 - x0 - 2, 16); g.clip(); g.fillText(d.day, x0 + 6, 3); g.restore(); }
    });
    g.fillStyle = '#34c27a';
    scan.items.forEach((it, i) => { if (selected.has(it.id)) { const x = ((i + 0.5) / n) * w; g.fillRect(Math.round(x) - 1, 20, 2, 24); } });
    g.fillStyle = '#3a4150';
    scan.items.forEach((it, i) => { if (!selected.has(it.id) && n <= 400) { const x = ((i + 0.5) / n) * w; g.fillRect(Math.round(x), 36, 1, 8); } });
  }, [w, scan, selected, n]);
  const at = (e: React.PointerEvent) => { const r = wrap.current!.getBoundingClientRect(); return Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) / r.width) * n))); };
  return (
    <div className="seltl" ref={wrap} onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture?.(e.pointerId); onJump(at(e)); }}
      onPointerMove={(e) => { if (e.buttons & 1) onJump(at(e)); }} title="Timeline of the folder – click or drag to jump">
      <canvas ref={ref} />
      <div className="seltlmark" style={{ left: `${((cur + 0.5) / n) * 100}%` }}><i /></div>
      <div className="seltlhere" style={{ left: `${Math.min(92, Math.max(8, ((cur + 0.5) / n) * 100))}%` }}>{fmtTime(scan.items[cur].taken_at)} · {new Date(scan.items[cur].taken_at).toLocaleDateString([], { day: 'numeric', month: 'short' })}</div>
    </div>
  );
}

/** Film strip: thumbnails centred on the current photo (only the visible ones are in the page, so 10 000 photos stay smooth). */
function Filmstrip({ scan, cur, selected, onJump, onToggle }: { scan: ScanResult; cur: number; selected: Set<string>; onJump: (i: number) => void; onToggle: (id: string) => void }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(900);
  useEffect(() => {
    const el = wrap.current; if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth)); ro.observe(el); setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const half = Math.ceil(w / TW / 2) + 3;
  const from = Math.max(0, cur - half), to = Math.min(scan.items.length - 1, cur + half);
  const cells = [];
  for (let i = from; i <= to; i++) {
    const it = scan.items[i];
    cells.push(
      <div key={it.id} className={`film ${i === cur ? 'cur' : ''} ${selected.has(it.id) ? 'sel' : ''}`} style={{ left: i * TW, width: TW }}
        onClick={() => onJump(i)} onDoubleClick={() => onToggle(it.id)} title={`${it.name}\n${fmtDay(it.taken_at)} ${fmtTime(it.taken_at)}`}>
        <img src={selImg(scan.scan_id, it.id, 't')} alt="" loading="lazy" draggable={false} />
        {selected.has(it.id) && <i className="filmck">✓</i>}
        <span className="filmname">{it.name}</span>
      </div>,
    );
  }
  return (
    <div className="selfilm" ref={wrap}>
      <div className="selfilmtrack" style={{ width: scan.items.length * TW, transform: `translateX(${w / 2 - (cur + 0.5) * TW}px)` }}>{cells}</div>
    </div>
  );
}

/* ============================================================================================= auto selection */
const COUNTS = [10, 20, 30, 40];

function AutoPanel({ scan, poll, onCancelJob: _c, announce, notify, onBack, onFinish, onReview }: {
  scan: ScanResult; poll: Poll; onCancelJob: () => void; announce: Props['announce']; notify: Props['notify'];
  onBack: () => void; onFinish: (ids: Set<string>) => void; onReview: (ids: string[], note: string) => void;
}) {
  const [styles, setStyles] = useState<SelStyle[]>([]);
  const [peopleReady, setPeopleReady] = useState(true);
  const [smart, setSmart] = useState<SmartStatus | null>(null);
  const [useSmart, setUseSmart] = useState(true);
  const [smartUsed, setSmartUsed] = useState(false);
  const [style, setStyle] = useState('wedding');
  const [opts, setOpts] = useState<Record<string, boolean>>({});
  const [count, setCount] = useState(20);
  const [phase, setPhase] = useState<'setup' | 'result'>('setup');
  const [res, setRes] = useState<AutoResult | null>(null);
  const [featured, setFeatured] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [rows, setRows] = useState<ShotRow[]>([]);
  const [listText, setListText] = useState('');
  const [presets, setPresets] = useState<{ preset: string; text: string }[]>([]);
  const st = styles.find((s) => s.id === style);

  useEffect(() => { api.selectorStyles().then((r) => { setStyles(r.styles); setPeopleReady(r.people_ready); setSmart(r.smart); const s = r.styles.find((x) => x.id === 'wedding') ?? r.styles[0]; setStyle(s.id); setOpts(Object.fromEntries(s.options.map((o) => [o.key, o.default]))); }).catch((e) => notify(String(e.message ?? e), 'error')); api.parseShotlist('').then((r) => setPresets(r.presets)).catch(() => {}); }, [notify]);
  const pickStyle = (s: SelStyle) => { setStyle(s.id); setOpts(Object.fromEntries(s.options.map((o) => [o.key, o.default]))); setFeatured(null); };

  const select = useCallback(async (feat: string[] | null) => {
    try { const r = await api.selectorSelect(scan.scan_id, { style, options: opts, count, featured: feat, shotlist: rows }); setRes(r); if (feat === null) setFeatured(r.featured); }
    catch (e: any) { notify(`Selection failed: ${e.message ?? e}`, 'error'); }
  }, [scan.scan_id, style, opts, count, rows, notify]);

  // after the long analysis, changing options / count / people re-picks instantly
  useEffect(() => {
    if (phase !== 'result') return;
    const t = setTimeout(() => { select(featured); }, 150);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, style, opts, count, featured, rows]);

  const addRows = async (text: string) => {
    if (!text.trim()) return;
    if (text === listText) setListText('');               // clear at once, so typing the next line is never wiped by the reply
    try {
      const r = await api.parseShotlist(text);
      if (!r.rows.length) { notify('Could not find anything to add in that text.', 'error'); if (text === listText) setListText(text); return; }
      setRows((cur) => {
        const have = new Set(cur.map((x) => x.text.toLowerCase()));
        const add = r.rows.filter((x) => !have.has(x.text.toLowerCase())).map((x, i) => ({ ...x, id: `u${Date.now()}${i}` }));
        return [...cur, ...add];
      });
    } catch (e: any) { notify(`Could not read the list: ${e.message ?? e}`, 'error'); }
  };
  const setWeight = (id: string, d: number) => setRows((cur) => cur.map((r) => (r.id === id ? { ...r, weight: Math.max(1, Math.min(5, r.weight + d)) } : r)));
  const hasFree = rows.some((r) => !r.preset);
  const listOn = rows.length > 0;

  const downloadSmart = async () => {
    setBusy(true);
    try {
      const r = await api.smartDownload(true);
      const j = await poll(r.job, 'Downloading the smart model (one time)…', 'MB');
      if (j.status === 'done') { setSmart(await api.smartStatus()); setUseSmart(true); notify('Smart model installed – it works offline from now on.'); }
      else if (j.status === 'cancelled') notify('Download cancelled – you can resume it later.');
      else notify(`Download failed: ${j.errors?.[0]?.error ?? 'unknown error'}. Check your internet connection and try again.`, 'error');
    } catch (e: any) { notify(`Download failed: ${e.message ?? e}`, 'error'); } finally { setBusy(false); }
  };
  const removeSmart = async () => { if (window.confirm('Remove the smart model from this computer? You can download it again later.')) setSmart(await api.smartRemove()); };

  const start = async () => {
    setBusy(true);
    try {
      const r = await api.selectorAnalyze(scan.scan_id, !!smart?.installed && useSmart);
      const j = await poll<{ analysed: number; smart: boolean }>(r.job, 'Auto selection – analysing photos…', 'photos');
      if (j.status === 'cancelled') { notify('Auto selection cancelled.'); return; }
      if (j.status !== 'done') { notify('Auto selection failed.', 'error'); return; }
      announce('Albphoto: auto selection ready', `${j.result.analysed} photos analysed – your picks are ready to review.`, j.took);
      setSmartUsed(!!j.result.smart); setFeatured(null); setPhase('result');
    } catch (e: any) { notify(`Auto selection failed: ${e.message ?? e}`, 'error'); } finally { setBusy(false); }
  };

  const picks = res?.selected ?? [];
  const byId = useMemo(() => new Map(scan.items.map((i) => [i.id, i])), [scan.items]);
  const ids = picks.map((p) => p.id);
  const togglePerson = (id: string) => setFeatured((f) => { const s = new Set(f ?? res?.featured ?? []); s.has(id) ? s.delete(id) : s.add(id); return [...s]; });

  return (
    <div className="selector">
      <header className="selbar">
        <button onClick={onBack} disabled={busy}>← Back</button>
        <b className="seltitle">Auto selection · “{baseName(scan.folder)}”</b>
        <span className="dim">{scan.items.length} photos</span>
        <span className="grow" />
        {phase === 'result' && <>
          <button onClick={() => onReview(ids, 'Auto-picked photos are selected – press ENTER to add or remove any, then Finish.')} disabled={!ids.length}>Review &amp; adjust</button>
          <button className="primary" onClick={() => onFinish(new Set(ids))} disabled={!ids.length}>Finish – import {ids.length} photos</button>
        </>}
      </header>
      <div className="autobody">
        <div className="autoside">
          <div className="warnbox">
            <b>⏳ Auto selection takes a while</b>
            <p>Albphoto has to look at <b>every photo in the folder</b>: sharpness, exposure, eyes closed, faces, who is who, near-duplicates. That is heavy work for the computer – plan on <b>a few minutes per 1,000 photos</b> (more on an older computer), and <b>15 minutes or more</b> for a big wedding with several thousand. A live time estimate is shown while it runs.</p>
            <p>The smart model makes each photo take a little longer, in return for better picks.</p>
            <p>You can cancel at any time, keep using other apps, and Albphoto will notify you when it is done. Photos are remembered, so asking again – or importing the picks afterwards – is quick. For a fast pass, use Manual instead.</p>
          </div>

          <div className={`smartbox ${smart?.installed ? 'on' : ''}`}>
            {smart?.installed ? (
              <>
                <label className="check"><input type="checkbox" checked={useSmart} disabled={busy || phase === 'result'} onChange={(e) => setUseSmart(e.target.checked)} /><b>🧠 Use the smart model</b></label>
                <div className="dim">Tries to understand what is in each photo (kiss, first dance, rings, cake, décor…), skips junk shots, and guesses bride and groom. Installed – works offline. <button className="linklike" onClick={removeSmart} disabled={busy}>Remove</button></div>
                {!smart.text_installed && <div className="dim">To also use <b>your own words</b> in the shot list (anything beyond the ready-made shot types) add the text part: <button onClick={downloadSmart} disabled={busy}>Add text understanding ({smart.text_mb} MB)</button></div>}
              </>
            ) : (
              <>
                <b>🧠 Smart model <span className="dim">(optional)</span></b>
                <div className="dim">Without it Albphoto judges photos by sharpness, faces and timing only. The smart model (about {(smart?.mb ?? 89) + (smart?.text_mb ?? 65)} MB, one-time download, then fully offline) also tries to recognise kisses, first dance, rings, cake and décor, drops junk shots and guesses who the bride and groom are (it is a guess – you can always correct it).</div>
                <button onClick={downloadSmart} disabled={busy || !smart}>Download smart model ({(smart?.mb ?? 89) + (smart?.text_mb ?? 65)} MB)</button>
              </>
            )}
          </div>

          <h3>Shot list <span className="dim">(optional)</span></h3>
          <div className="shotbox">
            <textarea value={listText} placeholder={'Say what you want in the album – one per line or in a sentence, e.g.\n• bride preparations\n• close-ups\n• portraits\n• groups\n• dancing pictures of the groom and bride'}
              onChange={(e) => setListText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); addRows(listText); } }} rows={4} disabled={busy} />
            <div className="shotadd"><button onClick={() => addRows(listText)} disabled={busy || !listText.trim()}>Add to list</button><span className="dim">or tap to add:</span></div>
            <div className="chips">{presets.map((p) => <button key={p.preset} className="chip" onClick={() => addRows(p.text)} disabled={busy}>+ {p.text}</button>)}</div>
            {listOn && (
              <ul className="shotrows">
                {rows.map((r) => {
                  const rr = res?.rows?.find((x) => x.id === r.id);
                  return (
                    <li key={r.id}>
                      <span className="shotname">{r.text}{!r.preset && <i className="tg" title="Matched by the smart model's text part">your words</i>}</span>
                      <span className="shotw"><button className="small" onClick={() => setWeight(r.id, -1)} disabled={r.weight <= 1} aria-label="Fewer">−</button><b>×{r.weight}</b><button className="small" onClick={() => setWeight(r.id, 1)} disabled={r.weight >= 5} aria-label="More">+</button></span>
                      <button className="small" onClick={() => setRows((cur) => cur.filter((x) => x.id !== r.id))} aria-label="Remove">✕</button>
                      {rr && <span className={`shotgot ${rr.got < rr.wanted ? 'warn' : ''}`}>{rr.got} picked{rr.got < rr.wanted || rr.got > rr.wanted ? ` (asked ${rr.wanted})` : ''}{rr.note ? ` – ${rr.note}` : ''}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
            {hasFree && !smart?.text_installed && <div className="warnline">Lines in your own words need the smart model's text part (see above). Ready-made shot types work without it.</div>}
            {listOn && <div className="dim">With a shot list, the picks are shared between the lines (use ×2, ×3 for more of one). The style options below for groups, details and key moments are replaced by the list.</div>}
          </div>

          <h3>Style</h3>
          <div className="autostyles">
            {styles.map((s) => (
              <button key={s.id} className={`autostyle ${style === s.id ? 'on' : ''}`} onClick={() => pickStyle(s)} disabled={busy}>
                <span className="selico">{s.icon}</span><b>{s.label}</b><span className="dim">{s.blurb}</span>
              </button>
            ))}
          </div>

          <h3>Options</h3>
          <div className="autoopts">
            {st?.options.map((o) => (
              <label key={o.key} className={`check ${(o.key === 'moments' && !(smart?.installed && (useSmart || phase === 'result'))) || (listOn && ['groups', 'details', 'moments', 'featured'].includes(o.key)) ? 'off' : ''}`}><input type="checkbox" disabled={(o.key === 'moments' && !(smart?.installed && (useSmart || phase === 'result'))) || (listOn && ['groups', 'details', 'moments', 'featured'].includes(o.key))} checked={!!opts[o.key]} onChange={(e) => setOpts({ ...opts, [o.key]: e.target.checked })} />{o.label}</label>
            ))}
          </div>

          <h3>How many photos?</h3>
          <div className="autocounts">
            {COUNTS.map((c) => <button key={c} className={count === c ? 'on' : ''} onClick={() => setCount(c)}>{c}</button>)}
            <label className="dim">or <input type="number" min={1} max={500} value={count} onChange={(e) => setCount(Math.max(1, Math.min(500, +e.target.value || 1)))} style={{ width: 64 }} /></label>
          </div>

          {phase === 'setup' && <button className="primary big" onClick={start} disabled={busy || !st}>Start auto selection</button>}
          {phase === 'result' && <button className="small" onClick={start} disabled={busy}>Re-analyse folder</button>}
          {!peopleReady && <p className="dim">Face recognition model not found – photos are chosen without identifying people.</p>}
        </div>

        <div className="automain">
          {phase === 'setup' && <div className="autoempty"><div className="selico big">{st?.icon ?? '✨'}</div><p>{st?.blurb}</p><p className="dim">Press <b>Start auto selection</b> when you are ready. After the analysis you can change the options and the number and the picks update instantly.</p></div>}
          {phase === 'result' && res && (
            <>
              {st && (st.needs_people || rows.some((r) => r.who)) && (
                <div className="autopeople">
                  <h3>{st.needs_people ? st.people : 'People in your list'} <span className="dim">– tap to change who matters</span></h3>
                  {res.people.length === 0 ? <div className="dim">No recurring faces found.</div> : (
                    <div className="persons">
                      {res.people.map((p) => {
                        const on = (featured ?? res.featured).includes(p.id);
                        return (
                          <button key={p.id} className={`person ${on ? 'on' : ''}`} onClick={() => togglePerson(p.id)} title={`${p.photos} photos`}>
                            <img src={selFace(scan.scan_id, p.id)} alt="" /><span>{p.role ? (p.role === 'bride' ? 'Bride?' : 'Groom?') : `${p.photos} photos`}</span>{on && <i>✓</i>}
                          </button>
                        );
                      })}
                    </div>
                  )}
                  {style === 'wedding' && <div className="dim small">{res.people.some((p) => p.role) ? 'The smart model picked the bride and groom from their clothes – a guess, so check the faces and tap to change.' : smartUsed ? 'Could not tell who is the bride and groom, so the two most photographed people are used. Tap faces to change.' : 'Albphoto assumes the bride and groom are the two most photographed people. Tap faces to change (the smart model can also try to recognise them from their clothes).'}</div>}
                </div>
              )}
              <div className="autosummary"><b>{ids.length}</b> photos picked from {res.pool} good candidates ({res.analysed} analysed)
                {res.notes.map((n) => <div key={n} className="warnline">{n}</div>)}</div>
              <div className="autogrid">
                {picks.map((p) => { const it = byId.get(p.id) as ScanItem; return (
                  <div key={p.id} className="autocell" title={it.name}>
                    <img src={selImg(scan.scan_id, p.id, 't')} alt={it.name} loading="lazy" />
                    <span className="autoname">{it.name}</span>
                    <span className="autotags">{p.tags.map((t) => <i key={t} className={`tg ${['featured', 'group', 'detail', 'smile'].includes(t) ? t : ''}`}>{t}</i>)}</span>
                  </div>
                ); })}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
