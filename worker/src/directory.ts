import data from "./data.generated.json";
import type { Channel, Level, Party } from "./types";

export const LEVEL_ORDER: Level[] = ["ward", "corporator", "department", "regulator", "executive", "legal"];

type Row = Record<string, string>;
export interface Directory {
  authorities: Row[];
  wards: Row[];
  corporators: Row[];
  channels: Row[];
}
export const DEFAULT_DIRECTORY = data as Directory;

export function findWard(area: string, wards: Row[] = DEFAULT_DIRECTORY.wards): Row | undefined {
  const needle = area.trim().toLowerCase();
  if (!needle) return undefined;
  return wards.find((w) =>
    w.areas.split("|").some((a) => a && (a.toLowerCase().includes(needle) || needle.includes(a.toLowerCase()))),
  );
}

function channelsFor(authorityId: string, dir: Directory): Channel[] {
  return dir.channels
    .filter((c) => c.authority_id === authorityId)
    .map((c) => ({
      type: c.type, label: c.label, value: c.value, note: c.note, source_url: c.source_url,
      accepts_photo: c.accepts_photo === "true", verified: c.verified === "true",
    }));
}

/** Who is responsible for an issue, closest to the problem first. */
export function buildChain(area: string, category: string, dir: Directory = DEFAULT_DIRECTORY):
  { wardOffice: string | null; chain: Party[] } {
  const ward = findWard(area, dir.wards);
  const chain: Party[] = [];
  if (ward) {
    chain.push({
      level: "ward", name: `Ward Office: ${ward.ward_name}`,
      title: "Assistant Municipal Commissioner / Ward Officer", department: "PMC",
      email: ward.ward_officer_email, verified: ward.verified === "true",
      source_url: ward.corporators_source, channels: [],
    });
    for (const c of dir.corporators.filter((c) => c.ward_office === ward.ward_office)) {
      chain.push({
        level: "corporator", name: c.name, title: `Corporator, Prabhag ${c.prabhag}`, department: c.party,
        email: c.email, verified: c.verified === "true", source_url: c.source_url, channels: [],
      });
    }
  }
  for (const a of dir.authorities) {
    const topics = a.topics.split("|");
    const applies = topics.includes(category) || ((a.level === "executive" || a.level === "legal") && topics.includes("all"));
    if (!applies) continue;
    chain.push({
      id: a.id, level: a.level as Level, name: a.name, title: a.title, department: a.department,
      email: a.email, verified: a.verified === "true", source_url: a.source_url, channels: channelsFor(a.id, dir),
    });
  }
  chain.sort((x, y) => LEVEL_ORDER.indexOf(x.level) - LEVEL_ORDER.indexOf(y.level)); // stable
  return { wardOffice: ward ? ward.ward_office : null, chain };
}

/** Escalation stages: consecutive parties at the same level form one stage. */
export function groupByStage(chain: Party[]): Party[][] {
  const stages: Party[][] = [];
  for (const p of chain) {
    const last = stages[stages.length - 1];
    if (last && last[0].level === p.level) last.push(p);
    else stages.push([p]);
  }
  return stages;
}
