const { contextBridge, ipcRenderer } = require('electron');

const on = (channel) => (cb) => ipcRenderer.on(channel, (_e, payload) => cb(payload));
contextBridge.exposeInMainWorld('splash', {
  onStatus: on('splash-status'),
  onInfo: on('splash-info'),
  onClose: on('splash-close'),
});
