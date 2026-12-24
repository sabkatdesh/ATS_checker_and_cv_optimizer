export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

export interface CropBox { x: number; y: number; w: number; h: number }

/**
 * The square crop for a photo of `width` x `height` pixels. `zoom` >= 1 shrinks the square;
 * `px` and `py` (0..1) slide it across the room that is left. Fractions of the whole photo.
 */
export function cropFor(width: number, height: number, zoom: number, px: number, py: number): CropBox {
  const side = Math.min(width, height) / Math.max(1, zoom);
  const w = side / width;
  const h = side / height;
  return { x: (1 - w) * clamp(px), y: (1 - h) * clamp(py), w, h };
}

const clamp = (v: number) => Math.min(1, Math.max(0, v));

export type PhotoCheck = 'tooBig' | 'type' | null;

export const checkPhotoFile = (file: { size: number; type: string }): PhotoCheck =>
  !PHOTO_TYPES.includes(file.type) ? 'type' : file.size > MAX_PHOTO_BYTES ? 'tooBig' : null;
