export interface Busy {
  label: string; frac?: number; done?: number; total?: number; startedAt?: number; jobId?: string;
  current?: string[]; cancelling?: boolean; cached?: number; unit?: string;
}

const fmtDur = (s: number) => (s < 60 ? `${Math.max(1, Math.round(s))} sec` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`);

/** Progress card: counts, speed, time left, what is being processed, and a Cancel button for jobs that support it. */
export default function BusyOverlay({ busy, onCancel, style }: { busy: Busy; onCancel?: () => void; style?: React.CSSProperties }) {
  const elapsed = busy.startedAt ? (Date.now() - busy.startedAt) / 1000 : 0;
  const live = busy.done != null && busy.total ? busy.done - (busy.cached ?? 0) : 0;      // photos that needed real work (cache hits are instant)
  const rate = elapsed > 2 && live > 1 ? live / elapsed : 0;
  const remaining = busy.total != null && busy.done != null ? busy.total - busy.done : 0;
  const eta = rate && remaining ? remaining / rate : 0;
  const unit = busy.unit ?? 'photos';
  return (
    <div className="busy" style={style}>
      <div className="busytitle">{busy.cancelling ? 'Stopping…' : busy.label}</div>
      {busy.frac != null && <div className="bar"><i style={{ width: `${Math.round(busy.frac * 100)}%` }} /></div>}
      {busy.total != null && busy.done != null && (
        <div className="busymeta">
          {busy.done} / {busy.total} {unit}
          {rate > 0 && ` · ${rate >= 10 ? Math.round(rate) : rate.toFixed(1)}/s`}
          {eta > 0 && !busy.cancelling && ` · about ${fmtDur(eta)} left`}
          {busy.cached ? ` · ${busy.cached} already known` : ''}
        </div>
      )}
      {busy.current && busy.current.length > 0 && !busy.cancelling && <div className="busycur" title={busy.current.join(', ')}>{busy.current.slice(0, 2).join(', ')}{busy.current.length > 2 ? '…' : ''}</div>}
      {onCancel && busy.jobId && (
        <div className="busyfoot">
          {!busy.cancelling && eta > 15 && <span className="dim">You can switch to another app – Albphoto will notify you when it is done.</span>}
          <button className="small" disabled={busy.cancelling} onClick={onCancel}>{busy.cancelling ? 'Stopping…' : 'Cancel'}</button>
        </div>
      )}
    </div>
  );
}
