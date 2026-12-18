import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { thumbUrl } from '../api';
import type { Cell, Crop, Issue, Page, Photo } from '../types';
import { clamp, faceBox } from '../util';

export interface ViewFlags { faces: boolean; safe: boolean; folds: boolean; bleed: boolean }

interface Props {
  page: Page;
  photos: Map<string, Photo>;
  issues: Issue[];
  selected: number | null;
  view: ViewFlags;
  onSelect: (i: number | null) => void;
  onCrop: (i: number, crop: Crop, final: boolean) => void;
  onSwap: (a: number, b: number) => void;
  onDropPhoto: (cell: number, photoId: string) => void;
}

const PAD = 28; // px around the sheet

export default function PageView({ page, photos, issues, selected, view, onSelect, onCrop, onSwap, onDropPhoto }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 800, h: 600 });
  const drag = useRef<{ i: number; sx: number; sy: number; crop: Crop; scale: number } | null>(null);
  const [dropTarget, setDropTarget] = useState<number | null>(null);

  useLayoutEffect(() => {
    const el = box.current!;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  const b = view.bleed ? page.bleed_mm : 0;
  const totalW = page.width_mm + 2 * b, totalH = page.height_mm + 2 * b;
  const s = Math.max(0.1, Math.min((size.w - 2 * PAD) / totalW, (size.h - 2 * PAD) / totalH));
  const ox = (size.w - totalW * s) / 2 + b * s, oy = (size.h - totalH * s) / 2 + b * s; // trim-box origin in px
  const X = (mm: number) => ox + mm * s, Y = (mm: number) => oy + mm * s;

  useEffect(() => {
    const move = (e: MouseEvent) => {
      const d = drag.current; if (!d) return;
      const cell = page.cells[d.i]; const photo = photos.get(cell.photo_id); if (!photo) return;
      const dx = (e.clientX - d.sx) / (cell.w * d.scale), dy = (e.clientY - d.sy) / (cell.h * d.scale);
      const c = d.crop;
      onCrop(d.i, { ...c, x: clamp(c.x - dx * c.w, 0, 1 - c.w), y: clamp(c.y - dy * c.h, 0, 1 - c.h) }, false);
    };
    const up = (e: MouseEvent) => {
      const d = drag.current; if (!d) return; drag.current = null;
      const cell = page.cells[d.i];
      onCrop(d.i, cell.crop, true);
    };
    window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
    return () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
  }, [page, photos, onCrop]);

  const renderCell = (cell: Cell, i: number) => {
    const photo = photos.get(cell.photo_id);
    const cw = cell.w * s, ch = cell.h * s;
    let imgStyle: React.CSSProperties = {};
    if (photo) {
      if (cell.fit === 'contain') {
        const k = Math.min(cw / photo.w, ch / photo.h);
        const iw = photo.w * k, ih = photo.h * k;
        imgStyle = { width: iw, height: ih, left: (cw - iw) / 2, top: (ch - ih) / 2 };
      } else {
        const iw = cw / cell.crop.w, ih = ch / cell.crop.h;
        imgStyle = { width: iw, height: ih, left: -cell.crop.x * iw, top: -cell.crop.y * ih };
      }
    }
    const worst = issues.filter((x) => x.cell === i).reduce<string | null>((acc, x) => (x.severity === 'critical' ? 'critical' : acc === 'critical' ? acc : x.severity === 'warning' ? 'warning' : acc), null);
    const border = (cell.border_mm ?? page.border_mm) || 0;
    const radius = (cell.radius_mm ?? page.radius_mm) || 0;
    return (
      <div key={i}
        className={`cell ${selected === i ? 'sel' : ''} ${dropTarget === i ? 'drop' : ''} ${worst ?? ''}`}
        style={{ left: X(cell.x), top: Y(cell.y), width: cw, height: ch, background: border ? (cell.border_color ?? page.border_color) : undefined, borderRadius: radius * s, padding: border * s }}
        onMouseDown={(e) => {
          if ((e.target as HTMLElement).classList.contains('handle')) return;
          e.preventDefault(); onSelect(i);
          if (cell.fit === 'cover') drag.current = { i, sx: e.clientX, sy: e.clientY, crop: { ...cell.crop }, scale: s };
        }}
        onDragOver={(e) => { e.preventDefault(); setDropTarget(i); }}
        onDragLeave={() => setDropTarget((t) => (t === i ? null : t))}
        onDrop={(e) => {
          e.preventDefault(); setDropTarget(null);
          const cellSrc = e.dataTransfer.getData('application/x-alb-cell');
          const photoSrc = e.dataTransfer.getData('application/x-alb-photo');
          if (cellSrc !== '' && Number(cellSrc) !== i) onSwap(Number(cellSrc), i);
          else if (photoSrc) onDropPhoto(i, photoSrc);
        }}
      >
        <div className="cellInner" style={{ borderRadius: Math.max(0, radius - border) * s }}>
          {photo && <img src={thumbUrl(photo.id)} style={imgStyle} draggable={false} alt={photo.name} />}
          {view.faces && photo?.faces.map((f, fi) => {
            const fb = faceBox(cell, photo, f);
            return <div key={fi} className="face" style={{ left: X(fb.x) - X(cell.x) - border * s, top: Y(fb.y) - Y(cell.y) - border * s, width: fb.w * s, height: fb.h * s }} />;
          })}
        </div>
        <div className="handle" draggable title="Drag onto another photo to swap"
          onDragStart={(e) => { e.dataTransfer.setData('application/x-alb-cell', String(i)); e.dataTransfer.effectAllowed = 'move'; }}>⠿</div>
        {worst && <div className={`dot ${worst}`} />}
      </div>
    );
  };

  const issueBoxes = issues.filter((i) => i.box_mm && i.severity !== 'info');

  return (
    <div className="pageview" ref={box} onMouseDown={(e) => { if (e.target === e.currentTarget) onSelect(null); }}>
      {view.bleed && page.bleed_mm > 0 && (
        <div className="bleed" style={{ left: X(-page.bleed_mm), top: Y(-page.bleed_mm), width: (page.width_mm + 2 * page.bleed_mm) * s, height: (page.height_mm + 2 * page.bleed_mm) * s, background: page.bg }} />
      )}
      <div className="trim" style={{ left: X(0), top: Y(0), width: page.width_mm * s, height: page.height_mm * s, background: page.bg }} />
      {page.cells.map(renderCell)}
      {view.safe && !page.full_bleed && (
        <div className="safe" style={{ left: X(page.margin.l), top: Y(page.margin.t), width: (page.width_mm - page.margin.l - page.margin.r) * s, height: (page.height_mm - page.margin.t - page.margin.b) * s }} />
      )}
      {view.safe && (
        <div className="trimsafe" style={{ left: X(page.trim_safety_mm), top: Y(page.trim_safety_mm), width: (page.width_mm - 2 * page.trim_safety_mm) * s, height: (page.height_mm - 2 * page.trim_safety_mm) * s }} />
      )}
      {view.folds && page.folds.map((f, i) => f.orient === 'v' ? (
        <div key={i}>
          <div className="foldband" style={{ left: X(f.pos_mm - f.safety_mm), top: Y(0) - 10, width: 2 * f.safety_mm * s, height: page.height_mm * s + 20 }} />
          <div className="foldline" style={{ left: X(f.pos_mm), top: Y(0) - 10, height: page.height_mm * s + 20 }} />
          <div className="foldlabel" style={{ left: X(f.pos_mm), top: Y(0) - 26 }}>{f.label ?? 'fold'}</div>
        </div>
      ) : (
        <div key={i}>
          <div className="foldband h" style={{ top: Y(f.pos_mm - f.safety_mm), left: X(0) - 10, height: 2 * f.safety_mm * s, width: page.width_mm * s + 20 }} />
          <div className="foldline h" style={{ top: Y(f.pos_mm), left: X(0) - 10, width: page.width_mm * s + 20 }} />
        </div>
      ))}
      {view.faces && issueBoxes.map((it, k) => it.box_mm && (
        <div key={k} className={`issuebox ${it.severity}`} title={it.message}
          style={{ left: X(it.box_mm[0]), top: Y(it.box_mm[1]), width: (it.box_mm[2] - it.box_mm[0]) * s, height: (it.box_mm[3] - it.box_mm[1]) * s }} />
      ))}
    </div>
  );
}
