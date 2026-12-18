import type { Cell, Crop, InfoField, InfoOptions, Page, Photo, Settings } from './types';

export const IN = 25.4;
export const cropSize = (ap: number, ac: number) => (ac < ap ? { w: ac / ap, h: 1 } : { w: 1, h: ap / ac });
export const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function zoomOf(cell: Cell, photo: Photo): number {
  const base = cropSize(photo.w / photo.h, cell.w / cell.h);
  return base.w / cell.crop.w;
}
export function withZoom(cell: Cell, photo: Photo, z: number): Crop {
  const base = cropSize(photo.w / photo.h, cell.w / cell.h);
  const w = base.w / z, h = base.h / z;
  const cx = cell.crop.x + cell.crop.w / 2, cy = cell.crop.y + cell.crop.h / 2;
  return { x: clamp(cx - w / 2, 0, 1 - w), y: clamp(cy - h / 2, 0, 1 - h), w, h };
}
export function effectiveDpi(cell: Cell, photo: Photo): number {
  if (cell.fit === 'contain') return IN / Math.min(cell.w / photo.w, cell.h / photo.h);
  return (cell.crop.w * photo.w) / (cell.w / IN);
}
/** where the face (normalised) lands on the page, in mm; null if outside the visible crop */
export function faceBox(cell: Cell, photo: Photo, f: { x: number; y: number; w: number; h: number }) {
  let ox: number, oy: number, sx: number, sy: number;
  if (cell.fit === 'contain') {
    const s = Math.min(cell.w / photo.w, cell.h / photo.h);
    sx = photo.w * s; sy = photo.h * s; ox = cell.x + (cell.w - sx) / 2; oy = cell.y + (cell.h - sy) / 2;
  } else {
    sx = cell.w / cell.crop.w; sy = cell.h / cell.crop.h; ox = cell.x - cell.crop.x * sx; oy = cell.y - cell.crop.y * sy;
  }
  return { x: ox + f.x * sx, y: oy + f.y * sy, w: f.w * sx, h: f.h * sy };
}
export const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
};
export const fmtMm = (mm: number) => `${Math.round(mm * 10) / 10}`;
export const sizeLabel = (p: Page) => `${fmtMm(p.width_mm)} × ${fmtMm(p.height_mm)} mm  (${fmtMm(p.width_mm / IN)} × ${fmtMm(p.height_mm / IN)} in)`;

export const DEFAULT_SETTINGS: Settings = {
  mode: 'collage', size_id: 'A4', orientation: 'auto', margin_mm: 10, gutter_mm: 4, bleed_mm: 3, full_bleed: false, bg: '#ffffff',
  border_mm: 0, border_color: '#ffffff', radius_mm: 0, min_per_page: 3, max_per_page: 6, new_page_per_event: true, merge_small_events: true,
  min_event_gap_minutes: 150, skip_duplicates: true, skip_blurry: true, skip_eyes_closed: false, allow_cross_fold: false,
  fold_safety_mm: 8, trim_safety_mm: 3, inner_margin_mm: 0, min_dpi: 150,
  print_sizes: ['in-4x6', 'in-5x7', 'in-8x10', 'in-8x12', 'cm-10x15', 'cm-15x21', 'cm-20x30'], prints_fit: 'cover', camera_offsets_hours: {},
};

export const INFO_FIELDS: { key: InfoField; label: string; profile?: 'name' | 'phone' | 'email' | 'website' | 'facebook' | 'instagram' | 'logo' }[] = [
  { key: 'album', label: 'Album name' }, { key: 'customer', label: "Customer's name" }, { key: 'created', label: 'Creation date' },
  { key: 'sizes', label: 'Print sizes' }, { key: 'count', label: 'Number of prints' }, { key: 'files', label: 'List of files' },
  { key: 'specs', label: 'Resolution, colour & file format' }, { key: 'notes', label: 'Additional notes' },
  { key: 'photographer', label: 'Photographer name', profile: 'name' }, { key: 'logo', label: 'Logo', profile: 'logo' },
  { key: 'phone', label: 'Telephone', profile: 'phone' }, { key: 'email', label: 'Email', profile: 'email' }, { key: 'website', label: 'Website', profile: 'website' },
  { key: 'facebook', label: 'Facebook', profile: 'facebook' }, { key: 'instagram', label: 'Instagram', profile: 'instagram' },
];
export const DEFAULT_INFO: InfoOptions = {
  enabled: false,
  include: Object.fromEntries(INFO_FIELDS.map((f) => [f.key, true])) as Record<InfoField, boolean>,
};
