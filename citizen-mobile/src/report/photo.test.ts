import { describe, expect, it } from "vitest";
import { sanitizeImage, UnsupportedImageError } from "./photo";

const ascii = (text: string) => [...text].map((c) => c.charCodeAt(0));
const u16 = (n: number) => [n >> 8, n & 0xff];

function segment(marker: number, payload: number[]): number[] {
  return [0xff, marker, ...u16(payload.length + 2), ...payload];
}

/** A big-endian EXIF block: orientation 6 and a GPS IFD with a recognisable latitude. */
function exifWithGps(orientation = 6): number[] {
  const gpsIfd = [0, 1, 0, 2, 0, 2, 0, 0, 0, 2, ...ascii("N\0"), 0, 0, 0, 0, 0, 0, 0, 0];
  const tiff = [
    0x4d, 0x4d, 0, 0x2a, 0, 0, 0, 8,
    0, 2,
    0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, orientation, 0, 0, // Orientation
    0x88, 0x25, 0, 4, 0, 0, 0, 1, 0, 0, 0, 38, // pointer to the GPS IFD
    0, 0, 0, 0,
    ...gpsIfd,
  ];
  return [...ascii("Exif\0\0"), ...tiff];
}

function jpeg(extra: number[][] = [], scan = [0x11, 0x22, 0x33, 0xff, 0xd9]): Uint8Array {
  return Uint8Array.from([
    0xff, 0xd8,
    ...segment(0xe0, [...ascii("JFIF\0"), 1, 1, 0, 0, 1, 0, 1, 0, 0]),
    ...extra.flat(),
    ...segment(0xdb, [0, 1, 2, 3]),
    ...segment(0xc0, [8, 0, 1, 0, 1, 1, 1, 0x11, 0]),
    ...segment(0xda, [1, 1, 0, 0, 0x3f, 0]),
    ...scan,
  ]);
}

const text = (bytes: Uint8Array) => String.fromCharCode(...bytes);

describe("removing hidden photo data before upload", () => {
  it("drops GPS, XMP, IPTC and comments from a JPEG but keeps the picture", () => {
    const dirty = jpeg([
      segment(0xe1, exifWithGps()),
      segment(0xe1, ascii("http://ns.adobe.com/xap/1.0/\0<x:GPSLatitude>27.7</x:GPSLatitude>")),
      segment(0xed, ascii("Photoshop 3.0\0IPTC-Kathmandu")),
      segment(0xfe, ascii("shot at my home")),
    ]);
    expect(text(dirty)).toContain("GPSLatitude");
    const clean = sanitizeImage(dirty);
    const out = text(clean.bytes);
    expect(clean.mimeType).toBe("image/jpeg");
    for (const secret of ["GPSLatitude", "xap", "IPTC", "Kathmandu", "my home", "Photoshop"]) {
      expect(out).not.toContain(secret);
    }
    // The picture itself is untouched: everything from the scan header on is identical.
    const scanStart = Array.from(dirty).findIndex((b, i) => b === 0xff && dirty[i + 1] === 0xda);
    expect([...clean.bytes.slice(-(dirty.length - scanStart))]).toEqual([...dirty.slice(scanStart)]);
    expect(clean.bytes[0]).toBe(0xff);
    expect(clean.bytes[1]).toBe(0xd8);
  });

  it("keeps only the orientation so the photo is not shown sideways, and nothing else", () => {
    const clean = sanitizeImage(jpeg([segment(0xe1, exifWithGps(6))]));
    const out = text(clean.bytes);
    expect(out.match(/Exif/g)).toHaveLength(1);
    const at = out.indexOf("Exif");
    const tiff = clean.bytes.slice(at + 6);
    expect([...tiff.slice(0, 4)]).toEqual([0x4d, 0x4d, 0, 0x2a]);
    expect([...tiff.slice(8, 10)]).toEqual([0, 1]); // exactly one entry
    expect([...tiff.slice(10, 12)]).toEqual([0x01, 0x12]); // the Orientation tag
    expect(tiff[19]).toBe(6);
    expect(clean.bytes.join()).not.toContain([0x88, 0x25].join());
  });

  it("adds no EXIF at all when the photo was upright", () => {
    const clean = sanitizeImage(jpeg([segment(0xe1, exifWithGps(1))]));
    expect(text(clean.bytes)).not.toContain("Exif");
  });

  it("keeps a colour profile", () => {
    const profile = segment(0xe2, [...ascii("ICC_PROFILE\0"), 1, 1, 9, 9, 9]);
    expect(text(sanitizeImage(jpeg([profile])).bytes)).toContain("ICC_PROFILE");
  });

  it("does not trip on a hostile EXIF block", () => {
    const broken = segment(0xe1, [...ascii("Exif\0\0"), 0x49, 0x49, 0x2a, 0, 0xff, 0xff, 0xff, 0x7f]);
    expect(() => sanitizeImage(jpeg([broken]))).not.toThrow();
    expect(text(sanitizeImage(jpeg([broken])).bytes)).not.toContain("Exif");
  });

  it("cleans a PNG of text and EXIF chunks", () => {
    const chunk = (type: string, data: number[]) => [
      0, 0, 0, data.length, ...ascii(type), ...data, 0, 0, 0, 0,
    ];
    const png = Uint8Array.from([
      0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
      ...chunk("IHDR", [0, 0, 0, 1, 0, 0, 0, 1, 8, 2, 0, 0, 0]),
      ...chunk("tEXt", ascii("Comment\0GPS 27.7N")),
      ...chunk("eXIf", ascii("MM secret")),
      ...chunk("iTXt", ascii("XML:com.adobe.xmp")),
      ...chunk("IDAT", [1, 2, 3]),
      ...chunk("IEND", []),
    ]);
    const clean = sanitizeImage(png);
    const out = text(clean.bytes);
    expect(clean.mimeType).toBe("image/png");
    for (const secret of ["tEXt", "eXIf", "iTXt", "GPS", "secret"]) expect(out).not.toContain(secret);
    for (const kept of ["IHDR", "IDAT", "IEND"]) expect(out).toContain(kept);
  });

  it("refuses formats it cannot clean instead of uploading them", () => {
    const heic = Uint8Array.from([0, 0, 0, 24, ...ascii("ftypheic")]);
    expect(() => sanitizeImage(heic)).toThrow(UnsupportedImageError);
    expect(() => sanitizeImage(Uint8Array.from([0xff, 0xd8, 0xff, 0xe1, 0xff]))).toThrow(
      UnsupportedImageError,
    );
    expect(() => sanitizeImage(new Uint8Array())).toThrow(UnsupportedImageError);
  });
});
