// Requests to the Event Manager server.
//
// The server set the cookie event_tools_<port> when the page was opened with the
// token in its address. GET requests (and <img>, <iframe>) are authorised by that
// cookie; every request made here also repeats the token in the X-Event-Tools-Token
// header, which the server requires for POST requests.

const COOKIE = `event_tools_${location.port}`;
const HEADER = "X-Event-Tools-Token";

let unauthorizedHandler = null;

/** The access token of this session, or "" when the page was opened without it. */
export function token() {
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === COOKIE) return decodeURIComponent(rest.join("="));
  }
  return "";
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

async function request(method, path, { query, json, body, contentType } = {}) {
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
    res = await fetch(url(path, query), {
      method, headers, body: payload, credentials: "same-origin", cache: "no-store",
    });
  } catch (e) {
    throw new ApiError(0, { error: "The Event Manager did not answer. Is it still running?" });
  }
  const type = res.headers.get("Content-Type") || "";
  let data = null;
  if (type.includes("application/json")) {
    try { data = await res.json(); } catch { data = null; }
  } else {
    const text = await res.text();
    data = res.ok ? text : { error: text.trim() || res.statusText };
  }
  if (!res.ok) {
    const err = new ApiError(res.status, data);
    const wrongToken = res.status === 403 && /token/i.test(err.message);
    if ((res.status === 401 || wrongToken) && unauthorizedHandler) unauthorizedHandler(err);
    throw err;
  }
  return data;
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
  /** URL for <img src>, <a href> or <iframe src>; the cookie authorises it. */
  url,
};
