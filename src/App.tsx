import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, initApi } from './api';
import ArrangeDialog from './components/ArrangeDialog';
import BusyOverlay, { Busy } from './components/BusyOverlay';
import Home from './components/Home';
import { ExportTab, IssueList, PageTab, PhotoTab } from './components/Inspector';
import LayoutsTab from './components/LayoutsTab';
import Library from './components/Library';
import MiniPage from './components/MiniPage';
import ProfileDialog, { ProfileChip } from './components/ProfileDialog';
import PageView, { ViewFlags } from './components/PageView';
import Selector from './components/Selector';
import type { Cell, ColorProfile, Crop, ExportOptions, InfoOptions, LayoutSuggestion, Page, PageAnalysis, Photo, Profile, Project, SizeDef } from './types';
import { DEFAULT_INFO, DEFAULT_SETTINGS, withZoom } from './util';

const EMPTY: Project = { name: 'Untitled album', photos: [], events: [], pages: [], settings: DEFAULT_SETTINGS };
const DEFAULT_EXPORT: ExportOptions = { mode: 'dpi', dpi: 300, long_edge_px: 4000, format: 'jpeg', quality: 95, include_bleed: true, crop_marks: false, scope: 'all', range: '', out_dir: '', color_mode: 'srgb', icc_path: '', base_name: '', include_size: false };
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
  const [tab, setTab] = useState<'page' | 'layouts' | 'photo' | 'export'>('page');
  const [profile, setProfile] = useState<Profile | null>(null);
  const [profileOpen, setProfileOpen] = useState(false);
  const [busy, setBusy] = useState<Busy | null>(null);
  const activeJob = useRef<string | null>(null);
  const [toast, setToast] = useState<{ msg: string; kind: 'info' | 'error' } | null>(null);
  const [arrangeOpen, setArrangeOpen] = useState(false);
  const [selectorFolder, setSelectorFolder] = useState<string | null>(null);
  const [exportOpts, setExportOpts] = useState<ExportOptions>(DEFAULT_EXPORT);
  const [ready, setReady] = useState(false);
  const [screen, setScreen] = useState<'home' | 'editor'>('home');
  const [homeKey, setHomeKey] = useState(0);
  const [saveState, setSaveState] = useState<'saved' | 'saving' | 'error'>('saved');
  const [profiles, setProfiles] = useState<{ profiles: ColorProfile[]; default_cmyk: string | null }>({ profiles: [], default_cmyk: null });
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
        await initApi(); setReady(true);
        const [h, s] = await Promise.all([api.health(), api.sizes()]);
        api.colorProfiles().then(setProfiles).catch(() => {});
        api.profile().then((p) => { setProfile(p); if (!p.onboarded) setProfileOpen(true); }).catch(() => {});
        setSizes(s); setEngine(`engine ${h.version} · faces: ${h.face_backend}`);
      } catch (e: any) { setReady(true); setEngine('engine offline'); notify(`Cannot reach the Python engine: ${e.message}`, 'error'); }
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
  const pollJob = async <R,>(id: string, label: string, unit = 'photos'): Promise<{ status: string; result: R; errors: any[]; took: number }> => {
    const startedAt = Date.now();
    activeJob.current = id;
    try {
      for (;;) {
        const j = await api.job<R>(id);
        const frac = j.total ? j.done / j.total : undefined;
        setBusy({ label, frac, done: j.done, total: j.total, startedAt, jobId: id, current: j.current, cached: j.cached, cancelling: j.status === 'cancelling', unit });
        window.albphoto?.jobProgress(frac ?? -1);
        if (j.status !== 'running' && j.status !== 'cancelling') return { ...(j as any), took: Date.now() - startedAt };
        await sleep(250);
      }
    } finally { activeJob.current = null; window.albphoto?.jobProgress(-1); }
  };
  const cancelJob = () => {
    const id = activeJob.current; if (!id) return;
    setBusy((b) => (b ? { ...b, cancelling: true } : b));
    api.cancelJob(id).catch((e) => notify(`Could not cancel: ${e.message ?? e}`, 'error'));
  };
  /** Tell the user a long task is done even if they switched to another app (system notification, dock bounce / taskbar flash). */
  const announce = (title: string, body: string, tookMs: number) => {
    if (tookMs < 8000) return;                           // quick jobs: the on-screen message is enough
    if (window.albphoto) { window.albphoto.jobNotify(title, body).catch(() => {}); return; }
    if (document.hidden && 'Notification' in window) {
      if (Notification.permission === 'granted') new Notification(title, { body });
      else if (Notification.permission === 'default') Notification.requestPermission();
    }
  };
  const importPaths = async (paths: string[]) => {
    if (!paths.length) return;
    await guard('Analysing photos…', async () => {
      const r = await api.importPhotos(paths, projRef.current.photos.map((p) => p.id));
      if (r.total === 0) { notify(r.skipped ? `Already imported (${r.skipped} photos)` : 'No supported photos found'); return; }
      const j = await pollJob<{ photos: Photo[] }>(r.job, 'Analysing photos…');
      const cur = projRef.current;
      const got = j.result.photos.length;
      if (got) commit({ ...cur, photos: [...cur.photos, ...j.result.photos] });
      const msg = j.status === 'cancelled'
        ? `Cancelled – kept the ${got} photo${got === 1 ? '' : 's'} analysed so far (${r.total - got - j.errors.length} not imported). Import the folder again to add the rest.`
        : `Imported ${got} photos${j.errors.length ? ` · ${j.errors.length} failed` : ''}${r.skipped ? ` · ${r.skipped} already in project` : ''}`;
      notify(msg, j.errors.length ? 'error' : 'info');
      if (j.status !== 'cancelled') announce('Albphoto: photos analysed', `${got} photos are ready to arrange.`, j.took);
      if (j.errors.length) console.warn(j.errors);
    });
  };
  const askPath = (label: string) => window.prompt(label) ?? null;
  const importFilesBrowser = () => { const p = askPath('Absolute path of a photo or folder:'); if (p) importPaths([p]); };
  /** "Import folder" opens the Selector: choose photos by hand, let Auto pick, or import everything. */
  const importFolder = async () => {
    const d = window.albphoto ? await window.albphoto.pickFolder('Choose a folder of photos') : askPath('Absolute path of a folder:');
    if (d) setSelectorFolder(d);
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
  const applyLayout = (sug: LayoutSuggestion) => {
    if (!page) return;
    setCellIdx(null);
    replacePage(pageIdx, { ...clone(page), cells: clone(sug.cells) });
    notify(`Layout: ${sug.label}`);
  };
  const info: InfoOptions = project.info ?? DEFAULT_INFO;
  const setInfo = (i: InfoOptions) => setProject((p) => ({ ...p, info: i }));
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
  const savedJson = useRef('');
  const flushSave = useCallback(async () => {
    const cur = projRef.current;
    if (!cur.path) return;
    const json = JSON.stringify(cur);
    if (json === savedJson.current) return;
    setSaveState('saving');
    try { await api.saveProject(cur.path, cur); savedJson.current = json; setSaveState('saved'); }
    catch (e: any) { setSaveState('error'); notify(`Could not save: ${e.message ?? e}`, 'error'); }
  }, [notify]);
  useEffect(() => {          // autosave 1.2 s after the last change
    if (screen !== 'editor' || !project.path) return;
    const t = setTimeout(flushSave, 1200);
    return () => clearTimeout(t);
  }, [project, screen, flushSave]);

  const enterEditor = (p: Project, path: string) => {
    analysisKey.current = {}; setAnalyses({});
    setPast([]); setFuture([]); setPageIdx(0); setCellIdx(null); setSel(new Set()); setLastExport(null);
    const proj = { ...p, path };
    savedJson.current = JSON.stringify(proj);
    setSaveState('saved'); setProject(proj); setScreen('editor');
  };
  const openProject = (path: string) => guard('Opening…', async () => {
    const r = await api.loadProject(path);
    enterEditor(r.project, path);
    if (r.missing.length) notify(`${r.missing.length} photo file(s) are missing from disk`, 'error');
  });
  const createProject = (name: string) => guard('Creating…', async () => { const r = await api.newProject(name); enterEditor(r.project, r.path); });
  const openFile = async () => {
    const path = window.albphoto ? await window.albphoto.openProjectPath() : window.prompt('Project file path:');
    if (path) openProject(path);
  };
  const goHome = async () => { await flushSave(); setScreen('home'); setHomeKey((k) => k + 1); };

  const pickOutDir = async () => { const d = await window.albphoto?.pickFolder('Export folder'); if (d) setExportOpts((o) => ({ ...o, out_dir: d })); };
  const pickIcc = async () => {
    const f = window.albphoto ? await window.albphoto.pickIcc() : window.prompt('ICC profile path');
    if (f) setExportOpts((o) => ({ ...o, icc_path: f }));
  };
  const doExport = () => guard('Exporting…', async () => {
    const idxs = exportOpts.scope === 'all' ? project.pages.map((_, i) => i) : exportOpts.scope === 'current' ? [pageIdx] : parseRange(exportOpts.range, project.pages.length);
    if (!idxs.length) { notify('No pages selected', 'error'); return; }
    const pgs = idxs.map((i) => project.pages[i]);
    const ids = new Set(pgs.flatMap((p) => p.cells.map((c) => c.photo_id)));
    const opts = { ...exportOpts, base_name: exportOpts.base_name.trim() || project.name };
    const infoReq = info.enabled ? { enabled: true, album: opts.base_name, customer: project.customer ?? '', notes: project.notes ?? '', created: project.created, include: info.include } : undefined;
    const r = await api.exportPages(pgs, project.photos.filter((p) => ids.has(p.id)), exportOpts.out_dir, opts, idxs.map((i) => i + 1), project.pages.length, infoReq);
    const j = await pollJob<{ files: { file: string; w_px: number; h_px: number; overwritten: boolean; color_mode: string; profile: string | null; basic_cmyk: boolean }[]; info_pdf?: string }>(r.job, 'Exporting…', 'prints');
    if (j.status === 'cancelled') { notify(`Export cancelled – prints already written stay in ${exportOpts.out_dir}`, 'error'); return; }
    if (j.status === 'error') throw new Error(j.errors[0]?.error ?? 'export failed');
    setLastExport(exportOpts.out_dir);
    const files = j.result.files, f = files[0];
    const over = files.filter((x) => x.overwritten).length;
    const names = files.length > 1 ? `${f.file.split(/[\\/]/).pop()} … ${files[files.length - 1].file.split(/[\\/]/).pop()}` : f.file.split(/[\\/]/).pop();
    notify(`Exported ${files.length} print(s): ${names} · ${f.w_px}×${f.h_px}px ${f.color_mode === 'cmyk' ? `CMYK (${f.basic_cmyk ? 'basic, no ICC profile' : f.profile})` : 'sRGB'}${over ? ` · replaced ${over} existing file(s)` : ''}${j.result.info_pdf ? ` · info sheet: ${j.result.info_pdf.split(/[\\/]/).pop()}` : ''}`, f.basic_cmyk ? 'error' : 'info');
    announce('Albphoto: export finished', `${files.length} print${files.length === 1 ? '' : 's'}${j.result.info_pdf ? ' + info sheet' : ''} saved to ${exportOpts.out_dir}`, j.took);
  });
  const showPreview = () => page && guard('Rendering preview…', async () => {
    const cmyk = exportOpts.color_mode === 'cmyk';
    setPreviewUrl(await api.preview(clone(page), photos, 1800, exportOpts, cmyk));
    if (cmyk) notify('Preview is soft-proofed for CMYK (colours as the print will roughly look)');
  });

  /* --------------------------------------------------------------- shortcuts */
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (selectorFolder) return;                         // the Selector owns the arrow keys while it is open
      const tag = (e.target as HTMLElement).tagName;
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); }
      else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); flushSave(); }
      else if (e.key === 'ArrowRight') setPageIdx((i) => Math.min(project.pages.length - 1, i + 1));
      else if (e.key === 'ArrowLeft') setPageIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h);
  });

  /* -------------------------------------------------------------------- render */
  const totals = useMemo(() => Object.values(analyses).reduce((a, x) => ({ c: a.c + (x?.summary.critical ?? 0), w: a.w + (x?.summary.warning ?? 0) }), { c: 0, w: 0 }), [analyses]);
  const selPhoto = page && cellIdx != null ? photos.get(page.cells[cellIdx]?.photo_id) : undefined;
  useEffect(() => { if (selPhoto) setTab((t) => (t === 'export' || t === 'layouts' ? t : 'photo')); }, [cellIdx]);
  useEffect(() => { if (!selPhoto && tab === 'photo') setTab('page'); }, [selPhoto, tab]);

  if (screen === 'home') {
    return (
      <>
        <Home profile={profile} onEditProfile={() => setProfileOpen(true)} engineStatus={engine} onOpen={openProject} onCreate={createProject} onOpenFile={openFile} notify={notify} refreshKey={homeKey} ready={ready} />
        {busy && <BusyOverlay busy={busy} onCancel={cancelJob} style={{ bottom: 40 }} />}
        {toast && <div className={`toast ${toast.kind}`} style={{ bottom: 30 }} onClick={() => setToast(null)}>{toast.msg}</div>}
        {profileOpen && profile && <ProfileDialog initial={profile} first={!profile.onboarded} onDone={(p) => { setProfile(p); setProfileOpen(false); }} onClose={() => setProfileOpen(false)} />}
      </>
    );
  }

  return (
    <div className="app">
      <header className="toolbar">
        <button className="back" onClick={goHome} title="Back to your projects">← Projects</button>
        <div className="brand">◧ Albphoto</div>
        <button onClick={importPhotosBtn}>Import photos</button>
        <button onClick={importFolder}>Import folder</button>
        <button className="primary" onClick={() => setArrangeOpen(true)} disabled={!project.photos.length}>✦ Auto-arrange</button>
        <span className="sep" />
        <button onClick={undo} disabled={!past.length} title="Undo (Ctrl/Cmd+Z)">↶</button>
        <button onClick={redo} disabled={!future.length} title="Redo">↷</button>
        <button onClick={newPageFromSelection} disabled={!sel.size} title="Put the selected library photos on a new page">+ New page</button>
        <button onClick={addSelectionToPage} disabled={!sel.size || !page} title="Add the selected library photos to this page">Add to page</button>
        <span className="sep" />
        <button onClick={showPreview} disabled={!page}>Preview</button>
        <span className="grow" />
        <ProfileChip profile={profile} onClick={() => setProfileOpen(true)} />
        <input className="projname" value={project.name} title="Project name – also the default name of exported files" onChange={(e) => setProject({ ...project, name: e.target.value })} />
        <span className="saved">{saveState === 'saving' ? 'Saving…' : saveState === 'error' ? 'Not saved!' : 'Saved ✓'}</span>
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
          {(['page', 'layouts', 'photo', 'export'] as const).map((t) => <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)} disabled={(t === 'photo' && !selPhoto) || (t === 'layouts' && !page)}>{t}</button>)}
        </div>
        <div className="rscroll">
          {page && tab === 'page' && <PageTab page={page} sizes={sizes} onStyle={editStyle} onGeometry={editGeometry} onResize={resizePage} onApplyAll={applyAll} onRelayout={relayoutPage} onDelete={() => deletePage()} />}
          {page && tab === 'layouts' && <LayoutsTab page={page} photos={photos} onApply={applyLayout} />}
          {page && tab === 'photo' && selPhoto && cellIdx != null && (
            <PhotoTab page={page} cellIdx={cellIdx} photo={selPhoto} onCell={patchCell} onZoom={onZoom} onRecrop={() => recropCells([cellIdx])} onRemove={removeCell}
              singlePrint={page.cells.length === 1} onSetSize={(id) => resizePage(id)} />
          )}
          {tab === 'export' && <ExportTab opts={exportOpts} setOpts={setExportOpts} pages={project.pages} pageIdx={pageIdx} analyses={analyses} busy={busy ? busy.label : null}
            projectName={project.name} profiles={profiles} onExport={doExport} onPickDir={pickOutDir} onPickIcc={pickIcc} isElectron={!!window.albphoto} lastFiles={lastExport} onReveal={() => lastExport && window.albphoto?.openPath(lastExport)} onGoto={(i) => { setPageIdx(i); setCellIdx(null); setTab('page'); }}
            profile={profile} info={info} setInfo={setInfo} customer={project.customer ?? ''} setCustomer={(v) => setProject((p) => ({ ...p, customer: v }))}
            notes={project.notes ?? ''} setNotes={(v) => setProject((p) => ({ ...p, notes: v }))} onEditProfile={() => setProfileOpen(true)} />}
          {!page && tab !== 'export' && <div className="empty">Nothing to edit yet.</div>}
        </div>
        {page && tab !== 'export' && tab !== 'layouts' && (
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

      {profileOpen && profile && <ProfileDialog initial={profile} first={!profile.onboarded} onDone={(p) => { setProfile(p); setProfileOpen(false); }} onClose={() => setProfileOpen(false)} />}
      {arrangeOpen && <ArrangeDialog initial={project.settings} sizes={sizes} photos={project.photos} onRun={runArrange} onClose={() => setArrangeOpen(false)} />}
      {previewUrl && <div className="modal" onMouseDown={() => { URL.revokeObjectURL(previewUrl); setPreviewUrl(null); }}><img className="previewimg" src={previewUrl} alt="Rendered preview" /></div>}
      {selectorFolder && <Selector folder={selectorFolder} poll={async (id, label, unit) => { try { return await pollJob(id, label, unit); } finally { setBusy(null); } }} onCancelJob={cancelJob} announce={announce} notify={notify}
        onClose={() => setSelectorFolder(null)} onImport={(paths) => { setSelectorFolder(null); importPaths(paths); }} />}
      {busy && <BusyOverlay busy={busy} onCancel={cancelJob} />}
      {toast && <div className={`toast ${toast.kind}`} onClick={() => setToast(null)}>{toast.msg}</div>}
    </div>
  );
}
