import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { Preview } from '../../api/contract';
import { errorText } from '../../api/errors';
import { buttonClass } from '../../components/ui/button';
import { Skeleton } from '../../components/ui/misc';
import { cn } from '../../components/cn';

interface Props {
  preview?: Preview;
  isUpdating?: boolean;
  error?: unknown;
}

/**
 * Page images of the CV. While a new version loads (or fails) the last good pages stay on
 * screen under an "Updating" note, so a colour change never blanks the page.
 */
export function PreviewViewer({ preview, isUpdating, error }: Props) {
  const { t } = useTranslation('templates');
  const [page, setPage] = useState(0);
  if (!preview) {
    if (error) return <p role="alert" className="m-0 font-semibold text-danger">{t('preview.failedFirst')} {errorText(error)}</p>;
    return <Skeleton className="aspect-[1240/1754] w-full max-w-xl" />;
  }
  const current = Math.min(page, preview.page_count - 1);
  return (
    <div className="flex flex-col gap-3">
      <div className="relative max-w-xl overflow-auto rounded-lg border border-hairline bg-surface-2 [touch-action:pan-x_pan-y_pinch-zoom]">
        <img
          src={preview.pages[current]}
          alt={t('preview.alt', { page: current + 1, count: preview.page_count })}
          width={1240}
          height={1754}
          className={cn('block h-auto w-full', isUpdating && 'opacity-60')}
        />
        {isUpdating && <p role="status" className="absolute inset-x-0 top-2 m-0 text-center text-sm font-semibold">{t('preview.updating')}</p>}
      </div>
      {error != null && <p role="alert" className="m-0 text-sm font-semibold text-danger">{t('preview.failed')}</p>}
      {preview.warnings.some((w) => w.startsWith('pages_over_target')) && <p className="m-0 text-sm text-muted">{t('preview.warning')}</p>}
      <div className="flex flex-wrap items-center gap-2">
        {preview.page_count > 1 && (
          <nav aria-label={t('preview.page', { page: current + 1, count: preview.page_count })} className="flex items-center gap-2">
            {preview.pages.map((_, i) => (
              <button
                key={i}
                type="button"
                aria-current={i === current ? 'page' : undefined}
                onClick={() => setPage(i)}
                className={cn('size-11 rounded-md border border-hairline font-semibold', i === current && 'border-accent bg-surface-2')}
              >
                {i + 1}
              </button>
            ))}
          </nav>
        )}
        <span className="text-sm text-muted">{t('preview.page', { page: current + 1, count: preview.page_count })}</span>
        {preview.pdf_url && !preview.watermarked && (
          <a href={preview.pdf_url} className={buttonClass('primary', 'md')} target="_blank" rel="noreferrer">{t('preview.download')}</a>
        )}
      </div>
      {preview.watermarked && <p className="m-0 text-sm text-muted">{t('preview.watermarked')}</p>}
    </div>
  );
}
