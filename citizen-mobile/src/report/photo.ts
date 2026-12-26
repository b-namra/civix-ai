/**
 * Remove hidden metadata (GPS position, camera, time, thumbnails, comments)
 * from a photo's bytes before it leaves the phone.
 *
 * The report carries its own GPS fix from the device, with the citizen's
 * consent. A photo's EXIF location is a second, hidden copy, and may be the
 * position of the camera roll rather than of the problem. It is never sent.
 *
 * Only JPEG and PNG are accepted. Anything else (HEIC, WebP, video) is refused
 * rather than uploaded with metadata nobody checked.
 */

export type CleanPhoto = { bytes: Uint8Array; mimeType: "image/jpeg" | "image/png" };

export class UnsupportedImageError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnsupportedImageError";
  }
}

export function sanitizeImage(bytes: Uint8Array): CleanPhoto {
  if (bytes[0] === 0xff && bytes[1] === 0xd8) return { bytes: cleanJpeg(bytes), mimeType: "image/jpeg" };
  if (PNG_SIGNATURE.every((value, index) => bytes[index] === value))
    return { bytes: cleanPng(bytes), mimeType: "image/png" };
  throw new UnsupportedImageError("Only JPEG and PNG photos are supported");
}

// ---------------------------------------------------------------- JPEG

const SOI = 0xd8;
const SOS = 0xda;
const EOI = 0xd9;
const APP0 = 0xe0;
const APP1 = 0xe1;
const APP2 = 0xe2;
const APP14 = 0xee;
const ICC = [..."ICC_PROFILE\0"].map((c) => c.charCodeAt(0));
const EXIF = [..."Exif\0\0"].map((c) => c.charCodeAt(0));

/** Does the segment payload start with these bytes? */
function startsWith(bytes: Uint8Array, at: number, prefix: number[]): boolean {
  return prefix.every((value, index) => bytes[at + index] === value);
}

function cleanJpeg(bytes: Uint8Array): Uint8Array {
  const kept: Uint8Array[] = [];
  let orientation = 1;
  let position = 2;
  let tail: Uint8Array | undefined;
  while (position < bytes.length) {
    if (bytes[position] !== 0xff) throw new UnsupportedImageError("Damaged JPEG");
    const marker = bytes[position + 1];
    if (marker === 0xff) {
      position += 1; // fill byte
      continue;
    }
    if (marker === undefined) throw new UnsupportedImageError("Damaged JPEG");
    if (marker === EOI) break;
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) {
      kept.push(bytes.subarray(position, position + 2));
      position += 2;
      continue;
    }
    const length = ((bytes[position + 2] ?? 0) << 8) | (bytes[position + 3] ?? 0);
    const end = position + 2 + length;
    if (length < 2 || end > bytes.length) throw new UnsupportedImageError("Damaged JPEG");
    if (marker === SOS) {
      // Everything from the scan header to the end is image data.
      tail = bytes.subarray(position);
      break;
    }
    const segment = bytes.subarray(position, end);
    if (marker === APP1 && startsWith(bytes, position + 4, EXIF))
      orientation = readOrientation(bytes, position + 10, end);
    if (isKept(marker, bytes, position + 4)) kept.push(segment);
    position = end;
  }
  if (!tail) throw new UnsupportedImageError("Damaged JPEG");

  const parts: Uint8Array[] = [Uint8Array.of(0xff, SOI)];
  // JFIF must stay first; the orientation (if any) follows it.
  const first = kept[0];
  const startsWithJfif = first !== undefined && first[1] === APP0;
  if (startsWithJfif && first) parts.push(first);
  if (orientation !== 1) parts.push(orientationOnlyExif(orientation));
  parts.push(...kept.slice(startsWithJfif ? 1 : 0));
  parts.push(tail);
  return concat(parts);
}

/** Keep only what is needed to display the picture. Drop EXIF, XMP, IPTC, comments, thumbnails. */
function isKept(marker: number, bytes: Uint8Array, payload: number): boolean {
  if (marker === APP0) return true;
  if (marker === APP2) return startsWith(bytes, payload, ICC);
  if (marker === APP14) return true; // Adobe colour transform
  if (marker >= 0xe1 && marker <= 0xef) return false; // other APPn
  if (marker === 0xfe) return false; // comment
  return true;
}

/** The EXIF "Orientation" tag (1-8) from the original, or 1. Bounds-checked: bad data gives 1. */
function readOrientation(bytes: Uint8Array, tiff: number, end: number): number {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const inside = (at: number, size: number) => at >= tiff && at + size <= end;
  if (!inside(tiff, 8)) return 1;
  const little = bytes[tiff] === 0x49 && bytes[tiff + 1] === 0x49;
  if (!little && !(bytes[tiff] === 0x4d && bytes[tiff + 1] === 0x4d)) return 1;
  const ifd = tiff + view.getUint32(tiff + 4, little);
  if (!inside(ifd, 2)) return 1;
  const count = view.getUint16(ifd, little);
  for (let index = 0; index < count; index++) {
    const entry = ifd + 2 + index * 12;
    if (!inside(entry, 12)) return 1;
    if (view.getUint16(entry, little) === 0x0112 && view.getUint16(entry + 2, little) === 3) {
      const value = view.getUint16(entry + 8, little);
      return value >= 2 && value <= 8 ? value : 1;
    }
  }
  return 1;
}

/** An EXIF segment holding the orientation tag and nothing else, so photos are not shown sideways. */
function orientationOnlyExif(orientation: number): Uint8Array {
  const tiff = [
    0x4d, 0x4d, 0x00, 0x2a, 0x00, 0x00, 0x00, 0x08, // big-endian, IFD0 at 8
    0x00, 0x01, // one entry
    0x01, 0x12, 0x00, 0x03, 0x00, 0x00, 0x00, 0x01, 0x00, orientation, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, // no next IFD
  ];
  const length = 2 + EXIF.length + tiff.length;
  return Uint8Array.of(0xff, APP1, length >> 8, length & 0xff, ...EXIF, ...tiff);
}

// ----------------------------------------------------------------- PNG

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
/** Chunks needed to draw the image. eXIf, tEXt, zTXt, iTXt and tIME are dropped. */
const PNG_KEEP = new Set([
  "IHDR", "PLTE", "IDAT", "IEND", "tRNS", "gAMA", "cHRM", "sRGB", "iCCP", "sBIT", "pHYs",
  "acTL", "fcTL", "fdAT",
]);

function cleanPng(bytes: Uint8Array): Uint8Array {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const parts: Uint8Array[] = [bytes.subarray(0, 8)];
  let position = 8;
  let sawEnd = false;
  while (position + 12 <= bytes.length) {
    const length = view.getUint32(position);
    const end = position + 12 + length;
    if (end > bytes.length) throw new UnsupportedImageError("Damaged PNG");
    const type = String.fromCharCode(...bytes.subarray(position + 4, position + 8));
    if (PNG_KEEP.has(type)) parts.push(bytes.subarray(position, end));
    position = end;
    if (type === "IEND") {
      sawEnd = true;
      break;
    }
  }
  if (!sawEnd) throw new UnsupportedImageError("Damaged PNG");
  return concat(parts);
}

function concat(parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((total, part) => total + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}
