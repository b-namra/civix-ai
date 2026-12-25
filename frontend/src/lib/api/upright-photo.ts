/**
 * A JPEG redrawn upright, without its hidden metadata, before it is uploaded.
 *
 * Phones save portrait photos sideways with an EXIF "rotate me" flag, and the camera
 * adds the GPS position, the time and the phone model. The report already carries its
 * own location (with consent), so the photo's copy is dropped, as the mobile app does.
 * Redrawing also turns the pixels the right way up, so photo AI boxes and the photo
 * staff see line up. PNGs are left alone. If the browser can't redraw (or the photo is
 * damaged) the original is sent: a report never fails because of this step.
 */

/** Longest side kept; larger photos are scaled down to this. */
export const MAX_SIDE = 4096;

export async function uprightPhoto(file: File): Promise<File> {
  if (file.type !== "image/jpeg" || typeof createImageBitmap !== "function" || typeof document === "undefined") return file;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    if (!context) return file;
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
    if (!blob) return file;
    return new File([blob], file.name.replace(/\.(jpe?g)$/i, "") + ".jpg", { type: "image/jpeg", lastModified: file.lastModified });
  } catch {
    return file;
  }
}
