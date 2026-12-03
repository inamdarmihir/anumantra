import type { Party } from "./types";
import { groupByStage } from "./directory";

/** Days to wait for an action-taken reply before escalating, by severity (5 = health emergency). */
export const SLA_DAYS: Record<number, number> = { 5: 2, 4: 5, 3: 10, 2: 15, 1: 21 };

/** Levels filed with a tribunal rather than emailed: a human always handles these. */
export const MANUAL_LEVELS = new Set(["legal"]);

/** From this severity up, regulator and executive offices are copied from the first petition. */
const EARLY_CC_SEVERITY = 4;
const EARLY_CC_LEVELS = new Set(["regulator", "executive"]);

export function slaDays(severity: number | null | undefined): number {
  return SLA_DAYS[severity ?? 3] ?? SLA_DAYS[3];
}

/** Unique, verified addresses only: never email a contact nobody has confirmed. */
export function verifiedEmails(parties: Party[]): string[] {
  return [...new Set(parties.filter((p) => p.email && p.verified).map((p) => p.email))];
}

const key = (p: Party) => `${p.level}|${p.name}`;

/** To = this stage. CC = every earlier stage, plus regulator/executive for severe issues. */
export function recipients(chain: Party[], severity: number, stage: number): { to: Party[]; cc: Party[] } {
  const stages = groupByStage(chain);
  const to = stages[stage] ?? [];
  const cc = stages.slice(0, stage).flat();
  if (severity >= EARLY_CC_SEVERITY) {
    const seen = new Set([...to, ...cc].map(key));
    for (const p of chain) {
      if (EARLY_CC_LEVELS.has(p.level) && !seen.has(key(p))) cc.push(p);
    }
  }
  return { to, cc };
}

export function daysBetween(fromIso: string, now: Date): number {
  return Math.floor((now.getTime() - new Date(fromIso).getTime()) / 86_400_000);
}

export function isDue(lastSentIso: string | null, severity: number, now: Date): boolean {
  return lastSentIso !== null && daysBetween(lastSentIso, now) >= slaDays(severity);
}

export type NextStep = { kind: "draft"; stage: number; level: string } | { kind: "legal" };

/** What follows the current stage. Never auto-proceeds into a manual (legal) level. */
export function nextStep(chain: Party[], currentStage: number): NextStep {
  const stages = groupByStage(chain);
  const next = currentStage + 1;
  if (next >= stages.length || MANUAL_LEVELS.has(stages[next][0].level)) return { kind: "legal" };
  return { kind: "draft", stage: next, level: stages[next][0].level };
}
