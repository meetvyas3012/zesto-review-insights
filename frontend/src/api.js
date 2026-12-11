// Small fetch helpers. Every call throws an Error with a readable message on failure.
async function request(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("Can't reach the server. Is the backend running?");
  }
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) throw new Error(body?.error || body?.answer || `Request failed (${res.status})`);
  return body;
}

export const query = (params) => {
  const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "" && v != null));
  const qs = new URLSearchParams(clean).toString();
  return qs ? `?${qs}` : "";
};

export const api = {
  status: () => request("/api/status"),
  filters: () => request("/api/filters"),
  themes: (f) => request(`/api/themes${query(f)}`),
  trends: (f) => request(`/api/trends${query(f)}`),
  reviews: (p) => request(`/api/reviews${query(p)}`),
  retry: (id) => request(`/api/batches/${id}/retry`, { method: "POST" }),
  ask: (question) =>
    request("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),
  importCsv: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/api/import", { method: "POST", body: form });
  },
};
