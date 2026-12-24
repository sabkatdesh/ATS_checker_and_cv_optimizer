import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Field } from '../../components/ui/field';
import { Input } from '../../components/ui/input';
import { cropFor, type CropBox } from './photoCrop';

/** A square crop with three sliders (no drag handles, so it works by keyboard and on a phone). */
export function PhotoCropper({ file, onChange }: { file: File; onChange: (crop: CropBox) => void }) {
  const { t } = useTranslation('templates');
  const url = useMemo(() => URL.createObjectURL(file), [file]);
  useEffect(() => () => URL.revokeObjectURL(url), [url]);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  const [px, setPx] = useState(0.5);
  const [py, setPy] = useState(0.5);

  useEffect(() => {
    if (size) onChange(cropFor(size.w, size.h, zoom, px, py));
  }, [size, zoom, px, py, onChange]);

  const box = size ? cropFor(size.w, size.h, zoom, px, py) : null;
  return (
    <div className="flex flex-col gap-3">
      <div className="relative max-w-xs overflow-hidden rounded-lg border border-hairline bg-surface-2">
        <img
          src={url}
          alt={t('photo.cropAlt')}
          className="block h-auto w-full"
          onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
        />
        {box && (
          <span
            aria-hidden
            className="pointer-events-none absolute border-2 border-white shadow-[0_0_0_999px_rgba(0,0,0,.45)]"
            style={{ left: `${box.x * 100}%`, top: `${box.y * 100}%`, width: `${box.w * 100}%`, height: `${box.h * 100}%` }}
          />
        )}
      </div>
      <Field label={t('photo.zoom')}>{(p) => <Input {...p} type="range" min={1} max={3} step={0.05} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />}</Field>
      <Field label={t('photo.left')}>{(p) => <Input {...p} type="range" min={0} max={1} step={0.01} value={px} onChange={(e) => setPx(Number(e.target.value))} />}</Field>
      <Field label={t('photo.top')}>{(p) => <Input {...p} type="range" min={0} max={1} step={0.01} value={py} onChange={(e) => setPy(Number(e.target.value))} />}</Field>
    </div>
  );
}
