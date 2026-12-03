/**
 * Strip metadata from a JPEG without decoding it (cheap enough for the free plan's 10 ms CPU limit).
 * Drops APP1 (EXIF with GPS, XMP), APP13 (IPTC) and comment segments. Returns null if not a valid JPEG.
 */
export function stripJpeg(bytes: Uint8Array): Uint8Array | null {
  if (bytes.length < 4 || bytes[0] !== 0xff || bytes[1] !== 0xd8) return null;
  const chunks: Uint8Array[] = [bytes.subarray(0, 2)];
  let p = 2;
  while (p < bytes.length) {
    if (bytes[p] !== 0xff) return null;
    while (bytes[p] === 0xff) p++; // fill bytes
    const marker = bytes[p];
    const markerStart = p - 1;
    p++;
    if (marker === 0xd9) { chunks.push(bytes.subarray(markerStart, p)); break; }
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) { chunks.push(bytes.subarray(markerStart, p)); continue; }
    if (p + 2 > bytes.length) return null;
    const len = (bytes[p] << 8) | bytes[p + 1];
    const end = p + len;
    if (len < 2 || end > bytes.length) return null;
    if (marker === 0xda) { chunks.push(bytes.subarray(markerStart)); break; } // image data runs to the end
    if (marker !== 0xe1 && marker !== 0xed && marker !== 0xfe) chunks.push(bytes.subarray(markerStart, end));
    p = end;
  }
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Uint8Array(total);
  let o = 0;
  for (const c of chunks) { out.set(c, o); o += c.length; }
  return out;
}
