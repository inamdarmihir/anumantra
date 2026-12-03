export interface Env {
  DB: D1Database;
  PHOTOS: R2Bucket;
  AI?: { run(model: string, input: unknown): Promise<unknown> };
  ADMIN_TOKEN?: string;
  AI_TEXT_MODEL?: string;
}

export type Level = "ward" | "corporator" | "department" | "regulator" | "executive" | "legal";

export interface Channel {
  type: string;
  label: string;
  value: string;
  accepts_photo: boolean;
  verified: boolean;
  source_url: string;
  note: string;
}

export interface Party {
  id?: string;
  level: Level;
  name: string;
  title: string;
  department: string;
  email: string;
  verified: boolean;
  source_url: string;
  channels: Channel[];
}

export interface IssueRow {
  id: number;
  created_at: string;
  title: string;
  description: string;
  area: string;
  photo_key: string | null;
  reporter_name: string;
  show_name: number;
  manage_token_hash: string;
  category: string;
  severity: number;
  confidence: number;
  summary: string;
  ward_office: string | null;
  chain_json: string;
  status: string;
  stage: number;
}

export interface PetitionRow {
  id: number;
  issue_id: number;
  stage: number;
  to_json: string;
  cc_json: string;
  subject: string;
  body: string;
  state: string;
  sent_at: string | null;
}

export interface EventRow {
  id: number;
  issue_id: number;
  at: string;
  kind: string;
  note: string;
}
