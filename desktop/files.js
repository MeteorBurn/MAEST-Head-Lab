// Windows owns the dialogs and paths. The page sees names and batch offsets.
(() => {
  // Save each file with the native dialog. Multiple exports need no browser permissions.
  window.addEventListener('DOMContentLoaded', () => {
    window.downloadJSON = (value, name) =>
      chrome.webview.postMessage({ name, text: JSON.stringify(value, null, 2) });
  });
  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[download]');
    if (!link || !link.pathname.startsWith('/api/export/')) return;
    event.preventDefault();
    chrome.webview.postMessage({ url: link.pathname });
  }, true);
  const pending = new Map();
  let serial = 0;
  chrome.webview.addEventListener('message', ({ data }) => {
    const entry = pending.get(data.id);
    if (!entry) return;
    if (data.scanning) {
      return entry.startScan(() => chrome.webview.postMessage({ action: 'cancelScan', selection: data.id }));
    }
    pending.delete(data.id);
    entry.resolve(data);
  });
  async function request(action, fields, startScan) {
    const data = await new Promise((resolve, reject) => {
      const id = ++serial;
      pending.set(id, { resolve, startScan });
      try {
        chrome.webview.postMessage({ id, action, ...fields });
      } catch (error) {
        pending.delete(id);
        reject(error);
      }
    });
    if (data.cancelled) return null;
    if (data.count != null) return { length: data.count, selection: data.id };
    const bytes = Uint8Array.from(atob(data.body), (c) => c.charCodeAt(0));
    const body = JSON.parse(new TextDecoder().decode(bytes));
    if (data.status >= 400) throw new Error(body.detail);
    return body;
  }
  window.pickLocal = (action, startScan) => request(action, null, startScan);
  window.linkAudio = (batch) => request('link', batch);
  window.releaseLocal = (selection) => chrome.webview.postMessage({ action: 'release', selection });
})();
