export interface Face { x: number; y: number; w: number; h: number; score: number; blink?: number | null; smile?: number | null }
export interface Photo {
  id: string; path: string; name: string; w: number; h: number; megapixels: number;
  taken_at: string; time_source: 'exif' | 'filename' | 'file'; gps: { lat: number; lon: number } | null; camera: string | null;
  faces: Face[]; sharpness: number; blurry: boolean; exposure: 'ok' | 'dark' | 'bright'; eyes_closed: number; smile: number | null;
  quality: number; detector?: string | null;
  dup_group?: number | null; dup_best?: boolean; dup_of?: string | null;
  excluded?: boolean | null; auto_excluded?: string | null;
}
export interface Crop { x: number; y: number; w: number; h: number }
export interface Cell {
  photo_id: string; x: number; y: number; w: number; h: number; crop: Crop; fit: 'cover' | 'contain';
  border_mm?: number; border_color?: string; radius_mm?: number; locked_crop?: boolean;
}
export interface Fold { orient: 'v' | 'h'; pos_mm: number; safety_mm: number; kind: string; label?: string }
export interface Page {
  id: string; kind: 'page' | 'spread'; size_id: string; title: string; event_id: string | null; print_label?: string;
  width_mm: number; height_mm: number; bleed_mm: number; full_bleed: boolean;
  margin: { t: number; r: number; b: number; l: number }; gutter_mm: number; bg: string;
  border_mm: number; border_color: string; radius_mm: number; trim_safety_mm: number; min_dpi: number;
  allow_cross_fold: boolean; inner_margin_mm: number; folds: Fold[]; cells: Cell[]; caption: string;
  overrides: { dpi?: number; icc?: string };
}
export interface Issue {
  severity: 'critical' | 'warning' | 'info'; code: string; cell: number | null; photo_id: string; message: string;
  box_mm: number[] | null; fix: string | null; distance_mm: number | null;
}
export interface PageOutput { dpi: number; w_px: number; h_px: number; w_mm: number; h_mm: number; pad_mm: number; bleed_mm: number }
export interface PageAnalysis { issues: Issue[]; summary: { critical: number; warning: number; info: number }; output: PageOutput }
export interface EventT { id: string; title: string; start: string; end: string; photo_ids: string[]; centroid: { lat: number; lon: number } | null; unreliable_time: boolean }
export interface SizeDef { id: string; label: string; group: string; w_mm: number; h_mm: number }
export interface Settings {
  mode: 'collage' | 'spread' | 'prints'; size_id: string; orientation: 'auto' | 'portrait' | 'landscape';
  margin_mm: number; gutter_mm: number; bleed_mm: number; full_bleed: boolean; bg: string; border_mm: number; border_color: string; radius_mm: number;
  min_per_page: number; max_per_page: number; new_page_per_event: boolean; merge_small_events: boolean; min_event_gap_minutes: number;
  skip_duplicates: boolean; skip_blurry: boolean; skip_eyes_closed: boolean; allow_cross_fold: boolean;
  fold_safety_mm: number; trim_safety_mm: number; inner_margin_mm: number; min_dpi: number; print_sizes: string[];
  prints_fit: 'cover' | 'contain'; camera_offsets_hours: Record<string, number>;
}
export interface InfoOptions { enabled: boolean; include: Record<InfoField, boolean> }
export type InfoField = 'created' | 'album' | 'customer' | 'sizes' | 'count' | 'files' | 'specs' | 'photographer' | 'logo' | 'phone' | 'email' | 'website' | 'facebook' | 'instagram' | 'notes';
export interface Project {
  name: string; path?: string; photos: Photo[]; events: EventT[]; pages: Page[]; settings: Settings;
  created?: string; customer?: string; notes?: string; info?: InfoOptions;      // customer / notes / info are used by the album info sheet
}
export interface Profile {
  name: string; website: string; email: string; facebook: string; instagram: string; phone: string; language: string; onboarded: boolean;
  logo: string | null; languages: Record<string, string>; config_dir: string;
}
export interface LayoutSuggestion { id: string; label: string; family: string; cost: number; cells: Cell[]; summary: { critical: number; warning: number; info: number } }
export interface ExportOptions {
  mode: 'dpi' | 'pixels'; dpi: number; long_edge_px: number; format: 'jpeg' | 'png' | 'tiff' | 'pdf'; quality: number;
  include_bleed: boolean; crop_marks: boolean; scope: 'current' | 'all' | 'range'; range: string; out_dir: string;
  color_mode: 'srgb' | 'cmyk'; icc_path: string;      // '' = automatic (sRGB / system CMYK profile), 'basic' = uncalibrated CMYK, 'none' = no profile (sRGB)
  base_name: string; include_size: boolean;           // file names: <base_name>_01, _02 …
}
export interface ProjectSummary { path: string; name: string; photos: number; pages: number; mode: string | null; modified: string; cover: string | null; in_library: boolean }
export interface ColorProfile { path: string; name: string; space: 'CMYK' | 'RGB' }
declare global {
  interface Window {
    albphoto?: {
      isElectron: boolean; platform: string; engineInfo(): Promise<{ url: string; token: string }>;
      pickPhotos(): Promise<string[]>; pickFolder(title?: string): Promise<string | null>; pickIcc(): Promise<string | null>;
      saveProjectPath(def?: string): Promise<string | null>; openProjectPath(): Promise<string | null>;
      reveal(p: string): Promise<void>; openPath(p: string): Promise<void>;
      jobProgress(frac: number): Promise<void>; jobNotify(title: string, body: string): Promise<{ shown: boolean; away: boolean }>;
    };
  }
}

export interface ScanItem { id: string; path: string; name: string; rel: string; taken_at: string; time_source: string; w: number; h: number; bytes: number }
export interface ScanDay { day: string; start: number; count: number }
export interface ScanResult { scan_id: string; folder: string; items: ScanItem[]; days: ScanDay[] }
export interface SelStyle { id: string; label: string; icon: string; blurb: string; people: string; needs_people: boolean; options: { key: string; label: string; default: boolean }[] }
export interface AutoPick { id: string; tags: string[]; score: number; row?: string }
export interface AutoResult { rows?: RowResult[]; selected: AutoPick[]; notes: string[]; pool: number; analysed: number; featured: string[]; people: { id: string; photos: number; role?: 'bride' | 'groom' | null }[] }
export interface ShotRow { id: string; text: string; preset: string | null; who: string | null; weight: number }
export interface RowResult { id: string; text: string; wanted: number; got: number; note: string }
export interface SmartStatus { installed: boolean; text_installed: boolean; text_mb: number; id: string; mb: number; license: string; path: string }

export interface AppSettings {
  projects_dir: string; default_dir: string; source: string; synced: string | null; count: number; cache_dir: string;
}
