import { CATEGORIES, MIN_CONFIDENCE } from "./ai";
import { esc, html, layout, raw, type Raw } from "./html";
import { groupByStage } from "./directory";
import { slaDays } from "./escalation";
import type { Channel, EventRow, IssueRow, Party, PetitionRow } from "./types";

const day = (iso: string) => iso.slice(0, 10);

export function composeLinks(p: { to: string[]; cc: string[]; subject: string; body: string }) {
  const enc = encodeURIComponent;
  const mailto = `mailto:${p.to.map(enc).join(",")}?cc=${p.cc.map(enc).join(",")}&subject=${enc(p.subject)}&body=${enc(p.body)}`;
  const gmail = `https://mail.google.com/mail/?view=cm&fs=1&to=${enc(p.to.join(","))}&cc=${enc(p.cc.join(","))}&su=${enc(p.subject)}&body=${enc(p.body)}`;
  return { mailto, gmail };
}

const isHttps = (u: string) => /^https:\/\//i.test(u);

function channelHtml(c: Channel, issue: IssueRow): Raw {
  const icon: Record<string, string> = { portal: "🌐", phone: "📞", whatsapp: "💬", email: "✉️" };
  let value: Raw;
  if (c.type === "portal" && isHttps(c.value)) value = html`<a href="${c.value}" rel="noopener">${c.value}</a>`;
  else if (c.type === "whatsapp" && c.verified && /^\d+$/.test(c.value)) {
    const text = `${issue.title} - ${issue.area}, Pune. ${issue.summary}`;
    value = html`<a href="https://wa.me/${c.value}?text=${encodeURIComponent(text)}" rel="noopener">open chat with details prefilled</a>`;
  } else value = html`${c.value}`;
  return html`<div class="meta">${icon[c.type] ?? "•"} ${c.label}: ${value}
${c.verified ? "" : raw('<span class="warn">unverified</span>')}
${c.accepts_photo ? "" : "(no photo upload)"} ${c.note ? `· ${c.note}` : ""}</div>`;
}

export function chainHtml(issue: IssueRow, chain: Party[]): Raw {
  if (!chain.length) return html`<p>No ward match for this area yet; add it to data/wards.csv.</p>`;
  return html`${chain.map((p) => html`<div class="card"><b>${p.name}</b> — ${p.title} <span class="tag">${p.level}</span>
${p.verified ? "" : raw('<span class="warn">contact unverified</span>')}
${p.source_url && isHttps(p.source_url) ? html`<div class="meta"><a href="${p.source_url}" rel="noopener">source</a></div>` : ""}
${p.channels.map((c) => channelHtml(c, issue))}</div>`)}`;
}

const tags = (i: IssueRow) => html`<span class="tag">${i.category}</span> <span class="tag">severity ${i.severity}/5</span>
<span class="tag">${i.status.replace(/_/g, " ")}</span>`;

const photo = (i: IssueRow) => i.photo_key
  ? html`<p><img src="/photo/${i.photo_key}" alt="Photo evidence" style="max-width:100%;border-radius:8px"></p>` : "";

export function homePage(issues: (IssueRow & { first_sent: string | null })[], category: string, area: string, now: Date): string {
  return layout("Tracker", html`<h1>Pune environmental issues, in public</h1>
<p>Every petition, who it was sent to, and how long they've been silent.</p>
<form method="get" style="display:flex;gap:.5rem"><select name="category"><option value="">All categories</option>
${CATEGORIES.map((c) => html`<option ${c === category ? "selected" : ""}>${c}</option>`)}</select>
<input name="area" placeholder="Area (e.g. Baner)" value="${area}"><button>Filter</button></form>
${issues.length ? issues.map((i) => html`<div class="card"><a href="/issue/${i.id}"><b>${i.title}</b></a> ${tags(i)}
<div class="meta">${i.area}${i.first_sent ? ` · awaiting reply ${Math.floor((now.getTime() - new Date(i.first_sent).getTime()) / 86_400_000)} days` : ""}</div></div>`)
  : html`<p>No issues yet. <a href="/report">Report the first.</a></p>`}`);
}

export function reportPage(error = ""): string {
  return layout("Report an issue", html`<h1>Report an environmental issue</h1>
${error ? html`<p class="warn">${error}</p>` : ""}
<form method="post" action="/report" enctype="multipart/form-data">
<label>Title<input name="title" required maxlength="120" placeholder="Garbage burning near Baner lake"></label>
<label>What is happening? (when, where exactly, how long)<textarea name="description" rows="5" required maxlength="4000"></textarea></label>
<label>Area / locality<input name="area" required maxlength="80" placeholder="Baner"></label>
<label>Photo (optional). Location data is removed before upload<input id="photo" name="photo" type="file" accept="image/*" capture="environment"></label>
<label>Your name<input name="reporter_name" required maxlength="80"></label>
<label><input type="checkbox" name="show_name" value="1" style="width:auto"> Show my name publicly</label>
<input class="hp" name="website" tabindex="-1" autocomplete="off" aria-hidden="true">
<button>Submit</button></form>
<p class="meta">We don't ask for your email. After submitting you get a private link: open it to send the petition from your own email account.</p>
<script src="/report.js"></script>`);
}

export function issuePage(issue: IssueRow, chain: Party[], events: EventRow[], sent: PetitionRow[]): string {
  const who = issue.show_name ? issue.reporter_name : "A Pune resident";
  return layout(issue.title, html`<h1>${issue.title}</h1>${tags(issue)}
<p class="meta">${issue.area}${issue.ward_office ? ` · Ward office: ${issue.ward_office}` : ""} · reported by ${who} on ${day(issue.created_at)}</p>
<p>${issue.description}</p>${photo(issue)}
<h2>Who is accountable</h2>${chainHtml(issue, chain)}
${sent.length ? html`<h2>Petitions filed</h2>${sent.map((s) => html`<div class="card"><div class="meta">${day(s.sent_at!)} → ${(JSON.parse(s.to_json) as string[]).join(", ") || "filed via portal/phone"}</div>
<b>${s.subject}</b><pre>${s.body}</pre></div>`)}` : ""}
<h2>Timeline</h2><table>${events.map((e) => html`<tr><td>${day(e.at)}</td><td>${e.kind}</td><td>${e.note}</td></tr>`)}</table>`);
}

export function managePage(issue: IssueRow, chain: Party[], drafts: PetitionRow[], sent: PetitionRow[], token: string, justFiled: boolean): string {
  const stages = groupByStage(chain);
  const sla = slaDays(issue.severity);
  return layout(`Manage: ${issue.title}`, html`<h1>Your report: ${issue.title}</h1>${tags(issue)}
<p class="warn"><b>Bookmark this page.</b> This private link is the only way to manage your report. We don't store your email, so we can't send it to you.</p>
${justFiled ? html`<p>Report filed. Next: send the petition below from your own email account (or use the portals listed). The public deadline of <b>${sla} days</b> starts when you press "I've sent it".</p>` : ""}
${drafts.map((d) => {
    const to = JSON.parse(d.to_json) as string[]; const cc = JSON.parse(d.cc_json) as string[];
    const links = composeLinks({ to, cc, subject: d.subject, body: d.body });
    const parties = stages[d.stage] ?? [];
    return html`<div class="card"><h2>Ready to send: ${parties[0]?.title ?? "next"} level</h2>
${to.length ? html`<p>To: ${to.join(", ")}<br><span class="meta">cc: ${cc.join(", ") || "none"}</span></p>
<p><a class="btn" href="${links.gmail}" target="_blank" rel="noopener">Open in Gmail</a>
<a class="btn" href="${links.mailto}">Open in my mail app</a></p>`
      : html`<p class="warn">No verified email for this office yet. File through one of these channels instead:</p>${parties.map((p) => p.channels.map((c) => channelHtml(c, issue)))}`}
<label>Subject<input readonly value="${d.subject}"></label>
<label>Petition text (copy if your mail app doesn't open)<textarea readonly rows="12">${d.body}</textarea></label>
<form method="post" action="/manage/${issue.id}/sent"><input type="hidden" name="t" value="${token}">
<input type="hidden" name="petition_id" value="${d.id}"><button>I've sent it / filed it</button></form></div>`;
  })}
${sent.length ? html`<h2>Filed</h2>${sent.map((s) => html`<div class="card"><div class="meta">${day(s.sent_at!)} · ${s.subject}</div></div>`)}` : ""}
${issue.status !== "resolved" ? html`<form method="post" action="/manage/${issue.id}/resolved"><input type="hidden" name="t" value="${token}">
<button>The problem is actually fixed</button></form>` : html`<p>Marked resolved.</p>`}
<p><a href="/issue/${issue.id}">Public page</a></p>`);
}

export function adminPage(overdue: { id: number; title: string; waiting: number; sla: number }[],
  legal: { id: number; title: string }[], unsure: IssueRow[]): string {
  return layout("Admin", html`<h1>Needs attention</h1>
<h2>Past their deadline</h2>${overdue.length ? overdue.map((o) => html`<div class="card"><a href="/issue/${o.id}">#${o.id} ${o.title}</a>
<span class="meta">waiting ${o.waiting}d, deadline ${o.sla}d</span></div>`) : html`<p>None.</p>`}
<h2>Ready for legal review</h2>${legal.length ? legal.map((o) => html`<div class="card"><a href="/issue/${o.id}">#${o.id} ${o.title}</a></div>`) : html`<p>None.</p>`}
<h2>AI unsure of category (below ${MIN_CONFIDENCE})</h2>${unsure.length ? unsure.map((o) => html`<div class="card"><a href="/issue/${o.id}">#${o.id} ${o.title}</a>
<span class="tag">${o.category}</span></div>`) : html`<p>None.</p>`}`);
}

export const REPORT_JS = `// Re-encode the chosen photo as JPEG in the browser. This strips EXIF/GPS before anything is uploaded.
const input = document.getElementById("photo");
input?.addEventListener("change", async () => {
  const file = input.files?.[0];
  if (!file) return;
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.85));
    const dt = new DataTransfer();
    dt.items.add(new File([blob], "photo.jpg", { type: "image/jpeg" }));
    input.files = dt.files;
  } catch (e) { input.value = ""; alert("Could not read that photo. Please try another."); }
});
document.querySelector("form")?.addEventListener("submit", (e) => { e.target.querySelector("button").disabled = true; });
`;

export { esc };
