import { useEffect, useRef, useState } from 'react';
import SettingsDialog from './SettingsDialog';
import { api, thumbUrl } from '../api';
import type { Profile, ProjectSummary } from '../types';
import { ProfileChip } from './ProfileDialog';

const MODE: Record<string, string> = { collage: 'Collage pages', spread: 'Photobook spreads', prints: 'Single prints' };
const ago = (iso: string) => {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return 'just now'; if (s < 3600) return `${Math.floor(s / 60)} min ago`; if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
};

/** Cover picture. A failed load is retried (the engine may still be rebuilding the thumbnail) instead of staying hidden for good. */
function CoverImg({ id }: { id: string }) {
  const [tries, setTries] = useState(0);
  useEffect(() => { setTries(0); }, [id]);
  if (tries > 3) return null;
  return <img key={tries} src={thumbUrl(id) + (tries ? `&r=${tries}` : '')} alt="" onError={() => setTimeout(() => setTries((n) => n + 1), 1200)} />;
}

interface Props { profile: Profile | null; onEditProfile: () => void; engineStatus: string; onOpen: (path: string) => void; onCreate: (name: string) => void; onOpenFile: () => void; notify: (m: string, k?: 'info' | 'error') => void; refreshKey: number; ready: boolean }

export default function Home({ profile, onEditProfile, engineStatus, onOpen, onCreate, onOpenFile, notify, refreshKey, ready }: Props) {
  const [items, setItems] = useState<ProjectSummary[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [dir, setDir] = useState('');
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState('');
  const [renaming, setRenaming] = useState<string | null>(null);
  const [menu, setMenu] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = () => api.projects().then((r) => { setItems(r.projects); setDir(r.dir); setLoadError(null); }).catch((e) => { setItems(null); setLoadError(String(e.message ?? e)); });
  useEffect(() => { if (ready) load(); }, [refreshKey, ready]);
  useEffect(() => { if (naming) inputRef.current?.focus(); }, [naming]);
  useEffect(() => { const c = () => setMenu(null); window.addEventListener('click', c); return () => window.removeEventListener('click', c); }, []);

  const act = async (fn: () => Promise<unknown>) => { try { await fn(); await load(); } catch (e: any) { notify(String(e.message ?? e), 'error'); } };
  const create = () => { onCreate(name.trim() || 'Untitled album'); setNaming(false); setName(''); };

  return (
    <div className="home">
      <div className="homehead">
        <div>
          <div className="brand big">◧ Albphoto</div>
          <div className="dim">Your albums</div>
        </div>
        <span className="grow" />
        <ProfileChip profile={profile} onClick={onEditProfile} />
        <button onClick={onOpenFile}>Open file…</button>
        <button onClick={() => setSettingsOpen(true)} title="Settings – where projects are saved">⚙ Settings</button>
        {naming ? (
          <span className="newform">
            <input ref={inputRef} value={name} placeholder="Album name, e.g. Summer in Lisbon" onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') create(); if (e.key === 'Escape') setNaming(false); }} />
            <button className="primary" onClick={create}>Create</button>
            <button onClick={() => setNaming(false)}>Cancel</button>
          </span>
        ) : <button className="primary big" onClick={() => setNaming(true)}>+ New project</button>}
      </div>

      {loadError && (
        <div className="homeempty">
          <h1>Can't reach the Albphoto engine</h1>
          <p className="dim">{loadError}</p>
          <button className="primary big" onClick={load}>Retry</button>
        </div>
      )}
      {items && items.length === 0 && (
        <div className="homeempty">
          <h1>No albums yet</h1>
          <p>Create a project, import your photos, and Albphoto will arrange them by date and keep faces off the folds.</p>
          <button className="primary big" onClick={() => setNaming(true)}>+ New project</button>
        </div>
      )}

      <div className="cards">
        {items?.map((p) => (
          <div key={p.path} className="card" onClick={() => renaming !== p.path && onOpen(p.path)}>
            <div className="cover">
              {p.cover ? <CoverImg id={p.cover} /> : null}
              {!p.photos && <span className="dim">Empty</span>}
            </div>
            <div className="cardbody">
              {renaming === p.path ? (
                <input autoFocus defaultValue={p.name} onClick={(e) => e.stopPropagation()}
                  onKeyDown={(e) => { if (e.key === 'Escape') setRenaming(null); if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
                  onBlur={(e) => { const v = e.target.value.trim(); setRenaming(null); if (v && v !== p.name) act(() => api.renameProject(p.path, v)); }} />
              ) : <b title={p.name}>{p.name}</b>}
              <div className="dim">{p.pages} {p.pages === 1 ? 'print/page' : 'prints/pages'} · {p.photos} photos{p.mode ? ` · ${MODE[p.mode] ?? p.mode}` : ''}</div>
              <div className="dim">Edited {ago(p.modified)}{p.in_library ? '' : ' · outside library'}</div>
            </div>
            <button className="more" title="More" onClick={(e) => { e.stopPropagation(); setMenu(menu === p.path ? null : p.path); }}>⋯</button>
            {menu === p.path && (
              <div className="menu" onClick={(e) => e.stopPropagation()}>
                <button onClick={() => { setMenu(null); onOpen(p.path); }}>Open</button>
                <button onClick={() => { setMenu(null); setRenaming(p.path); }}>Rename</button>
                <button onClick={() => { setMenu(null); act(() => api.duplicateProject(p.path)); }}>Duplicate</button>
                <button className="danger" onClick={() => { setMenu(null); if (window.confirm(`Delete “${p.name}”?\nYour photos are not touched, and the project file is kept in the .trash folder.`)) act(() => api.deleteProject(p.path)); }}>Delete</button>
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="homefoot dim">{dir && `Projects are saved automatically in ${dir}`} {dir && <button className="linkbtn" onClick={() => setSettingsOpen(true)}>Change…</button>} · {engineStatus}</div>
      {settingsOpen && <SettingsDialog onClose={() => { setSettingsOpen(false); load(); }} onChanged={(m) => { notify(m); load(); }} />}
      <div className="homefoot dim">Albphoto · Created by Eduard Stefan · <span className="freepill">Free to use · Free license</span></div>
    </div>
  );
}
