/** Tiny HTML templating: every interpolated value is escaped unless wrapped in raw(). */
export class Raw {
  constructor(readonly s: string) {}
}
export const raw = (s: string) => new Raw(s);

export function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

function render(v: unknown): string {
  if (v instanceof Raw) return v.s;
  if (Array.isArray(v)) return v.map(render).join("");
  if (v === null || v === undefined || v === false) return "";
  return esc(String(v));
}

export function html(strings: TemplateStringsArray, ...vals: unknown[]): Raw {
  let out = strings[0];
  vals.forEach((v, i) => { out += render(v) + strings[i + 1]; });
  return new Raw(out);
}

export function layout(title: string, body: Raw): string {
  return html`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title} · Anumantra · Pune Environmental Accountability</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:0 auto;padding:1rem;color:#1a1a1a}
nav{display:flex;gap:1rem;align-items:baseline;border-bottom:2px solid #2d6a4f;margin-bottom:1rem}
nav a{color:#2d6a4f;text-decoration:none;font-weight:600}nav .brand{font-size:1.3rem;margin-right:auto}
.card{border:1px solid #ddd;border-radius:8px;padding:.8rem 1rem;margin:.6rem 0}
.tag{display:inline-block;background:#e9f5ee;color:#1b4332;border-radius:99px;padding:0 .6rem;font-size:.8rem}
.warn{background:#fff3cd;padding:.2rem .5rem;border-radius:4px;font-size:.85rem}
input,textarea,select,button{font:inherit;padding:.4rem;margin:.2rem 0;width:100%;box-sizing:border-box}
button,.btn{width:auto;background:#2d6a4f;color:#fff;border:0;border-radius:6px;padding:.5rem 1rem;cursor:pointer;text-decoration:none;display:inline-block}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #eee;padding:.3rem;text-align:left}
pre{white-space:pre-wrap;background:#f6f6f6;padding:.6rem;border-radius:6px}
.meta{color:#666;font-size:.85rem}.hp{position:absolute;left:-9999px}
</style></head><body>
<nav><a class="brand" href="/">अनुमंत्र · Anumantra</a><a href="/">Tracker</a><a href="/report">Report an issue</a></nav>
${body}
<p class="meta">Contacts marked "unverified" come from a draft directory and must be confirmed before use. We never collect or publish your email address.</p>
</body></html>`.s;
}
