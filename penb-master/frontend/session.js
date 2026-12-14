// Tabs select independent HttpOnly cookies. Never put a login token in JS or a URL.
const key = "penb.window";
let slot;
try { slot = sessionStorage.getItem(key); }
catch { /* Storage restrictions should not prevent opening a public questionnaire. */ }

export function newWindowSession() {
  slot = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
  try { sessionStorage.setItem(key, slot); }
  catch { /* The window will need a fresh sign-in after reload. */ }
}
if (!/^[a-f0-9]{32}$/.test(slot)) newWindowSession();

export function windowFetch(path, options = {}) {
  if (options.credentials === "omit") return fetch(path, options);
  const headers = new Headers(options.headers);
  headers.set("X-Penb-Window", slot);
  return fetch(path, {...options, headers, mode:"same-origin"});
}

// Browsers can't attach custom headers to native downloads and image elements.
export function windowLink(path) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin) throw Error("Neplatný odkaz na soubor.");
  url.searchParams.set("penb_slot", slot);
  return url.pathname + url.search + url.hash;
}
