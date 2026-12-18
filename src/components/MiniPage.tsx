import { thumbUrl } from '../api';
import type { Page, Photo } from '../types';

/** Small to-scale picture of a page (used in the page strip and the layout gallery). */
export default function MiniPage({ page, photos, maxW = 92, maxH = 84, issues }: { page: Page; photos: Map<string, Photo>; maxW?: number; maxH?: number; issues?: 'critical' | 'warning' | null }) {
  const s = Math.min(maxW / page.width_mm, maxH / page.height_mm), W = page.width_mm * s, H = page.height_mm * s;
  return (
    <div className={`mini ${issues ?? ''}`} style={{ width: W, height: H, background: page.bg }}>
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
