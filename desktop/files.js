// In WebView2 file-backed fetch bodies can be missing from WebResourceRequested.
// Pass only the user-selected File to the host. No local paths enter the page.
(() => {
  const original = window.fetch.bind(window);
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
    const resolve = pending.get(data.id);
    if (!resolve) return;
    pending.delete(data.id);
    const body = Uint8Array.from(atob(data.body), (c) => c.charCodeAt(0));
    resolve(new Response(body, { status: data.status }));
  });
  window.fetch = (url, options) => {
    if (!(options?.body instanceof File) || !['/api/audio', '/api/heads'].includes(url))
      return original(url, options);
    return new Promise((resolve, reject) => {
      const id = ++serial;
      pending.set(id, resolve);
      try {
        chrome.webview.postMessageWithAdditionalObjects({ id, url }, [options.body]);
      } catch (error) {
        pending.delete(id);
        reject(error);
      }
    });
  };
})();
