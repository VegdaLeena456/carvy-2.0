const { app, BrowserWindow, globalShortcut, ipcMain, screen } = require('electron');
const path = require('path');

app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

const CURSOR_WINDOW_SIZE = 56;
const CURSOR_HOTSPOT_X = 12;
const CURSOR_HOTSPOT_Y = 12;

let mainWindow = null;
let cursorWindow = null;
let dragInterval = null;
let cursorHideTimer = null;
let cursorMoveTimer = null;
let cursorPosition = null;
let mousePassthroughTimer = null;
let interactiveRegions = [];
let ignoringMouse = null;
let dragActive = false;
let compactMode = true;

function createOverlayWindow() {
  const { workArea } = screen.getPrimaryDisplay();
  const winWidth = 520;
  const winHeight = 215;
  const startX = workArea.x + workArea.width - winWidth - 24;
  const startY = workArea.y + Math.round((workArea.height - winHeight) / 2);

  mainWindow = new BrowserWindow({
    width: winWidth,
    height: winHeight,
    x: startX,
    y: startY,
    show: true,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: false,
    resizable: true,
    hasShadow: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  });

  mainWindow.setIgnoreMouseEvents(true, { forward: true });
  ignoringMouse = true;

  mainWindow.on('close', () => {
    cancelAllWorkForHiddenApp();
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
    ignoringMouse = null;
    dragActive = false;
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    mainWindow.loadURL(devUrl);
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }
}

function createCursorWindow() {
  cursorWindow = new BrowserWindow({
    width: CURSOR_WINDOW_SIZE,
    height: CURSOR_WINDOW_SIZE,
    show: false,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    hasShadow: false,
    focusable: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  });
  cursorWindow.setIgnoreMouseEvents(true, { forward: true });
  cursorWindow.setAlwaysOnTop(true, 'screen-saver');
  cursorWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  cursorWindow.setOpacity(1);
  cursorWindow.loadFile(path.join(__dirname, 'cursor.html'));
}

function resolveCursorPoint(x, y) {
  const displays = screen.getAllDisplays();
  const display =
    displays.find(
      (item) =>
        x >= item.bounds.x &&
        x < item.bounds.x + item.bounds.width &&
        y >= item.bounds.y &&
        y < item.bounds.y + item.bounds.height
    ) || screen.getPrimaryDisplay();
  return {
    x: Math.max(
      display.bounds.x,
      Math.min(x, display.bounds.x + display.bounds.width - 1)
    ),
    y: Math.max(
      display.bounds.y,
      Math.min(y, display.bounds.y + display.bounds.height - 1)
    ),
  };
}

function applyCursorPosition(x, y) {
  if (!cursorWindow || cursorWindow.isDestroyed()) return;
  const point = resolveCursorPoint(x, y);
  cursorWindow.setBounds({
    x: Math.round(point.x) - CURSOR_HOTSPOT_X,
    y: Math.round(point.y) - CURSOR_HOTSPOT_Y,
    width: CURSOR_WINDOW_SIZE,
    height: CURSOR_WINDOW_SIZE,
  });
  if (!cursorWindow.isVisible()) {
    cursorWindow.showInactive();
  }
  cursorWindow.moveTop();
  return point;
}

function stopCursorMove() {
  if (cursorMoveTimer) {
    clearInterval(cursorMoveTimer);
    cursorMoveTimer = null;
  }
}

function animateCursorTo(x, y) {
  stopCursorMove();
  const target = resolveCursorPoint(x, y);
  if (!cursorPosition || !cursorWindow?.isVisible()) {
    cursorPosition = { x: target.x, y: target.y };
    applyCursorPosition(target.x, target.y);
    return target;
  }

  const from = { x: cursorPosition.x, y: cursorPosition.y };
  const dx = target.x - from.x;
  const dy = target.y - from.y;
  const distance = Math.hypot(dx, dy);
  if (distance < 1.5) {
    cursorPosition = { x: target.x, y: target.y };
    applyCursorPosition(target.x, target.y);
    return target;
  }

  const duration = Math.max(90, Math.min(220, 60 + distance * 0.25));
  const startedAt = Date.now();
  cursorMoveTimer = setInterval(() => {
    const progress = Math.min(1, (Date.now() - startedAt) / duration);
    const eased = 1 - Math.pow(1 - progress, 3);
    const point = applyCursorPosition(
      from.x + dx * eased,
      from.y + dy * eased
    );
    cursorPosition = point || {
      x: from.x + dx * eased,
      y: from.y + dy * eased,
    };
    if (progress >= 1) {
      stopCursorMove();
      cursorPosition = { x: target.x, y: target.y };
      applyCursorPosition(target.x, target.y);
    }
  }, 16);
  return target;
}

function showCarvyCursor(state = {}) {
  if (!cursorWindow || cursorWindow.isDestroyed()) return;
  if (cursorHideTimer) {
    clearTimeout(cursorHideTimer);
    cursorHideTimer = null;
  }
  if (!state.visible) {
    stopCursorMove();
    cursorPosition = null;
    cursorWindow.hide();
    return;
  }
  const x = Number(state.x);
  const y = Number(state.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return;
  const point = animateCursorTo(x, y);
  cursorWindow.webContents.send('carvy:cursor-state', {
    ...state,
    x: point.x,
    y: point.y,
  });
  if (!state.stopped) {
    cursorHideTimer = setTimeout(() => {
      if (cursorWindow && !cursorWindow.isDestroyed()) {
        stopCursorMove();
        cursorPosition = null;
        cursorWindow.hide();
      }
    }, 4500);
  }
}

function updateMousePassthrough() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (!mainWindow.isVisible() || mainWindow.isMinimized()) return;
  if (dragActive) {
    if (!ignoringMouse) return;
    ignoringMouse = false;
    mainWindow.setIgnoreMouseEvents(false, { forward: true });
    return;
  }
  const bounds =
    typeof mainWindow.getContentBounds === 'function'
      ? mainWindow.getContentBounds()
      : mainWindow.getBounds();
  const point = screen.getCursorScreenPoint();
  const localX = point.x - bounds.x;
  const localY = point.y - bounds.y;
  const inside = interactiveRegions.some(
    (region) =>
      localX >= region.x &&
      localX <= region.x + region.width &&
      localY >= region.y &&
      localY <= region.y + region.height
  );
  const ignore = !inside;
  if (ignore === ignoringMouse) return;
  ignoringMouse = ignore;
  mainWindow.setIgnoreMouseEvents(ignore, { forward: true });
}

function notifyRendererStop() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.webContents.isDestroyed()) return;
  mainWindow.webContents.send('carvy:stop');
}

function emergencyStop() {
  showCarvyCursor({ visible: false, stopped: true });
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('carvy:emergency-stop');
  }
}

function showMainWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
  mainWindow.webContents.send('carvy:activate');
}

function toggleOverlay(action = 'toggle') {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
    return;
  }
  if (action === 'voice') {
    if (!mainWindow.isVisible() || !mainWindow.isFocused()) {
      mainWindow.show();
      mainWindow.focus();
      mainWindow.webContents.send('carvy:activate');
    }
    mainWindow.webContents.send('carvy:toggle-voice');
    return;
  }
  if (!mainWindow.isVisible()) {
    mainWindow.show();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
    return;
  }
  notifyRendererStop();
  showCarvyCursor({ visible: false, stopped: true });
  mainWindow.hide();
}

function cancelAllWorkForHiddenApp() {
  notifyRendererStop();
  showCarvyCursor({ visible: false, stopped: true });
}

ipcMain.on('carvy:cursor-state', (_event, state) => {
  showCarvyCursor(state || {});
});

ipcMain.on('carvy:set-interactive-regions', (_event, regions) => {
  if (!Array.isArray(regions)) {
    interactiveRegions = [];
  } else {
    interactiveRegions = regions
      .filter((region) => region && typeof region === 'object')
      .slice(0, 20)
      .map((region) => ({
        x: Number(region.x) || 0,
        y: Number(region.y) || 0,
        width: Math.max(0, Number(region.width) || 0),
        height: Math.max(0, Number(region.height) || 0),
      }))
      .filter((region) => region.width > 0 && region.height > 0);
  }
  updateMousePassthrough();
});

ipcMain.on('carvy:drag-start', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (dragInterval) clearInterval(dragInterval);
  dragActive = true;
  ignoringMouse = false;
  mainWindow.setIgnoreMouseEvents(false, { forward: true });

  const startCursor = screen.getCursorScreenPoint();
  const startBounds = mainWindow.getBounds();

  dragInterval = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      clearInterval(dragInterval);
      dragInterval = null;
      return;
    }
    const cur = screen.getCursorScreenPoint();
    const nx = Math.round(startBounds.x + (cur.x - startCursor.x));
    const ny = Math.round(startBounds.y + (cur.y - startCursor.y));
    mainWindow.setPosition(nx, ny);
  }, 16);
});

ipcMain.on('carvy:drag-end', () => {
  dragActive = false;
  if (dragInterval) {
    clearInterval(dragInterval);
    dragInterval = null;
  }
  updateMousePassthrough();
});

function resizeOverlayWindow(width, height, { anchorRight = false } = {}) {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const bounds = mainWindow.getBounds();
  const { workArea } = screen.getDisplayMatching(bounds);
  const targetW = Math.max(200, Math.min(Math.round(Number(width) || 0), workArea.width));
  const targetH = Math.max(120, Math.min(Math.round(Number(height) || 0), workArea.height));

  let nextX = anchorRight ? bounds.x + bounds.width - targetW : bounds.x;
  let nextY = bounds.y;
  if (nextX + targetW > workArea.x + workArea.width) {
    nextX = workArea.x + workArea.width - targetW;
  }
  if (nextY + targetH > workArea.y + workArea.height) {
    nextY = workArea.y + workArea.height - targetH;
  }
  if (nextX < workArea.x) nextX = workArea.x;
  if (nextY < workArea.y) nextY = workArea.y;

  if (
    bounds.width !== targetW ||
    bounds.height !== targetH ||
    bounds.x !== Math.round(nextX) ||
    bounds.y !== Math.round(nextY)
  ) {
    mainWindow.setBounds({
      x: Math.round(nextX),
      y: Math.round(nextY),
      width: targetW,
      height: targetH,
    });
  }
}

ipcMain.on('carvy:set-mode', (_event, compact) => {
  compactMode = Boolean(compact);
  if (compactMode) return;
  resizeOverlayWindow(900, 680, { anchorRight: true });
});

ipcMain.on('carvy:resize-overlay', (_event, size) => {
  if (!size || typeof size !== 'object') return;
  resizeOverlayWindow(size.width, size.height, { anchorRight: compactMode });
});

ipcMain.on('carvy:show-window', () => {
  showMainWindow();
});

ipcMain.on('carvy:minimize-window', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.minimize();
});

ipcMain.on('carvy:close-window', () => {
  app.quit();
});

app.whenReady().then(() => {
  createOverlayWindow();
  createCursorWindow();
  mousePassthroughTimer = setInterval(updateMousePassthrough, 16);

  globalShortcut.register('CommandOrControl+Alt+Escape', () => {
    emergencyStop();
  });

  const hotkeys = [
    { key: 'CommandOrControl+Space', action: 'toggle' },
    { key: 'CommandOrControl+Shift+Space', action: 'toggle' },
    { key: 'Alt+J', action: 'voice' },
  ];
  hotkeys.forEach(({ key, action }) => {
    const ok = globalShortcut.register(key, () => {
      toggleOverlay(action);
    });
    if (ok) {
      console.log(`[Hotkey] Registered ${key} (${action})`);
    } else {
      console.warn(`[Hotkey] ${key} could not be registered (already in use by another app).`);
    }
  });
});

app.on('activate', () => {
  showMainWindow();
});

app.on('before-quit', () => {
  cancelAllWorkForHiddenApp();
});

app.on('will-quit', () => {
  if (dragInterval) clearInterval(dragInterval);
  if (cursorMoveTimer) clearInterval(cursorMoveTimer);
  if (cursorHideTimer) clearTimeout(cursorHideTimer);
  if (mousePassthroughTimer) clearInterval(mousePassthroughTimer);
  globalShortcut.unregisterAll();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
