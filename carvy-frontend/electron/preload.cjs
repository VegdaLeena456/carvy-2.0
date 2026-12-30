const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('carvyOverlay', {
  onActivate: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:activate', listener);
    return () => ipcRenderer.removeListener('carvy:activate', listener);
  },
  onToggleVoice: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:toggle-voice', listener);
    return () => ipcRenderer.removeListener('carvy:toggle-voice', listener);
  },
  onEmergencyStop: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:emergency-stop', listener);
    return () => ipcRenderer.removeListener('carvy:emergency-stop', listener);
  },
  onStop: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:stop', listener);
    return () => ipcRenderer.removeListener('carvy:stop', listener);
  },
  onCursorState: (callback) => {
    const listener = (_event, state) => callback(state);
    ipcRenderer.on('carvy:cursor-state', listener);
    return () => ipcRenderer.removeListener('carvy:cursor-state', listener);
  },
  setCursorState: (state) => ipcRenderer.send('carvy:cursor-state', state),
  startDrag: () => ipcRenderer.send('carvy:drag-start'),
  endDrag: () => ipcRenderer.send('carvy:drag-end'),
  setMode: (compact) => ipcRenderer.send('carvy:set-mode', compact),
  resizeOverlay: (size) => ipcRenderer.send('carvy:resize-overlay', size),
  showWindow: () => ipcRenderer.send('carvy:show-window'),
  minimizeWindow: () => ipcRenderer.send('carvy:minimize-window'),
  closeWindow: () => ipcRenderer.send('carvy:close-window'),
  setInteractiveRegions: (regions) =>
    ipcRenderer.send('carvy:set-interactive-regions', regions),
});
