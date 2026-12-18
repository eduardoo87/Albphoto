import { useMemo, useState } from 'react';
import { thumbUrl } from '../api';
import type { EventT, Photo } from '../types';

interface Props {
  photos: Photo[];
  events: EventT[];
  used: Map<string, number>;       // photo id -> page index
  selected: Set<string>;
  onSelect: (id: string, additive: boolean) => void;
  onOpenPage: (pageIdx: number) => void;
  onToggleExclude: (id: string) => void;
}
type Filter = 'all' | 'unused' | 'excluded' | 'issues';

export default function Library({ photos, events, used, selected, onSelect, onOpenPage, onToggleExclude }: Props) {
  const [filter, setFilter] = useState<Filter>('all');
  const byId = useMemo(() => new Map(photos.map((p) => [p.id, p])), [photos]);
  const isExcluded = (p: Photo) => p.excluded === true || (p.excluded == null && !!p.auto_excluded);
  const hasIssue = (p: Photo) => p.blurry || p.eyes_closed > 0 || p.exposure !== 'ok' || (!!p.dup_group && !p.dup_best);
  const keep = (p: Photo) =>
    filter === 'all' ? true : filter === 'unused' ? !used.has(p.id) && !isExcluded(p) : filter === 'excluded' ? isExcluded(p) : hasIssue(p);

  const sorted = useMemo(() => [...photos].sort((a, b) => a.taken_at.localeCompare(b.taken_at) || a.name.localeCompare(b.name)), [photos]);
  const groups = useMemo(() => {
    if (!events.length) return [{ id: 'all', title: 'Imported photos (sorted by date taken)', ids: sorted.map((p) => p.id) }];
    const inEvent = new Set(events.flatMap((e) => e.photo_ids));
    const g = events.map((e) => ({ id: e.id, title: e.title, ids: e.photo_ids }));
    const rest = sorted.filter((p) => !inEvent.has(p.id)).map((p) => p.id);
    if (rest.length) g.push({ id: 'rest', title: 'Left out / not in timeline', ids: rest });
    return g;
  }, [events, sorted]);

  const card = (p: Photo) => (
    <div key={p.id} className={`thumb ${selected.has(p.id) ? 'sel' : ''} ${isExcluded(p) ? 'excluded' : ''}`}
      draggable onDragStart={(e) => { e.dataTransfer.setData('application/x-alb-photo', p.id); e.dataTransfer.effectAllowed = 'copy'; }}
      onClick={(e) => onSelect(p.id, e.metaKey || e.ctrlKey || e.shiftKey)}
      onDoubleClick={() => used.has(p.id) && onOpenPage(used.get(p.id)!)}
      title={`${p.name}\n${new Date(p.taken_at).toLocaleString()}${p.time_source !== 'exif' ? `  (time from ${p.time_source})` : ''}`}>
      <img src={thumbUrl(p.id)} alt={p.name} loading="lazy" />
      <div className="badges">
        {p.faces.length > 0 && <span className="b face" title={`${p.faces.length} face(s)`}>☺{p.faces.length}</span>}
        {p.blurry && <span className="b warn" title="Soft / out of focus">blur</span>}
        {p.eyes_closed > 0 && <span className="b warn" title="Eyes closed">eyes</span>}
        {p.dup_group != null && <span className={`b ${p.dup_best ? 'ok' : 'dim'}`} title={p.dup_best ? 'Best of a near-duplicate group' : 'Near-duplicate of a better shot'}>{p.dup_best ? '★' : 'dup'}</span>}
        {p.time_source !== 'exif' && <span className="b dim" title={`No EXIF capture time – using ${p.time_source}`}>?t</span>}
      </div>
      {used.has(p.id) && <div className="usedtag">p{(used.get(p.id) ?? 0) + 1}</div>}
      <button className="xbtn" title={isExcluded(p) ? 'Include in album' : 'Leave out of album'} onClick={(e) => { e.stopPropagation(); onToggleExclude(p.id); }}>{isExcluded(p) ? '+' : '×'}</button>
    </div>
  );

  return (
    <div className="library">
      <div className="filters">
        {(['all', 'unused', 'excluded', 'issues'] as Filter[]).map((f) => (
          <button key={f} className={filter === f ? 'on' : ''} onClick={() => setFilter(f)}>{f}</button>
        ))}
      </div>
      <div className="libscroll">
        {photos.length === 0 && <div className="empty">Import photos or a folder to begin.<br />Capture time, faces and quality are analysed locally.</div>}
        {groups.map((g) => {
          const ps = g.ids.map((i) => byId.get(i)).filter(Boolean).filter((p) => keep(p!)) as Photo[];
          if (!ps.length) return null;
          return (
            <div key={g.id} className="group">
              <div className="grouphead">{g.title} <span>{ps.length}</span></div>
              <div className="grid">{ps.map(card)}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
