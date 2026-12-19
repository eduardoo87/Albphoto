import type { ShotRow, AppSettings, AutoResult, SmartStatus, ScanResult, SelStyle, ColorProfile, ExportOptions, Issue, LayoutSuggestion, Page, PageOutput, Photo, Profile, Project, ProjectSummary, Settings, SizeDef, EventT } from './types';

let base = 'http://127.0.0.1:8765';
let token = '';

export async function initApi() {
  if (window.albphoto) {
    const i = await window.albphoto.engineInfo();
    base = i.url; token = i.token;
  } else {
    const q = new URLSearchParams(location.search);
    base = q.get('engine') || base; token = q.get('token') || '';
  }
}
export const thumbUrl = (id: string) => `${base}/thumb/${id}.jpg?t=${token}`;
export const selImg = (scan: string, id: string, kind: 't' | 'p') => `${base}/api/selector/${scan}/img/${id}/${kind}.jpg?t=${token}`;
export const selFace = (scan: string, cid: string) => `${base}/api/selector/${scan}/face/${cid}.jpg?t=${token}`;

async function req<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(base + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'content-type': 'application/json', 'x-alb-token': token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export interface Job<R = any> { id: string; status: 'running' | 'cancelling' | 'cancelled' | 'done' | 'error'; done: number; total: number; errors: { file?: string; error: string }[]; result: R; current?: string[]; cached?: number }
export type PageResult = { page: Page; issues: Issue[]; summary: { critical: number; warning: number; info: number } };

const subset = (page: Page, photos: Map<string, Photo>) => page.cells.map((c) => photos.get(c.photo_id)).filter(Boolean) as Photo[];

export const api = {
  health: () => req<{ ok: boolean; version: string; face_backend: string }>('/api/health'),
  sizes: () => req<SizeDef[]>('/api/sizes'),
  importPhotos: (paths: string[], skip_ids: string[]) => req<{ job: string; total: number; skipped: number }>('/api/import', { paths, skip_ids, recursive: true }),
  job: <R,>(id: string) => req<Job<R>>(`/api/jobs/${id}`),
  cancelJob: (id: string) => req<{ id: string; status: string }>(`/api/jobs/${id}/cancel`, {}),
  arrange: (photos: Photo[], settings: Partial<Settings>) => req<{ settings: Settings; photos: Photo[]; events: EventT[]; pages: Page[]; excluded: { id: string; reason: string }[] }>('/api/arrange', { photos, settings }),
  analyze: (page: Page, photos: Map<string, Photo>, exportOpts?: unknown) => req<{ issues: Issue[]; summary: any; output: PageOutput; lines: any[] }>('/api/page/analyze', { page, photos: subset(page, photos), export: exportOpts }),
  autofix: (page: Page, photos: Map<string, Photo>) => req<PageResult & { fix: { before: number; after: number; actions: string[] } }>('/api/page/autofix', { page, photos: subset(page, photos) }),
  relayout: (page: Page, photos: Map<string, Photo>, photo_ids?: string[]) => req<PageResult>('/api/page/relayout', { page, photos: photo_ids ? (photo_ids.map((i) => photos.get(i)).filter(Boolean) as Photo[]) : subset(page, photos), photo_ids }),
  resize: (page: Page, photos: Map<string, Photo>, size_id: string, orientation?: string) => req<PageResult>('/api/page/resize', { page, photos: subset(page, photos), size_id, orientation }),
  recrop: (page: Page, photos: Map<string, Photo>, cells?: number[]) => req<PageResult>('/api/page/recrop', { page, photos: subset(page, photos), cells }),
  newPage: (photo_ids: string[], photos: Map<string, Photo>, settings: Partial<Settings>, size_id?: string) =>
    req<PageResult>('/api/page/new', { photo_ids, photos: photo_ids.map((i) => photos.get(i)).filter(Boolean), settings, size_id }),
  suggest: (photo: Photo) => req<{ size_id: string; label: string; crop_loss: number; effective_dpi: number; dpi_ok: boolean; orientation: string }[]>('/api/photo/suggest-sizes', { photo }),
  exportPlan: (pages: Page[], options: Partial<ExportOptions>) => req<(PageOutput & { page_id: string })[]>('/api/export/plan', { pages, options }),
  exportPages: (pages: Page[], photos: Photo[], out_dir: string, options: Partial<ExportOptions>, numbers: number[], total: number, info?: unknown) =>
    req<{ job: string; total: number }>('/api/export', { pages, photos, out_dir, options, numbers, total, info }),
  suggestLayouts: (page: Page, photos: Map<string, Photo>, limit = 12, offset = 0) =>
    req<{ suggestions: LayoutSuggestion[]; total: number }>('/api/page/suggest', { page, photos: subset(page, photos), limit, offset }),
  profile: () => req<Profile>('/api/profile'),
  saveProfile: (patch: Partial<Omit<Profile, 'logo'>> & { logo?: string; remove_logo?: boolean }) => req<Profile>('/api/profile', patch),
  selectorStyles: () => req<{ styles: SelStyle[]; counts: number[]; people_ready: boolean; smart: SmartStatus }>('/api/selector/styles'),
  selectorScan: (folder: string) => req<{ job: string; total: number }>('/api/selector/scan', { folder, recursive: true }),
  selectorAnalyze: (scan: string, smart: boolean) => req<{ job: string; total: number }>(`/api/selector/${scan}/analyze`, { smart }),
  smartStatus: () => req<SmartStatus>('/api/smart/status'),
  smartDownload: (text = true) => req<{ job: string; total: number }>('/api/smart/download', { text }),
  parseShotlist: (text: string) => req<{ rows: ShotRow[]; presets: { preset: string; text: string }[]; smart: boolean; text_ready: boolean }>('/api/selector/shotlist/parse', { text }),
  smartRemove: () => req<SmartStatus>('/api/smart/remove', {}),
  selectorSelect: (scan: string, body: { style: string; options: Record<string, boolean>; count: number; featured: string[] | null; shotlist?: ShotRow[] }) => req<AutoResult>(`/api/selector/${scan}/select`, body),
  colorProfiles: () => req<{ profiles: ColorProfile[]; default_cmyk: string | null }>('/api/color/profiles'),
  settings: () => req<AppSettings>('/api/settings'),
  setProjectsDir: (path: string | null, move: boolean) => req<AppSettings & { moved: number; skipped: number }>('/api/settings/projects-dir', { path, move }),
  projects: () => req<{ dir: string; projects: ProjectSummary[] }>('/api/projects'),
  newProject: (name: string) => req<{ path: string; project: Project }>('/api/projects/new', { name }),
  renameProject: (path: string, name: string) => req<ProjectSummary>('/api/projects/rename', { path, name }),
  duplicateProject: (path: string) => req<ProjectSummary>('/api/projects/duplicate', { path }),
  deleteProject: (path: string) => req<{ ok: boolean }>('/api/projects/delete', { path }),
  saveProject: (path: string, project: Project) => req<{ ok: boolean }>('/api/project/save', { path, project }),
  loadProject: (path: string) => req<{ project: Project; missing: string[] }>('/api/project/load', { path }),
  async preview(page: Page, photos: Map<string, Photo>, long_px = 1600, exportOpts?: Partial<ExportOptions>, soft_proof = false): Promise<string> {
    const r = await fetch(base + '/api/preview', { method: 'POST', headers: { 'content-type': 'application/json', 'x-alb-token': token }, body: JSON.stringify({ page, photos: subset(page, photos), long_px, export: exportOpts ? { ...exportOpts, include_bleed: false, crop_marks: false } : undefined, soft_proof }) });
    if (!r.ok) throw new Error(await r.text());
    return URL.createObjectURL(await r.blob());
  },
};
