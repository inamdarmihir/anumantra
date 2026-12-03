import { MIN_CONFIDENCE, triage } from "./ai";
import { buildChain } from "./directory";
import { slaDays } from "./escalation";
import { adminPage, homePage, issuePage, managePage, reportPage, REPORT_JS } from "./pages";
import { stripJpeg } from "./photos";
import { chainOf, eventsOf, getIssue, logEvent, makeDraft, markSent, nowIso, petitionsOf, runEscalation } from "./service";
import type { Env, IssueRow } from "./types";

const MAX_PHOTO = 6 * 1024 * 1024;
const enc = new TextEncoder();

const toHex = (b: ArrayBuffer | Uint8Array) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, "0")).join("");
export const sha256Hex = async (s: string) => toHex(await crypto.subtle.digest("SHA-256", enc.encode(s)));

/** Constant-time string comparison. */
export function safeEqual(a: string, b: string): boolean {
  const x = enc.encode(a), y = enc.encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

function secure(r: Response): Response {
  const h = new Headers(r.headers);
  h.set("referrer-policy", "no-referrer"); // private manage links must not leak via Referer
  h.set("x-content-type-options", "nosniff");
  h.set("x-frame-options", "DENY");
  h.set("content-security-policy",
    "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");
  return new Response(r.body, { status: r.status, headers: h });
}

const page = (body: string, status = 200) => new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8" } });
const redirect = (to: string) => new Response(null, { status: 303, headers: { location: to } });
const text = (msg: string, status: number) => new Response(msg, { status });

async function authedIssue(env: Env, id: number, token: string): Promise<IssueRow | null> {
  const issue = await getIssue(env, id);
  if (!issue || !token) return null;
  return safeEqual(await sha256Hex(token), issue.manage_token_hash) ? issue : null;
}

function isAdmin(req: Request, env: Env): boolean {
  const given = new URL(req.url).searchParams.get("token") ?? /(?:^|;\s*)admin_token=([^;]+)/.exec(req.headers.get("cookie") ?? "")?.[1] ?? "";
  return !!env.ADMIN_TOKEN && safeEqual(given, env.ADMIN_TOKEN);
}

async function createReport(req: Request, env: Env): Promise<Response> {
  const f = await req.formData();
  const str = (k: string, max: number) => String(f.get(k) ?? "").trim().slice(0, max);
  if (str("website", 50)) return redirect("/"); // honeypot: bots fill hidden fields
  const title = str("title", 120), description = str("description", 4000), area = str("area", 80), name = str("reporter_name", 80);
  if (!title || !description || !area || !name) return page(reportPage("Please fill in every required field."), 400);

  let photoKey: string | null = null;
  const photo = f.get("photo");
  if (photo instanceof File && photo.size > 0) {
    if (photo.size > MAX_PHOTO) return page(reportPage("Photo is larger than 6 MB."), 400);
    const clean = stripJpeg(new Uint8Array(await photo.arrayBuffer()));
    if (!clean) return page(reportPage("Photo must be a JPEG image."), 400);
    photoKey = `${toHex(crypto.getRandomValues(new Uint8Array(16)))}.jpg`;
    await env.PHOTOS.put(photoKey, clean, { httpMetadata: { contentType: "image/jpeg" } });
  }

  const t = await triage(env, title, description, area);
  const { wardOffice, chain } = buildChain(area, t.category);
  const token = toHex(crypto.getRandomValues(new Uint8Array(24)));
  const res = await env.DB.prepare(
    `INSERT INTO issues (created_at, title, description, area, photo_key, reporter_name, show_name, manage_token_hash,
     category, severity, confidence, summary, ward_office, chain_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending_review')`)
    .bind(nowIso(), title, description, area, photoKey, name, f.get("show_name") ? 1 : 0, await sha256Hex(token),
      t.category, t.severity, t.confidence, t.summary, wardOffice, JSON.stringify(chain)).run();
  const id = res.meta.last_row_id as number;
  await logEvent(env, id, "filed", "Issue filed and triaged by AI");
  if (t.confidence < MIN_CONFIDENCE) await logEvent(env, id, "needs_review", "AI unsure of category; a reviewer should confirm");
  if (chain.length) await makeDraft(env, (await getIssue(env, id))!, 0);
  return redirect(`/manage/${id}?t=${token}&new=1`);
}

async function handle(req: Request, env: Env): Promise<Response> {
  const url = new URL(req.url);
  const path = url.pathname;
  const method = req.method;

  if (method === "GET" && path === "/") {
    const category = url.searchParams.get("category") ?? "", area = url.searchParams.get("area") ?? "";
    let q = "SELECT i.*, (SELECT MIN(sent_at) FROM petitions p WHERE p.issue_id=i.id AND p.state='sent') AS first_sent FROM issues i WHERE 1=1";
    const args: string[] = [];
    if (category) { q += " AND i.category=?"; args.push(category); }
    if (area) { q += " AND i.area LIKE ?"; args.push(`%${area.slice(0, 80)}%`); }
    const rows = await env.DB.prepare(q + " ORDER BY i.id DESC LIMIT 200").bind(...args).all<IssueRow & { first_sent: string | null }>();
    return page(homePage(rows.results, category, area, new Date()));
  }
  if (method === "GET" && path === "/report") return page(reportPage());
  if (method === "GET" && path === "/report.js") return new Response(REPORT_JS, { headers: { "content-type": "text/javascript; charset=utf-8" } });
  if (method === "POST" && path === "/report") return createReport(req, env);

  let m = path.match(/^\/photo\/([a-f0-9]{32}\.jpg)$/);
  if (method === "GET" && m) {
    const obj = await env.PHOTOS.get(m[1]);
    return obj ? new Response(obj.body, { headers: { "content-type": "image/jpeg", "cache-control": "public, max-age=86400" } }) : text("Not found", 404);
  }

  m = path.match(/^\/issue\/(\d+)$/);
  if (method === "GET" && m) {
    const issue = await getIssue(env, Number(m[1]));
    if (!issue) return text("Not found", 404);
    return page(issuePage(issue, chainOf(issue), await eventsOf(env, issue.id), await petitionsOf(env, issue.id, "sent")));
  }

  m = path.match(/^\/manage\/(\d+)(?:\/(sent|resolved))?$/);
  if (m) {
    const id = Number(m[1]);
    if (method === "GET" && !m[2]) {
      const token = url.searchParams.get("t") ?? "";
      const issue = await authedIssue(env, id, token);
      if (!issue) return text("Not found", 404);
      return page(managePage(issue, chainOf(issue), await petitionsOf(env, id, "draft"), await petitionsOf(env, id, "sent"), token, url.searchParams.has("new")));
    }
    if (method === "POST" && m[2]) {
      const f = await req.formData();
      const token = String(f.get("t") ?? "");
      const issue = await authedIssue(env, id, token);
      if (!issue) return text("Not found", 404);
      if (m[2] === "sent") await markSent(env, issue, Number(f.get("petition_id")));
      else {
        await env.DB.prepare("UPDATE issues SET status='resolved' WHERE id=?").bind(id).run();
        await logEvent(env, id, "resolved", "Citizen confirmed the problem is fixed");
      }
      return redirect(`/manage/${id}?t=${encodeURIComponent(token)}`);
    }
  }

  if (method === "GET" && path === "/admin") {
    if (!isAdmin(req, env)) return text("Admin token required (?token=...)", 401);
    const now = new Date();
    const filed = (await env.DB.prepare(
      "SELECT i.id, i.title, i.severity, MAX(p.sent_at) AS last FROM issues i JOIN petitions p ON p.issue_id=i.id WHERE p.state='sent' AND i.status='petition_sent' GROUP BY i.id").all<{ id: number; title: string; severity: number; last: string }>()).results;
    const overdue = filed.map((o) => ({ id: o.id, title: o.title, sla: slaDays(o.severity), waiting: Math.floor((now.getTime() - new Date(o.last).getTime()) / 86_400_000) }))
      .filter((o) => o.waiting >= o.sla);
    const legal = (await env.DB.prepare("SELECT DISTINCT i.id, i.title FROM issues i JOIN events e ON e.issue_id=i.id WHERE e.kind='ready_for_legal' AND i.status!='resolved'").all<{ id: number; title: string }>()).results;
    const unsure = (await env.DB.prepare("SELECT * FROM issues WHERE confidence < ? AND status!='resolved' ORDER BY id DESC LIMIT 50").bind(MIN_CONFIDENCE).all<IssueRow>()).results;
    const resp = page(adminPage(overdue, legal, unsure));
    resp.headers.append("set-cookie", `admin_token=${env.ADMIN_TOKEN}; HttpOnly; Secure; SameSite=Strict; Path=/admin`);
    return resp;
  }

  return text("Not found", 404);
}

export default {
  async fetch(req: Request, env: Env): Promise<Response> {
    try {
      return secure(await handle(req, env));
    } catch (e) {
      console.error(e);
      return secure(text("Something went wrong. Please try again.", 500));
    }
  },
  async scheduled(_event: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(runEscalation(env).then((a) => a.forEach((line) => console.log(line))));
  },
};
