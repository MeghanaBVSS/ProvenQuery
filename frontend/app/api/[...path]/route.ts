import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

/** Same-origin proxy to the API. It keeps the API token on the server and streams responses, including SSE. */
async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const base = process.env.PQ_API_URL ?? "http://127.0.0.1:8000";
  // The browser sends Sec-Fetch-Site by itself, so this stops other sites from driving a local instance.
  const site = req.headers.get("sec-fetch-site");
  if (req.method !== "GET" && site && site !== "same-origin" && site !== "none") {
    return Response.json({ error: { code: "forbidden", message: "Cross-site requests are not allowed", detail: {} } }, { status: 403 });
  }
  const headers = new Headers();
  for (const h of ["content-type", "accept", "last-event-id"]) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  if (process.env.PQ_API_TOKEN) headers.set("authorization", `Bearer ${process.env.PQ_API_TOKEN}`);
  try {
    const res = await fetch(`${base}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`, {
      method: req.method, headers, body: req.method === "GET" || req.method === "DELETE" ? undefined : await req.text(), signal: req.signal, cache: "no-store",
    });
    const out = new Headers();
    for (const h of ["content-type", "content-disposition", "cache-control", "x-accel-buffering"]) {
      const v = res.headers.get(h);
      if (v) out.set(h, v);
    }
    return new Response(res.status === 204 ? null : res.body, { status: res.status, headers: out });
  } catch {
    return Response.json({ error: { code: "api_unreachable", message: "The ProvenQuery API is not running", detail: {} } }, { status: 502 });
  }
}

export { proxy as DELETE, proxy as GET, proxy as POST, proxy as PUT };
