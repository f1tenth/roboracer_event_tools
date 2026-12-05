// Requests to the Event Manager server.
//
// The access token lives only in this page: in memory and in sessionStorage, which the
// browser keeps per tab and per port. It reaches the page once, from the address:
// `?token=...` (the address printed in the terminal) is stored as it is; `?launch=...`
// (the one-time code of the address the manager opened) is exchanged for the token with
// POST /api/session. Either is removed from the address bar at once. Every request then
// carries the token in the X-Event-Tools-Token header; there is no cookie.

const HEADER = "X-Event-Tools-Token";
const STORE = "event-tools-token";

let memoryToken = "";
let unauthorizedHandler = null;

function remember(value) {
  memoryToken = value;
  try { sessionStorage.setItem(STORE, value); } catch { /* the page still works this load */ }
}

/** The access token of this session, or "" when the page was opened without it. */
export function token() {
  if (memoryToken) return memoryToken;
  try { memoryToken = sessionStorage.getItem(STORE) || ""; } catch { memoryToken = ""; }
  return memoryToken;
}

/** Take the token (or launch code) from the address, then remove it from there. */
export async function startSession() {
  const params = new URLSearchParams(location.search);
  const given = params.get("token");
  const launch = params.get("launch");
  if (given !== null || launch !== null) history.replaceState(null, "", location.pathname + location.hash);
  if (given) {
    remember(given);
  } else if (launch) {
    try {
      const res = await fetch("/api/session", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ launch }), credentials: "omit", cache: "no-store",
      });
      if (res.ok) remember((await res.json()).token);
    } catch { /* no token: the page says what to do */ }
  }
  return token();
}

/** Called when the server answers 401 (no token) or 403 for a wrong token. */
export function onUnauthorized(handler) {
  unauthorizedHandler = handler;
}

/** A failed request: .status (0 when the server did not answer) and .data (the JSON body). */
export class ApiError extends Error {
  constructor(status, data) {
    super((data && data.error) || (status ? `HTTP ${status}` : "no answer"));
    this.name = "ApiError";
    this.status = status;
    this.data = data || {};
  }
}

/** path + query object -> URL string; undefined and null values are left out. */
export function url(path, query) {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${path}${path.includes("?") ? "&" : "?"}${text}` : path;
}

async function send(method, path, { query, json, body, contentType } = {}) {
  const headers = { [HEADER]: token() };
  let payload = body;
  if (json !== undefined) {
    payload = JSON.stringify(json);
    headers["Content-Type"] = "application/json";
  } else if (contentType) {
    headers["Content-Type"] = contentType;
  }
  let res;
  try {
    res = await fetch(url(path, query), { method, headers, body: payload, credentials: "omit", cache: "no-store" });
  } catch (e) {
    throw new ApiError(0, { error: "The Event Manager did not answer. Is it still running?" });
  }
  return res;
}

async function fail(res) {
  const type = res.headers.get("Content-Type") || "";
  let data = null;
  if (type.includes("application/json")) {
    try { data = await res.json(); } catch { data = null; }
  } else {
    const text = await res.text();
    data = { error: text.trim() || res.statusText };
  }
  const err = new ApiError(res.status, data);
  const wrongToken = res.status === 403 && /token/i.test(err.message);
  if ((res.status === 401 || wrongToken) && unauthorizedHandler) unauthorizedHandler(err);
  return err;
}

async function request(method, path, options) {
  const res = await send(method, path, options);
  if (!res.ok) throw await fail(res);
  const type = res.headers.get("Content-Type") || "";
  if (type.includes("application/json")) {
    try { return await res.json(); } catch { return null; }
  }
  return res.text();
}

function filenameOf(disposition) {
  const m = /filename="([^"]+)"/.exec(disposition || "");
  return m ? m[1] : "";
}

/** GET path?query with the token and save the answer as a file (an <a href> cannot
 *  carry the token). Resolves to the file name used. */
async function download(path, query, filename) {
  const res = await send("GET", path, { query });
  if (!res.ok) throw await fail(res);
  const blob = await res.blob();
  const name = filename || filenameOf(res.headers.get("Content-Disposition")) || "download";
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  return name;
}

export const api = {
  /** GET path?query -> parsed JSON. Rejects with ApiError. */
  get: (path, query) => request("GET", path, { query }),
  /** POST JSON body to path?query -> parsed JSON. Rejects with ApiError. */
  post: (path, body, query) => request("POST", path, { query, json: body === undefined ? {} : body }),
  /** Upload a File or Blob to the event folder at target (e.g. "images/logo.png"). */
  upload: (target, file, { overwrite = false } = {}) => request("POST", "/api/upload", {
    query: { path: target, overwrite: overwrite ? 1 : undefined },
    body: file,
    contentType: "application/octet-stream",
  }),
  /** GET path?query with the token and save the answer as a file. */
  download,
  /** path + query as a URL string. It carries no token: the manager answers it only
   *  through api.get/post/download, never as <img src>, <a href> or <iframe src>. */
  url,
};
