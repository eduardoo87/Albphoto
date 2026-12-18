import { useRef, useState } from 'react';
import { api } from '../api';
import type { Profile } from '../types';

const FIELDS: { key: 'name' | 'phone' | 'email' | 'website' | 'facebook' | 'instagram'; label: string; ph: string; type?: string }[] = [
  { key: 'name', label: 'Photographer / studio name', ph: 'e.g. Anna Lens Photography' },
  { key: 'phone', label: 'Telephone', ph: '+44 7700 900000', type: 'tel' },
  { key: 'email', label: 'Email', ph: 'hello@yourstudio.com', type: 'email' },
  { key: 'website', label: 'Website', ph: 'www.yourstudio.com' },
  { key: 'facebook', label: 'Facebook', ph: 'page name or link' },
  { key: 'instagram', label: 'Instagram', ph: '@yourhandle' },
];

interface Props { initial: Profile; first: boolean; onDone: (p: Profile) => void; onClose: () => void }

/** Photographer profile. Every field is optional; "Skip" just closes it. Stored only on this computer. */
export default function ProfileDialog({ initial, first, onDone, onClose }: Props) {
  const [f, setF] = useState({ name: initial.name, phone: initial.phone, email: initial.email, website: initial.website, facebook: initial.facebook, instagram: initial.instagram, language: initial.language });
  const [logo, setLogo] = useState<string | null>(initial.logo);       // data URL shown in the preview
  const [newLogo, setNewLogo] = useState<string | null>(null);         // only set when the user picked a file
  const [removeLogo, setRemoveLogo] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  const pick = (fl: FileList | null) => {
    const file0 = fl?.[0]; if (!file0) return;
    if (!file0.type.startsWith('image/')) { setErr('Please choose an image file (PNG, JPG, …).'); return; }
    const r = new FileReader();
    r.onload = () => { setLogo(String(r.result)); setNewLogo(String(r.result)); setRemoveLogo(false); setErr(null); };
    r.readAsDataURL(file0);
  };
  const save = async () => {
    setSaving(true); setErr(null);
    try { onDone(await api.saveProfile({ ...f, onboarded: true, ...(newLogo ? { logo: newLogo } : {}), ...(removeLogo ? { remove_logo: true } : {}) })); }
    catch (e: any) { setErr(String(e.message ?? e)); setSaving(false); }
  };
  const skip = async () => { try { onDone(await api.saveProfile({ onboarded: true })); } catch { onClose(); } };

  return (
    <div className="modal" onMouseDown={(e) => { if (e.target === e.currentTarget && !first) onClose(); }}>
      <div className="dialog profile" role="dialog" aria-label="Photographer profile">
        <h2>{first ? 'Welcome – set up your photographer profile' : 'Photographer profile'}</h2>
        <p className="dim">Your name and logo appear in the top bar and on the album-info sheet you can send to the print lab together with the files.
          Everything is optional – leave it empty and Albphoto works exactly the same.</p>
        <div className="privacy">🔒 Stored only on this computer. Nothing is uploaded or shared – Albphoto never sends your details anywhere.</div>

        <div className="logorow">
          <div className="logobox">{logo ? <img src={logo} alt="Your logo" /> : <span className="dim">No logo</span>}</div>
          <div>
            <button onClick={() => file.current?.click()}>{logo ? 'Change logo…' : 'Upload logo…'}</button>{' '}
            {logo && <button className="small" onClick={() => { setLogo(null); setNewLogo(null); setRemoveLogo(true); }}>Remove</button>}
            <div className="hint">PNG with a transparent background looks best. It is shrunk and kept on this computer.</div>
            <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { pick(e.target.files); e.target.value = ''; }} />
          </div>
        </div>

        <div className="formgrid">
          {FIELDS.map((x) => (
            <label key={x.key} className={`field ${x.key === 'name' ? 'span2' : ''}`}><span>{x.label}</span>
              <input type={x.type ?? 'text'} value={f[x.key]} placeholder={x.ph} onChange={(e) => setF({ ...f, [x.key]: e.target.value })} /></label>
          ))}
          <label className="field span2"><span>Language of the exported album-info PDF</span>
            <select value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}>
              {Object.entries(initial.languages).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></label>
        </div>
        <div className="hint">The app itself stays in English; this only sets the language of the PDF you send to the print lab.</div>
        {err && <div className="hint bad">{err}</div>}
        <div className="dialogfoot">
          <span className="hint">{first ? 'You can change this any time from the top bar.' : ''}</span>
          <button onClick={first ? skip : onClose}>{first ? 'Skip for now' : 'Cancel'}</button>
          <button className="primary" disabled={saving} onClick={save}>Save profile</button>
        </div>
      </div>
    </div>
  );
}

/** Photographer name + tiny logo for the top bar. Click to edit. */
export function ProfileChip({ profile, onClick }: { profile: Profile | null; onClick: () => void }) {
  const has = !!(profile && (profile.name || profile.logo));
  return (
    <button className={`profilechip ${has ? '' : 'empty'}`} onClick={onClick} title="Photographer profile (stored only on this computer)">
      {profile?.logo && <img src={profile.logo} alt="" />}
      <span>{has ? profile!.name || 'Photographer profile' : '+ Photographer profile'}</span>
    </button>
  );
}
