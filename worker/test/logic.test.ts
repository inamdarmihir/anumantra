import { describe, expect, it } from "vitest";
import { keywordTriage, parseJson, templateDraft } from "../src/ai";
import { buildChain, groupByStage, type Directory } from "../src/directory";
import { daysBetween, isDue, nextStep, recipients, slaDays, verifiedEmails } from "../src/escalation";
import { esc, html, raw } from "../src/html";
import { composeLinks } from "../src/pages";
import { stripJpeg } from "../src/photos";
import { safeEqual } from "../src/index";
import type { Party } from "../src/types";

const party = (level: Party["level"], name: string, email = "", verified = true): Party =>
  ({ level, name, title: name, department: "", email, verified, source_url: "", channels: [] });

const chain: Party[] = [
  party("ward", "Ward"), party("department", "SWM", "swm@x.gov"),
  party("regulator", "MPCB", "ro@x.gov"), party("executive", "Commissioner", "comm@x.gov"), party("legal", "NGT", "ngt@x.gov"),
];

describe("directory", () => {
  it("maps Kharadi to a ward and orders the chain closest-first, ending at the tribunal", () => {
    const { wardOffice, chain: c } = buildChain("Kharadi", "air");
    expect(wardOffice).toBe("Nagar Road-Wadgaon Sheri");
    expect(c[0].level).toBe("ward");
    expect(c.at(-1)!.level).toBe("legal");
  });
  it("routes a footpath complaint to Roads, not Electrical", () => {
    const names = buildChain("Kothrud", "footpath").chain.map((p) => p.name).join("|");
    expect(names).toContain("Road / Projects");
    expect(names).not.toContain("Electrical");
  });
  it("attaches the PMC CARE channels", () => {
    const care = buildChain("Baner", "waste").chain.find((p) => p.id === "pmc-care")!;
    expect(new Set(care.channels.map((c) => c.type))).toEqual(new Set(["portal", "phone", "whatsapp", "email"]));
  });
  it("returns no ward for an empty or unknown area", () => {
    expect(buildChain("", "air").wardOffice).toBeNull();
    expect(buildChain("Atlantis", "air").wardOffice).toBeNull();
  });
  it("includes corporators between ward and department when present", () => {
    const dir: Directory = {
      authorities: [], channels: [],
      wards: [{ ward_office: "W", ward_name: "W", areas: "Baner", ward_officer_email: "", corporators_source: "", verified: "false" }],
      corporators: [{ ward_office: "W", prabhag: "9", name: "A. Corp", party: "X", email: "c@x.gov", source_url: "", verified: "true" }],
    };
    expect(buildChain("Baner", "air", dir).chain.map((p) => p.level)).toEqual(["ward", "corporator"]);
  });
  it("groups consecutive parties of one level into a stage", () => {
    expect(groupByStage([party("ward", "a"), party("corporator", "b"), party("corporator", "c")]).map((s) => s.length)).toEqual([1, 2]);
  });
});

describe("escalation", () => {
  it("uses shorter deadlines for more severe issues", () => {
    expect([5, 4, 3, 2, 1].map(slaDays)).toEqual([2, 5, 10, 15, 21]);
    expect(slaDays(undefined)).toBe(10);
  });
  it("is due exactly at the deadline, not before", () => {
    const now = new Date("2026-12-10T12:00:00Z");
    expect(isDue("2026-12-01T12:00:00Z", 3, now)).toBe(false); // 9 days of 10
    expect(isDue("2026-11-30T12:00:00Z", 3, now)).toBe(true); // 10 days
    expect(isDue(null, 5, now)).toBe(false);
    expect(daysBetween("2026-12-09T13:00:00Z", now)).toBe(0);
  });
  it("copies every earlier stage on an escalation", () => {
    const { to, cc } = recipients(chain, 3, 2);
    expect(to.map((p) => p.name)).toEqual(["MPCB"]);
    expect(cc.map((p) => p.name)).toEqual(["Ward", "SWM"]);
  });
  it("copies regulator and commissioner from the start for severe issues, without duplicates", () => {
    expect(recipients(chain, 5, 0).cc.map((p) => p.name)).toEqual(["MPCB", "Commissioner"]);
    expect(recipients(chain, 3, 0).cc).toEqual([]);
    const names = recipients(chain, 5, 2).cc.map((p) => p.name);
    expect(names.filter((n) => n === "MPCB")).toEqual([]); // MPCB is the "to" at stage 2
    expect(new Set(names).size).toBe(names.length);
  });
  it("never emails unverified or missing addresses", () => {
    expect(verifiedEmails([party("ward", "a", "a@x"), party("ward", "b", "b@x", false), party("ward", "c", ""), party("ward", "d", "a@x")])).toEqual(["a@x"]);
  });
  it("stops before the legal level instead of auto-escalating into it", () => {
    expect(nextStep(chain, 0)).toEqual({ kind: "draft", stage: 1, level: "department" });
    expect(nextStep(chain, 3)).toEqual({ kind: "legal" });
    expect(nextStep(chain, 4)).toEqual({ kind: "legal" });
  });
});

function jpegWith(...segments: number[][]): Uint8Array {
  const seg = (marker: number, payload: number[]) => [0xff, marker, (payload.length + 2) >> 8, (payload.length + 2) & 0xff, ...payload];
  const bytes = [0xff, 0xd8, ...segments.flatMap((s) => seg(s[0], s.slice(1))), ...seg(0xda, [1, 2]), 9, 9, 9, 0xff, 0xd9];
  return new Uint8Array(bytes);
}
const GPS = [...new TextEncoder().encode("Exif\0\0GPSLatitude")];

describe("stripJpeg", () => {
  it("removes EXIF/GPS, IPTC and comments but keeps image data", () => {
    const out = stripJpeg(jpegWith([0xe1, ...GPS], [0xed, 1, 2], [0xfe, 3], [0xe0, 7, 7], [0xdb, 5, 5]))!;
    const s = [...out].join(",");
    expect(new TextDecoder().decode(out)).not.toContain("GPSLatitude");
    expect(out.length).toBeLessThan(jpegWith([0xe1, ...GPS], [0xed, 1, 2], [0xfe, 3], [0xe0, 7, 7], [0xdb, 5, 5]).length);
    expect(s).toContain("255,224"); // APP0 kept
    expect(s).toContain("255,219"); // quantisation table kept
    expect([...out.slice(-5)]).toEqual([9, 9, 9, 0xff, 0xd9]); // scan data intact
  });
  it("rejects non-JPEG and truncated input", () => {
    expect(stripJpeg(new TextEncoder().encode("not an image"))).toBeNull();
    expect(stripJpeg(new Uint8Array([0xff, 0xd8, 0xff, 0xe1, 0xff, 0xff]))).toBeNull();
    expect(stripJpeg(new Uint8Array([]))).toBeNull();
  });
});

describe("html + links", () => {
  it("escapes interpolated values and leaves raw() alone", () => {
    expect(html`<p>${'<script>alert("x")</script>'}</p>`.s).toBe("<p>&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;</p>");
    expect(html`<b>${raw("<i>ok</i>")}</b>`.s).toBe("<b><i>ok</i></b>");
    expect(html`${["a<", "b"]}`.s).toBe("a&lt;b");
    expect(esc(`'&"`)).toBe("&#39;&amp;&quot;");
  });
  it("builds compose links that carry the whole petition", () => {
    const l = composeLinks({ to: ["a@x.gov"], cc: ["b@x.gov", "c@x.gov"], subject: "Hi & bye", body: "Line1\nLine2" });
    expect(l.mailto).toBe("mailto:a%40x.gov?cc=b%40x.gov,c%40x.gov&subject=Hi%20%26%20bye&body=Line1%0ALine2");
    expect(l.gmail).toContain("to=a%40x.gov&cc=b%40x.gov%2Cc%40x.gov&su=Hi%20%26%20bye");
  });
  it("compares secrets in constant time and correctly", () => {
    expect(safeEqual("abc", "abc")).toBe(true);
    expect(safeEqual("abc", "abd")).toBe(false);
    expect(safeEqual("abc", "abcd")).toBe(false);
  });
});

describe("ai helpers", () => {
  it("parses JSON wrapped in prose or code fences", () => {
    expect(parseJson('Sure!\n```json\n{"a":1}\n```')).toEqual({ a: 1 });
    expect(() => parseJson("no json here")).toThrow();
  });
  it("falls back to keyword triage with low confidence so a human checks it", () => {
    const t = keywordTriage("Footpath slabs broken near school");
    expect(t.category).toBe("footpath");
    expect(t.confidence).toBeLessThan(0.6);
  });
  it("drafts a follow-up that cites earlier petitions and the cc list", () => {
    const d = templateDraft({ title: "T", description: "d", area: "Baner", category: "waste", severity: 5, summary: "s" },
      [party("regulator", "MPCB")], [party("ward", "Ward")], [{ sent_at: "2026-12-01T00:00:00Z", to: "swm@x.gov" }], 2);
    expect(d.body).toContain("Copied to: Ward (Ward)");
    expect(d.body).toContain("2026-12-01 to swm@x.gov");
    expect(d.body).toContain("within 2 days");
  });
});
