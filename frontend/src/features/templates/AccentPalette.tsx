import { useTranslation } from 'react-i18next';
import { cn } from '../../components/cn';

/** The colours a template allows: a radio group of swatches, each with a text name for screen readers. */
export function AccentPalette({
  palette, value, onChange, defaultColour,
}: { palette: string[]; value: string; onChange: (hex: string) => void; defaultColour?: string }) {
  const { t } = useTranslation('templates');
  const current = palette.find((hex) => hex.toLowerCase() === value.toLowerCase()) ?? defaultColour ?? palette[0];
  return (
    <fieldset className="m-0 flex flex-wrap gap-3 border-0 p-0">
      <legend className="mb-2 font-semibold">{t('accent.legend')}</legend>
      {palette.map((hex) => (
        <label
          key={hex}
          className={cn(
            'relative grid size-11 cursor-pointer place-items-center rounded-full border-2 border-hairline',
            'has-checked:border-text has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent',
          )}
          style={{ backgroundColor: hex }}
        >
          <input type="radio" name="accent" className="sr-only" checked={hex === current} onChange={() => onChange(hex)} />
          <span className="sr-only">{t('accent.swatch', { hex })}</span>
          {hex === current && <span aria-hidden className="size-3 rounded-full bg-white ring-2 ring-black/60" />}
        </label>
      ))}
    </fieldset>
  );
}
