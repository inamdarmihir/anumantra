import { draftPetition, type Prior } from "./ai";
import { groupByStage } from "./directory";
import { isDue, nextStep, recipients, slaDays, verifiedEmails } from "./escalation";
import type { Env, EventRow, IssueRow, Party, PetitionRow } from "./types";

export const nowIso = () => new Date().toISOString();
export const chainOf = (i: IssueRow): Party[] => JSON.parse(i.chain_json);

export async function logEvent(env: Env, issueId: number, kind: string, note: string, at = nowIso()) {
  await env.DB.prepare("INSERT INTO events (issue_id, at, kind, note) VALUES (?,?,?,?)").bind(issueId, at, kind, note).run();
}

/** Create a draft petition for a stage. Recipients are verified emails only; the rest go via portals/phone. */
export async function makeDraft(env: Env, issue: IssueRow, stage: number): Promise<number> {
  const chain = chainOf(issue);
  const { to, cc } = recipients(chain, issue.severity, stage);
  const priorRows = await env.DB.prepare(
    "SELECT sent_at, to_json FROM petitions WHERE issue_id=? AND state='sent' ORDER BY id").bind(issue.id).all<PetitionRow>();
  const prior: Prior[] = priorRows.results.map((r) => ({ sent_at: r.sent_at!, to: (JSON.parse(r.to_json) as string[]).join(", ") }));
  const text = await draftPetition(env, issue, to, cc, prior, slaDays(issue.severity));
  const res = await env.DB.prepare(
    "INSERT INTO petitions (issue_id, stage, to_json, cc_json, subject, body) VALUES (?,?,?,?,?,?)")
    .bind(issue.id, stage, JSON.stringify(verifiedEmails(to)), JSON.stringify(verifiedEmails(cc)), text.subject, text.body).run();
  await logEvent(env, issue.id, "drafted", `Petition drafted for ${to[0]?.title ?? "next"} level, ${cc.length} other offices copied`);
  return res.meta.last_row_id as number;
}

export async function getIssue(env: Env, id: number): Promise<IssueRow | null> {
  return env.DB.prepare("SELECT * FROM issues WHERE id=?").bind(id).first<IssueRow>();
}

export async function eventsOf(env: Env, id: number): Promise<EventRow[]> {
  return (await env.DB.prepare("SELECT * FROM events WHERE issue_id=? ORDER BY id").bind(id).all<EventRow>()).results;
}

export async function petitionsOf(env: Env, id: number, state?: string): Promise<PetitionRow[]> {
  const q = state ? "SELECT * FROM petitions WHERE issue_id=? AND state=? ORDER BY id" : "SELECT * FROM petitions WHERE issue_id=? ORDER BY id";
  const stmt = env.DB.prepare(q);
  return (await (state ? stmt.bind(id, state) : stmt.bind(id)).all<PetitionRow>()).results;
}

/** The citizen confirms they filed/sent a petition: this starts the public deadline clock. */
export async function markSent(env: Env, issue: IssueRow, petitionId: number, now = nowIso()): Promise<boolean> {
  const p = await env.DB.prepare("SELECT * FROM petitions WHERE id=? AND issue_id=? AND state='draft'").bind(petitionId, issue.id).first<PetitionRow>();
  if (!p) return false;
  await env.DB.prepare("UPDATE petitions SET state='sent', sent_at=? WHERE id=?").bind(now, petitionId).run();
  await env.DB.prepare("UPDATE issues SET status='petition_sent', stage=? WHERE id=?").bind(p.stage, issue.id).run();
  const stage = groupByStage(chainOf(issue))[p.stage]?.[0];
  await logEvent(env, issue.id, "sent", `Citizen filed petition with ${stage?.title ?? "authority"} level`, now);
  return true;
}

/**
 * Hourly job: for every filed, unresolved issue whose deadline has passed, prepare the next level's petition
 * (or flag it for legal review). Idempotent. Returns a log of what it did.
 */
export async function runEscalation(env: Env, now = new Date()): Promise<string[]> {
  const actions: string[] = [];
  const issues = (await env.DB.prepare("SELECT * FROM issues WHERE status='petition_sent'").all<IssueRow>()).results;
  for (const issue of issues) {
    const pending = await env.DB.prepare("SELECT 1 AS x FROM petitions WHERE issue_id=? AND state='draft'").bind(issue.id).first();
    if (pending) continue;
    const last = await env.DB.prepare("SELECT MAX(sent_at) AS t FROM petitions WHERE issue_id=? AND state='sent'").bind(issue.id).first<{ t: string | null }>();
    if (!isDue(last?.t ?? null, issue.severity, now)) continue;
    const step = nextStep(chainOf(issue), issue.stage);
    if (step.kind === "legal") {
      const done = await env.DB.prepare("SELECT 1 AS x FROM events WHERE issue_id=? AND kind='ready_for_legal'").bind(issue.id).first();
      if (!done) {
        await logEvent(env, issue.id, "ready_for_legal", "All departments exhausted; needs a human to prepare a tribunal/legal step", now.toISOString());
        actions.push(`#${issue.id}: ready for legal review`);
      }
      continue;
    }
    await makeDraft(env, issue, step.stage);
    await logEvent(env, issue.id, "escalated", `No resolution after ${slaDays(issue.severity)} days; next-level petition prepared for ${step.level}`, now.toISOString());
    actions.push(`#${issue.id}: escalation prepared for ${step.level}`);
  }
  return actions;
}
