/**
 * Take or choose a photo, strip its hidden metadata, and keep only the clean copy.
 *
 * The picker is asked for no EXIF, but that is not relied on: the bytes are read back
 * and cleaned by ./photo.ts, and only the cleaned copy is written to the app's own
 * storage. The original file is never uploaded.
 */
import * as ImagePicker from "expo-image-picker";
import { Directory, File, Paths } from "expo-file-system";
import { sanitizeImage, UnsupportedImageError } from "./photo";

export type CaptureResult =
  | { ok: true; photo: { uri: string; mimeType: string } }
  | { ok: false; reason: "cancelled" | "denied" | "unsupported" | "failed" };

const options: ImagePicker.ImagePickerOptions = {
  mediaTypes: ["images"],
  quality: 0.7,
  exif: false,
  allowsMultipleSelection: false,
};

export async function capturePhoto(fromCamera: boolean, clientId: string): Promise<CaptureResult> {
  try {
    if (fromCamera) {
      const permission = await ImagePicker.requestCameraPermissionsAsync();
      if (!permission.granted) return { ok: false, reason: "denied" };
    }
    const picked = fromCamera
      ? await ImagePicker.launchCameraAsync(options)
      : await ImagePicker.launchImageLibraryAsync(options);
    const asset = picked.canceled ? undefined : picked.assets[0];
    if (!asset) return { ok: false, reason: "cancelled" };

    const original = new File(asset.uri);
    const clean = sanitizeImage(await original.bytes());

    const folder = new Directory(Paths.document, "reports");
    if (!folder.exists) folder.create({ intermediates: true });
    const copy = new File(folder, `${clientId}.${clean.mimeType === "image/png" ? "png" : "jpg"}`);
    if (copy.exists) copy.delete();
    copy.create();
    copy.write(clean.bytes);
    return { ok: true, photo: { uri: copy.uri, mimeType: clean.mimeType } };
  } catch (error) {
    return { ok: false, reason: error instanceof UnsupportedImageError ? "unsupported" : "failed" };
  }
}

/** Remove a stored photo once its report has been sent or deleted. */
export function forgetPhoto(uri: string | undefined): void {
  if (!uri) return;
  try {
    const file = new File(uri);
    if (file.exists) file.delete();
  } catch {
    /* already gone */
  }
}
