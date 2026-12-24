import { useCallback, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ApiError, errorText } from '../../api/errors';
import { useServices } from '../../app/context';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/misc';
import { PhotoCropper } from './PhotoCropper';
import { checkPhotoFile, type CropBox } from './photoCrop';
import { usePhoto } from './usePhoto';

export function PhotoUploader() {
  const { t } = useTranslation(['templates', 'errors']);
  const { api } = useServices();
  const { photo, upload, remove } = usePhoto();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [crop, setCrop] = useState<CropBox | undefined>();
  const [problem, setProblem] = useState<string | null>(null);
  const onCrop = useCallback((box: CropBox) => setCrop(box), []);

  const pick = (chosen: File | undefined) => {
    setProblem(null);
    if (!chosen) return;
    const bad = checkPhotoFile(chosen);
    if (bad) {
      setProblem(t(`photo.errors.${bad}`));
      return;
    }
    setFile(chosen);
  };

  const save = () =>
    file &&
    upload.mutate({ file, crop }, {
      onSuccess: () => setFile(null),
      onError: (error) => setProblem(error instanceof ApiError && error.code ? errorText(error) : t('photo.errors.other')),
    });

  const saved = photo.data;
  return (
    <Card className="flex flex-col gap-3">
      <h2 className="m-0 text-lg font-semibold">{t('photo.title')}</h2>
      <p className="m-0 text-sm text-muted">{t('photo.help')}</p>
      {saved && !file && <img src={api.assetUrl(saved.url)} alt={t('photo.alt')} width={128} height={128} className="size-32 rounded-lg border border-hairline object-cover" />}
      {file && <PhotoCropper file={file} onChange={onCrop} />}
      <input
        ref={input}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        hidden
        aria-label={saved ? t('photo.replace') : t('photo.choose')}
        onChange={(e) => {
          pick(e.target.files?.[0]);
          e.target.value = '';
        }}
      />
      {problem && <p role="alert" className="m-0 font-semibold text-danger">{problem}</p>}
      {upload.isSuccess && !file && <p role="status" className="m-0 text-sm text-muted">{t('photo.saved')}</p>}
      <div className="flex flex-wrap gap-2">
        {file ? (
          <Button loading={upload.isPending} onClick={save}>{t('photo.save')}</Button>
        ) : (
          <Button variant="secondary" onClick={() => input.current?.click()}>{saved ? t('photo.replace') : t('photo.choose')}</Button>
        )}
        {saved && !file && <Button variant="ghost" loading={remove.isPending} onClick={() => remove.mutate()}>{t('photo.remove')}</Button>}
        {file && <Button variant="ghost" onClick={() => setFile(null)}>{t('switch.cancel')}</Button>}
      </div>
    </Card>
  );
}
