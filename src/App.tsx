import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, initApi, thumbUrl } from './api';
import ArrangeDialog from './components/ArrangeDialog';
import { ExportTab, IssueList, PageTab, PhotoTab } from './components/Inspector';
import Library from './components/Library';
import PageView, { ViewFlags } from './components/PageView';
import type { Cell, Crop, ExportOptions, Page, PageAnalysis, Photo, Project, SizeDef } from './types';
import { DEFAULT_SETTINGS, withZoom } from './util';

const EMPTY: Project = { name: 'Untitled album', photos: [], events: [], pages: [], settings: DEFAULT_SETTINGS };
const DEFAULT_EXPORT: ExportOptions = { mode: 'dpi', dpi: 300, long_edge_px: 4000, format: 'jpeg', quality: 95, include_bleed: true, crop_marks: false, icc: 'srgb', scope: 'all', range: '', out_dir: '' };
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function parseRange(s: string, n: number): number[] {
  const out = new Set<number>();
  for (const part of s.split(',')) {
    const m = part.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
    if (!m) continue;
    const a = +m[1], b = m[2] ? +m[2] : a;
    for (let i = Math.min(a, b); i <= Math.max(a, b); i++) if (i >= 1 && i <= n) out.add(i - 1);
  }
  return [...out].sort((x, y) => x - y);
}

function MiniPage({ page, photos }: { page: Page; photos: Map<string, Photo> }) {
  const s = Math.min(92 / page.width_mm, 84 / page.height_mm), W = page.width_mm * s, H = page.height_mm * s;
  return (
    <div className="mini" style={{ width: W, height: H, background: page.bg }}>
      {page.cells.map((c, i) => {
        const p = photos.get(c.photo_id); if (!p) return null;
        const cw = c.w * s, ch = c.h * s;
        const iw = cw / c.crop.w, ih = ch / c.crop.h;
        return (
          <div key={i} className="minicell" style={{ left: c.x * s, top: c.y * s, width: cw, height: ch }}>
            <img src={thumbUrl(p.id)} style={c.fit === 'contain' ? { width: '100%', height: '100%', objectFit: 'contain' } : { width: iw, height: ih, left: -c.crop.x * iw, top: -c.crop.y * ih }} alt="" draggable={false} />
          </div>
        );
      })}
      {page.folds.map((f, i) => f.orient === 'v' && <div key={i} className="minifold" style={{ left: f.pos_mm * s }} />)}
    </div>
  );
}

export default function App() {
  const [project, setProject] = useState<Project>(EMPTY);
  const [past, setPast] = useState<Project[]>([]);
  const [future, setFuture] = useState<Project[]>([]);
  const [sizes, setSizes] = useState<SizeDef[]>([]);
  const [engine, setEngine] = useState<string>('connecting…');
  const [pageIdx, setPageIdx] = useState(0);
  const [cellIdx, setCellIdx] = useState<number | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [analyses, setAnalyses] = useState<Record<string, PageAnalysis | undefined>>({});
  const [view, setView] = useState<ViewFlags>({ faces: true, safe: true, folds: true, bleed: true });
  const [tab, setTab] = useState<'page' | 'photo' | 'export'>('page');
  const [busy, setBusy] = useState<{ label: string; frac?: number } | null>(null);
  const [toast, setToast] = useState<{ msg: string; kind: 'info' | 'error' } | null>(null);
  const [arrangeOpen, setArrangeOpen] = useState(false);
  const [exportOpts, setExportOpts] = useState<ExportOptions>(DEFAULT_EXPORT);
  const [lastExport, setLastExport] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const dragSnap = useRef<Project | null>(null);
  const analysisKey = useRef<Record<string, string>>({});
  const projRef = useRef(project); projRef.current = project;

  const photos = useMemo(() => new Map(project.photos.map((p) => [p.id, p])), [project.photos]);
  const page: Page | undefined = project.pages[Math.min(pageIdx, project.pages.length - 1)];
  const analysis = page ? analyses[page.id] : undefined;
  const used = useMemo(() => {
    const m = new Map<string, number>();
    project.pages.forEach((p, i) => p.cells.forEach((c) => !m.has(c.photo_id) && m.set(c.photo_id, i)));
    return m;
  }, [project.pages]);
  const notify = useCallback((msg: string, kind: 'info' | 'error' = 'info') => { setToast({ msg, kind }); setTimeout(() => setToast((t) => (t?.msg === msg ? null : t)), kind === 'error' ? 8000 : 3500); }, []);

  /* ------------------------------------------------------------ project state */
  const commit = useCallback((next: Project, snapshot?: Project) => {
    setPast((p) => [...p.slice(-60), snapshot ?? projRef.current]); setFuture([]); setProject(next);
  }, []);
  const undo = () => setPast((p) => { if (!p.length) return p; setFuture((f) => [project, ...f]); setProject(p[p.length - 1]); return p.slice(0, -1); });
  const redo = () => setFuture((f) => { if (!f.length) return f; setPast((p) => [...p, project]); setProject(f[0]); return f.slice(1); });
  const replacePage = (idx: number, np: Page, history = true) => {
    const cur = projRef.current;
    const pages = cur.pages.map((p, i) => (i === idx ? np : p));
    history ? commit({ ...cur, pages }) : setProject({ ...cur, pages });
  };
  const guard = async <T,>(label: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy({ label });
    try { return await fn(); } catch (e: any) { notify(String(e?.message ?? e), 'error'); } finally { setBusy(null); }
  };

  /* ------------------------------------------------------------------ startup */
  useEffect(() => {
    (async () => {
      try {
        await initApi();
        const [h, s] = await Promise.all([api.health(), api.sizes()]);
        setSizes(s); setEngine(`engine ${h.version} · faces: ${h.face_backend}`);
      } catch (e: any) { setEngine('engine offline'); notify(`Cannot reach the Python engine: ${e.message}`, 'error'); }
    })();
  }, [notify]);

  /* ----------------------------------------------------------- page analysis */
  useEffect(() => {
    const t = setTimeout(async () => {
      for (const p of project.pages) {
        const key = JSON.stringify([p, p.cells.map((c) => photos.get(c.photo_id)?.id)]);
        if (analysisKey.current[p.id] === key) continue;
        analysisKey.current[p.id] = key;
        try { const a = await api.analyze(p, photos, exportOpts); setAnalyses((m) => ({ ...m, [p.id]: a })); } catch { /* ignore stale */ }
      }
    }, 250);
    return () => clearTimeout(t);
  }, [project.pages, photos, exportOpts.dpi]);

  /* ------------------------------------------------------------------- import */
  const pollJob = async <R,>(id: string, label: string): Promise<{ status: string; result: R; errors: any[] }> => {
    for (;;) {
      const j = await api.job<R>(id);
      setBusy({ label, frac: j.total ? j.done / j.total : undefined });
      if (j.status !== 'running') return j as any;
      await sleep(250);
    }
  };
  const importPaths = async (paths: string[]) => {
    if (!paths.length) return;
    await guard('Analysing photos…', async () => {
      const r = await api.importPhotos(paths, projRef.current.photos.map((p) => p.id));
      if (r.total === 0) { notify(r.skipped ? `Already imported (${r.skipped} photos)` : 'No supported photos found'); return; }
      const j = await pollJob<{ photos: Photo[] }>(r.job, 'Analysing photos…');
      const cur = projRef.current;
      commit({ ...cur, photos: [...cur.photos, ...j.result.photos] });
      notify(`Imported ${j.result.photos.length} photos${j.errors.length ? ` · ${j.errors.length} failed` : ''}${r.skipped ? ` · ${r.skipped} already in project` : ''}`, j.errors.length ? 'error' : 'info');
      if (j.errors.length) console.warn(j.errors);
    });
  };
  const askPath = (label: string) => window.prompt(label) ?? null;
  const importFilesBrowser = () => { const p = askPath('Absolute path of a photo or folder:'); if (p) importPaths([p]); };
  const importFolder = async () => {
    if (!window.albphoto) return importFilesBrowser();
    const d = await window.albphoto.pickFolder('Import a folder of photos'); if (d) importPaths([d]);
  };
  const importPhotosBtn = async () => (window.albphoto ? importPaths(await window.albphoto.pickPhotos()) : importFilesBrowser());

  /* ------------------------------------------------------------------ arrange */
  const runArrange = async (settings: Project['settings']) => {
    setArrangeOpen(false);
    await guard('Arranging by timeline & faces…', async () => {
      const res = await api.arrange(project.photos, settings);
      analysisKey.current = {}; setAnalyses({});
      commit({ ...project, photos: res.photos, events: res.events, pages: res.pages, settings: res.settings });
      setPageIdx(0); setCellIdx(null);
      notify(`${res.pages.length} pages from ${res.events.length} events${res.excluded.length ? ` · ${res.excluded.length} photos left out (duplicates / blurry)` : ''}`);
    });
  };

  /* --------------------------------------------------------------- page edits */
  const applyResult = (idx: number, r: { page: Page }) => replacePage(idx, r.page);
  const editStyle = (patch: Partial<Page>) => {
    if (!page) return;
    const text = 'title' in patch || 'caption' in patch;
    replacePage(pageIdx, { ...page, ...patch }, !text);
  };
  const editGeometry = (patch: Partial<Page>) => page && guard('Re-laying out…', async () => applyResult(pageIdx, await api.relayout({ ...clone(page), ...patch } as Page, photos)));
  const resizePage = (sizeId: string, orientation?: string) => page && guard('Resizing…', async () => applyResult(pageIdx, await api.resize(clone(page), photos, sizeId, orientation)));
  const relayoutPage = () => page && guard('Re-laying out…', async () => applyResult(pageIdx, await api.relayout(clone(page), photos)));
  const deletePage = (idx = pageIdx) => { const pages = project.pages.filter((_, i) => i !== idx); commit({ ...project, pages }); setPageIdx(Math.max(0, Math.min(idx, pages.length - 1))); setCellIdx(null); };
  const applyAll = () => page && guard('Applying to all pages…', async () => {
    const out: Page[] = [];
    for (const p of project.pages) {
      const np = { ...clone(p), margin: page.margin, gutter_mm: page.gutter_mm, bleed_mm: page.bleed_mm, bg: page.bg, border_mm: page.border_mm, border_color: page.border_color, radius_mm: page.radius_mm, trim_safety_mm: page.trim_safety_mm, full_bleed: page.full_bleed };
      out.push(p.id === page.id ? np : (await api.relayout(np, photos)).page);
    }
    commit({ ...project, pages: out });
  });

  const onCrop = (i: number, crop: Crop, final: boolean) => {
    if (!page) return;
    const cur = projRef.current;
    if (!dragSnap.current) dragSnap.current = cur;
    const np = { ...page, cells: page.cells.map((c, k) => (k === i ? { ...c, crop } : c)) };
    setProject({ ...cur, pages: cur.pages.map((p, k) => (k === pageIdx ? np : p)) });
    if (final) {
      const snap = dragSnap.current; dragSnap.current = null;
      if (snap && JSON.stringify(snap.pages[pageIdx]?.cells[i]?.crop) !== JSON.stringify(crop)) { setPast((p) => [...p.slice(-60), snap]); setFuture([]); }
    }
  };
  const onZoom = (z: number, final: boolean) => {
    if (!page || cellIdx == null) return;
    const cell = page.cells[cellIdx]; const p = photos.get(cell.photo_id); if (!p) return;
    onCrop(cellIdx, withZoom(cell, p, z), final);
  };
  const patchCell = async (patch: Partial<Cell>) => {
    if (!page || cellIdx == null) return;
    const np = { ...clone(page), cells: page.cells.map((c, k) => (k === cellIdx ? { ...c, ...patch } : c)) };
    if ('fit' in patch) await guard('Re-centring…', async () => applyResult(pageIdx, await api.recrop(np, photos, [cellIdx])));
    else replacePage(pageIdx, np);
  };
  const recropCells = (cells: number[]) => page && guard('Re-centring…', async () => applyResult(pageIdx, await api.recrop(clone(page), photos, cells)));
  const swapCells = (a: number, b: number) => {
    if (!page) return;
    const np = clone(page); [np.cells[a].photo_id, np.cells[b].photo_id] = [np.cells[b].photo_id, np.cells[a].photo_id];
    guard('Swapping…', async () => applyResult(pageIdx, await api.recrop(np, photos, [a, b])));
  };
  const dropPhoto = (i: number, photoId: string) => {
    if (!page) return;
    const np = clone(page); np.cells[i].photo_id = photoId; np.cells[i].fit = 'cover';
    guard('Placing photo…', async () => applyResult(pageIdx, await api.recrop(np, new Map([...photos]), [i])));
  };
  const removeCell = () => page && cellIdx != null && guard('Removing…', async () => {
    const ids = page.cells.filter((_, k) => k !== cellIdx).map((c) => c.photo_id);
    setCellIdx(null);
    if (!ids.length) return deletePage();
    applyResult(pageIdx, await api.relayout(clone(page), photos, ids));
  });
  const fixPage = () => page && guard('Auto-fixing…', async () => {
    const r = await api.autofix(clone(page), photos); applyResult(pageIdx, r);
    notify(r.fix.actions.length ? `Fixed: ${r.fix.actions.join(', ')}` : r.summary.critical ? 'Nothing more can be fixed automatically – try another print size or move the photo to another page' : 'Nothing to fix');
  });
  const fixAll = () => guard('Auto-fixing all pages…', async () => {
    const out: Page[] = [];
    for (let i = 0; i < project.pages.length; i++) { setBusy({ label: 'Auto-fixing all pages…', frac: i / project.pages.length }); out.push((await api.autofix(clone(project.pages[i]), photos)).page); }
    commit({ ...project, pages: out });
  });
  const newPageFromSelection = () => guard('Creating page…', async () => {
    const ids = project.photos.filter((p) => sel.has(p.id)).sort((a, b) => a.taken_at.localeCompare(b.taken_at)).map((p) => p.id);
    if (!ids.length) { notify('Select photos in the library first (Ctrl/Cmd-click for several)'); return; }
    const r = await api.newPage(ids, photos, project.settings, page?.size_id);
    const at = page ? pageIdx + 1 : 0;
    const pages = [...project.pages.slice(0, at), r.page, ...project.pages.slice(at)];
    commit({ ...project, pages }); setPageIdx(at); setCellIdx(null);
  });
  const addSelectionToPage = () => page && guard('Adding…', async () => {
    const ids = [...page.cells.map((c) => c.photo_id), ...project.photos.filter((p) => sel.has(p.id)).map((p) => p.id)];
    applyResult(pageIdx, await api.relayout(clone(page), photos, ids));
  });
  const toggleExclude = (id: string) => {
    const p = photos.get(id); if (!p) return;
    const excluded = p.excluded === true || (p.excluded == null && !!p.auto_excluded);
    const photosN = project.photos.map((x) => (x.id === id ? { ...x, excluded: !excluded } : x));
    let next: Project = { ...project, photos: photosN };
    if (!excluded) {      // being excluded: take it off any page
      const pages: Page[] = [];
      const affected = project.pages.filter((pg) => pg.cells.some((c) => c.photo_id === id));
      if (affected.length) {
        guard('Updating pages…', async () => {
          const map = new Map(photosN.map((x) => [x.id, x]));
          for (const pg of project.pages) {
            if (!pg.cells.some((c) => c.photo_id === id)) { pages.push(pg); continue; }
            const ids = pg.cells.filter((c) => c.photo_id !== id).map((c) => c.photo_id);
            if (ids.length) pages.push((await api.relayout(clone(pg), map, ids)).page);
          }
          commit({ ...next, pages });
        });
        return;
      }
    }
    commit(next);
  };

  /* --------------------------------------------------------------- file ops */
  const save = async (as = false) => {
    let path = project.path;
    if (!path || as) {
      path = window.albphoto ? (await window.albphoto.saveProjectPath(`${project.name}.albphoto`)) ?? undefined : window.prompt('Save project to (absolute path):', `${project.name}.albphoto`) ?? undefined;
      if (!path) return;
    }
    const name = path.split(/[\\/]/).pop()!.replace(/\.albphoto$/, '');
    const proj = { ...project, path, name };
    await guard('Saving…', async () => { await api.saveProject(path!, proj); setProject(proj); notify(`Saved ${path}`); });
  };
  const open = async () => {
    const path = window.albphoto ? await window.albphoto.openProjectPath() : window.prompt('Project file path:');
    if (!path) return;
    await guard('Opening…', async () => {
      const r = await api.loadProject(path);
      analysisKey.current = {}; setAnalyses({});
      setPast([]); setFuture([]); setProject({ ...r.project, path }); setPageIdx(0); setCellIdx(null);
      if (r.missing.length) notify(`${r.missing.length} photo file(s) are missing from disk`, 'error');
    });
  };
  const pickOutDir = async () => { const d = await window.albphoto?.pickFolder('Export folder'); if (d) setExportOpts((o) => ({ ...o, out_dir: d })); };
  const pickIcc = async () => { const f = await window.albphoto?.pickIcc(); if (f) setExportOpts((o) => ({ ...o, icc: f })); else if (!window.albphoto) { const v = window.prompt('ICC profile path'); if (v) setExportOpts((o) => ({ ...o, icc: v })); } };
  const doExport = () => guard('Exporting…', async () => {
    const idxs = exportOpts.scope === 'all' ? project.pages.map((_, i) => i) : exportOpts.scope === 'current' ? [pageIdx] : parseRange(exportOpts.range, project.pages.length);
    if (!idxs.length) { notify('No pages selected', 'error'); return; }
    const pgs = idxs.map((i) => project.pages[i]);
    const ids = new Set(pgs.flatMap((p) => p.cells.map((c) => c.photo_id)));
    const r = await api.exportPages(pgs, project.photos.filter((p) => ids.has(p.id)), exportOpts.out_dir, exportOpts);
    const j = await pollJob<{ files: { file: string; w_px: number; h_px: number }[] }>(r.job, 'Exporting…');
    if (j.status === 'error') throw new Error(j.errors[0]?.error ?? 'export failed');
    setLastExport(exportOpts.out_dir);
    const f = j.result.files[0];
    notify(`Exported ${j.result.files.length} page(s)${f ? ` · first: ${f.w_px}×${f.h_px}px` : ''}`);
  });
  const showPreview = () => page && guard('Rendering preview…', async () => { setPreviewUrl(await api.preview(clone(page), photos, 1800)); });

  /* --------------------------------------------------------------- shortcuts */
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
      else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
      else if (e.key === 'ArrowRight') setPageIdx((i) => Math.min(project.pages.length - 1, i + 1));
      else if (e.key === 'ArrowLeft') setPageIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h);
  });

  /* -------------------------------------------------------------------- render */
  const totals = useMemo(() => Object.values(analyses).reduce((a, x) => ({ c: a.c + (x?.summary.critical ?? 0), w: a.w + (x?.summary.warning ?? 0) }), { c: 0, w: 0 }), [analyses]);
  const selPhoto = page && cellIdx != null ? photos.get(page.cells[cellIdx]?.photo_id) : undefined;
  useEffect(() => { if (selPhoto) setTab((t) => (t === 'export' ? t : 'photo')); }, [cellIdx]);
  useEffect(() => { if (!selPhoto && tab === 'photo') setTab('page'); }, [selPhoto, tab]);

  return (
    <div className="app">
      <header className="toolbar">
        <div className="brand">◧ Albphoto</div>
        <button onClick={importPhotosBtn}>Import photos</button>
        <button onClick={importFolder}>Import folder</button>
        <button className="primary" onClick={() => setArrangeOpen(true)} disabled={!project.photos.length}>✦ Auto-arrange</button>
        <span className="sep" />
        <button onClick={undo} disabled={!past.length} title="Undo (Ctrl/Cmd+Z)">↶</button>
        <button onClick={redo} disabled={!future.length} title="Redo">↷</button>
        <button onClick={newPageFromSelection} disabled={!sel.size} title="Put the selected library photos on a new page">+ Page from selection</button>
        <button onClick={addSelectionToPage} disabled={!sel.size || !page}>Add selection to page</button>
        <span className="sep" />
        <button onClick={showPreview} disabled={!page}>Preview</button>
        <button onClick={open}>Open</button>
        <button onClick={() => save()}>Save</button>
        <span className="grow" />
        <input className="projname" value={project.name} onChange={(e) => setProject({ ...project, name: e.target.value })} />
        <span className="status">{project.photos.length} photos · {project.pages.length} pages{totals.c ? <b className="bad"> · {totals.c} critical</b> : null}{totals.w ? <b className="meh"> · {totals.w} warnings</b> : null}</span>
      </header>

      <aside className="left">
        <Library photos={project.photos} events={project.events} used={used} selected={sel}
          onSelect={(id, add) => setSel((s) => { const n = new Set(add ? s : []); n.has(id) ? n.delete(id) : n.add(id); return n; })}
          onOpenPage={(i) => { setPageIdx(i); setCellIdx(null); }} onToggleExclude={toggleExclude} />
      </aside>

      <main className="center">
        {page ? (
          <>
            <div className="canvasbar">
              <b>Page {pageIdx + 1} / {project.pages.length}</b> <span className="dim">{page.title}</span>
              <span className="grow" />
              {([['faces', 'Faces'], ['safe', 'Safe zones'], ['folds', 'Folds & cuts'], ['bleed', 'Bleed']] as const).map(([k, l]) => (
                <label key={k} className="check"><input type="checkbox" checked={view[k]} onChange={(e) => setView({ ...view, [k]: e.target.checked })} />{l}</label>
              ))}
            </div>
            <PageView page={page} photos={photos} issues={analysis?.issues ?? []} selected={cellIdx} view={view}
              onSelect={setCellIdx} onCrop={onCrop} onSwap={swapCells} onDropPhoto={dropPhoto} />
          </>
        ) : (
          <div className="welcome">
            <h1>Build print-ready albums, automatically.</h1>
            <ol>
              <li><b>Import</b> your photos or a whole folder – date taken, faces, sharpness and duplicates are analysed on this computer.</li>
              <li><b>Auto-arrange</b> into collage pages, photobook spreads or single prints in timeline order. Faces are kept off folds and cut lines.</li>
              <li><b>Fine-tune</b> each print (size, margins, crop, border), then <b>export</b> at the exact dpi or pixel size you need.</li>
            </ol>
            <div className="row"><button className="primary big" onClick={importFolder}>Import a folder</button><button className="big" onClick={importPhotosBtn}>Import photos</button></div>
            <div className="hint">{engine}</div>
          </div>
        )}
      </main>

      <aside className="right">
        <div className="tabs">
          {(['page', 'photo', 'export'] as const).map((t) => <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)} disabled={t === 'photo' && !selPhoto}>{t}</button>)}
        </div>
        <div className="rscroll">
          {page && tab === 'page' && <PageTab page={page} sizes={sizes} onStyle={editStyle} onGeometry={editGeometry} onResize={resizePage} onApplyAll={applyAll} onRelayout={relayoutPage} onDelete={() => deletePage()} />}
          {page && tab === 'photo' && selPhoto && cellIdx != null && (
            <PhotoTab page={page} cellIdx={cellIdx} photo={selPhoto} onCell={patchCell} onZoom={onZoom} onRecrop={() => recropCells([cellIdx])} onRemove={removeCell}
              singlePrint={page.cells.length === 1} onSetSize={(id) => resizePage(id)} />
          )}
          {tab === 'export' && <ExportTab opts={exportOpts} setOpts={setExportOpts} pages={project.pages} pageIdx={pageIdx} analyses={analyses} busy={busy ? busy.label : null}
            onExport={doExport} onPickDir={pickOutDir} onPickIcc={pickIcc} isElectron={!!window.albphoto} lastFiles={lastExport} onReveal={() => lastExport && window.albphoto?.openPath(lastExport)} onGoto={(i) => { setPageIdx(i); setCellIdx(null); setTab('page'); }} />}
          {!page && tab !== 'export' && <div className="empty">Nothing to edit yet.</div>}
        </div>
        {page && tab !== 'export' && (
          <div className="issuebox-wrap">
            <IssueList issues={analysis?.issues ?? []} onPick={(c) => setCellIdx(c)} onFixPage={fixPage} onFixCell={(c) => recropCells([c])} />
            {project.pages.length > 1 && <button className="small" onClick={fixAll}>Auto-fix all pages</button>}
          </div>
        )}
      </aside>

      <footer className="strip">
        {project.pages.map((p, i) => {
          const a = analyses[p.id];
          return (
            <div key={p.id} className={`stripitem ${i === pageIdx ? 'on' : ''}`} onClick={() => { setPageIdx(i); setCellIdx(null); }} title={p.title}>
              <MiniPage page={p} photos={photos} />
              <div className="num">{i + 1}{p.print_label ? ` · ${p.print_label}` : ''}</div>
              {a && (a.summary.critical > 0 ? <i className="dot critical" /> : a.summary.warning > 0 ? <i className="dot warning" /> : <i className="dot ok" />)}
            </div>
          );
        })}
        {!project.pages.length && <div className="hint">Pages appear here after Auto-arrange.</div>}
      </footer>

      {arrangeOpen && <ArrangeDialog initial={project.settings} sizes={sizes} photos={project.photos} onRun={runArrange} onClose={() => setArrangeOpen(false)} />}
      {previewUrl && <div className="modal" onMouseDown={() => { URL.revokeObjectURL(previewUrl); setPreviewUrl(null); }}><img className="previewimg" src={previewUrl} alt="Rendered preview" /></div>}
      {busy && <div className="busy"><div>{busy.label}</div>{busy.frac != null && <div className="bar"><i style={{ width: `${Math.round(busy.frac * 100)}%` }} /></div>}</div>}
      {toast && <div className={`toast ${toast.kind}`} onClick={() => setToast(null)}>{toast.msg}</div>}
    </div>
  );
}
