const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('albphoto', {
  isElectron: true,
  platform: process.platform,
  engineInfo: () => ipcRenderer.invoke('engine-info'),
  pickPhotos: () => ipcRenderer.invoke('pick-photos'),
  pickFolder: (title) => ipcRenderer.invoke('pick-folder', title),
  pickIcc: () => ipcRenderer.invoke('pick-icc'),
  saveProjectPath: (def) => ipcRenderer.invoke('save-project-path', def),
  openProjectPath: () => ipcRenderer.invoke('open-project-path'),
  reveal: (p) => ipcRenderer.invoke('reveal', p),
  openPath: (p) => ipcRenderer.invoke('open-path', p),
  jobProgress: (frac) => ipcRenderer.invoke('job-progress', frac),
  jobNotify: (title, body) => ipcRenderer.invoke('job-notify', { title, body }),
});
