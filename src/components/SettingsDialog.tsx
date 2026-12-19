import { useEffect, useState } from 'react';
import { api } from '../api';
import type { AppSettings } from '../types';

interface Props { onClose: () => void; onChanged: (msg: string) => void }

/** Where projects are stored. Photos are never copied – only the small .albphoto files live here. */
export default function SettingsDialog({ onClose, onChanged }: Props) {
  const [s, setS] = useState<AppSettings | null>(null);
  const [move, setMove] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.settings().then(setS).catch((e) => setErr(String(e.message ?? e))); }, []);

  const apply = async (path: string | null) => {
    setBusy(true); setErr(null);
    try {
      const r = await api.setProjectsDir(path, move);
      setS(r);
      const bits = [`Projects folder: ${r.projects_dir}`];
      if (r.moved) bits.push(`${r.moved} project(s) moved`);
      if (r.skipped) bits.push(`${r.skipped} skipped (a file with the same name already exists there)`);
      onChanged(bits.join(' · '));
    } catch (e: any) { setErr(String(e.message ?? e)); }
    setBusy(false);
  };
  const change = async () => {
    const d = window.albphoto ? await window.albphoto.pickFolder('Choose where to save projects') : window.prompt('Absolute path of the projects folder:');
    if (d) apply(d);
  };

  return (
    <div className="modal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dialog profile" role="dialog" aria-label="Settings">
        <h2>Settings</h2>
        <h4>Projects folder</h4>
        {!s ? <p className="dim">Loading…</p> : (
          <>
            <div className="pathbox" data-testid="projects-dir">{s.projects_dir}</div>
            <div className="hint">Default: {s.default_dir}</div>
            <div className="hint">{s.count} project(s) here · {s.source === 'custom' ? 'folder you chose' : s.source === 'default' ? 'default folder' : 'folder from an earlier version'}</div>
            {s.synced && <div className="privacy warn">⚠ This folder is inside <b>{s.synced}</b>. Cloud-synced folders can upload your projects and sometimes lock files while Albphoto is saving. A plain local folder is safer.</div>}
            <label className="check"><input type="checkbox" checked={move} onChange={(e) => setMove(e.target.checked)} /> Move my existing projects to the new folder</label>
            <div className="dialogfoot" style={{ marginTop: 8 }}>
              <button disabled={busy} onClick={change}>Change folder…</button>
              <button disabled={busy || s.source === 'default'} onClick={() => apply(null)}>Use default folder</button>
            </div>
          </>
        )}
        {err && <div className="hint bad">{err}</div>}
        <h4>What is stored where</h4>
        <p className="hint">Each project is one small <code>.albphoto</code> file (layout and analysis, autosaved). Your photos are never copied or moved – projects only point to them. Thumbnails and analysis are cached in <code>{s?.cache_dir ?? 'the app data folder'}</code> and can be deleted safely.</p>
        <div className="dialogfoot"><span className="hint" style={{ flex: 1 }} /><button className="primary" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}
