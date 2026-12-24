import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { render } from '@testing-library/react';
import { ServicesContext } from '../../app/context';
import { loadNamespace } from '../../i18n/lazy';
import { template } from '../../api/contract';
import { templates } from '../../mocks/fixtures';
import { renderApp } from '../../test/renderApp';
import { startButton, walkTo } from '../wizard/steps';
import { checkPhotoFile, cropFor, MAX_PHOTO_BYTES } from '../profile/photoCrop';
import { AccentPalette } from './AccentPalette';
import { usePreview } from './hooks/usePreview';
import { sortByFit, TemplateGallery } from './TemplateGallery';

const all = templates.map((t) => template.parse(t));
beforeAll(() => loadNamespace('templates'));
const services = (api: object) => ({ api }) as never;

function wrap(api: object) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <ServicesContext.Provider value={services({ ...api, assetUrl: (p: string) => p })}>{children}</ServicesContext.Provider>
    </QueryClientProvider>
  );
}

describe('gallery', () => {
  it('shows all twelve templates with tier, price and chips', () => {
    const W = wrap({});
    render(<W><TemplateGallery templates={all} value="classic" onChange={() => {}} /></W>);
    expect(screen.getAllByRole('radio')).toHaveLength(12);
    const card = screen.getByRole('radio', { name: /Elegant/ });
    expect(card.closest('label')).toHaveTextContent('Premium');
    expect(card.closest('label')).toHaveTextContent('12 credits');
    expect(screen.getByRole('radio', { name: /Classic/ }).closest('label')).toHaveTextContent('8 credits');
    expect(screen.getByRole('radio', { name: /Classic/ }).closest('label')).toHaveTextContent('ATS-safe');
  });

  it('puts templates that suit the field first', () => {
    const ids = sortByFit(all, 'tech').map((t) => t.id);
    const fit = all.filter((t) => t.recommended_domains.includes('tech')).map((t) => t.id);
    expect(ids.slice(0, fit.length).sort()).toEqual([...fit].sort());
    expect(sortByFit(all, null)).toEqual(all);
  });

  it('moves the choice with the arrow keys', async () => {
    const W = wrap({});
    const picks: string[] = [];
    render(<W><TemplateGallery templates={all} value="classic" onChange={(id) => picks.push(id)} /></W>);
    const user = userEvent.setup();
    screen.getByRole('radio', { name: /Classic/ }).focus();
    await user.keyboard('{ArrowDown}');
    expect(picks).toEqual([all[1]!.id]);
  });
});

describe('accent palette', () => {
  it('is a radio group with named colours', async () => {
    const picks: string[] = [];
    render(<AccentPalette palette={['#1F3A5F', '#14532D']} value="#14532D" onChange={(h) => picks.push(h)} />);
    expect(screen.getByRole('group', { name: 'Accent colour' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Colour #14532D' })).toBeChecked();
    await userEvent.click(screen.getByRole('radio', { name: 'Colour #1F3A5F' }));
    expect(picks).toEqual(['#1F3A5F']);
  });
});

describe('usePreview', () => {
  const page = (n: number) => ({
    render_id: `r${n}`, template_id: 'classic', page_count: 1, pages: ['p'], thumbnail_url: 't', pdf_url: null,
    watermarked: false, warnings: [], cached: false, render_ms: 1,
  });

  it('waits for the last colour pick, so three picks make one request', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const previewSession = vi.fn().mockResolvedValue(page(1));
    const { rerender } = renderHook(({ accent }) => usePreview('s1', { templateId: 'classic', accent }, { debounceMs: 1000 }), {
      wrapper: wrap({ previewSession }),
      initialProps: { accent: '#111111' as string | undefined },
    });
    await act(() => vi.advanceTimersByTimeAsync(1000));
    previewSession.mockClear();
    for (const accent of ['#222222', '#333333', '#444444']) {
      rerender({ accent });
      await act(() => vi.advanceTimersByTimeAsync(300));
    }
    expect(previewSession).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(1100));
    await waitFor(() => expect(previewSession).toHaveBeenCalledTimes(1));
    expect(previewSession.mock.calls[0]![1]).toMatchObject({ accent: '#444444' });
    vi.useRealTimers();
  });

  it('keeps the last good preview when an update fails', async () => {
    const previewSession = vi.fn().mockResolvedValueOnce(page(1)).mockRejectedValueOnce(new Error('boom'));
    const { result, rerender } = renderHook(({ id }) => usePreview('s1', { templateId: id }, { debounceMs: 0 }), {
      wrapper: wrap({ previewSession }),
      initialProps: { id: 'classic' },
    });
    await waitFor(() => expect(result.current.data?.render_id).toBe('r1'));
    rerender({ id: 'compact' });
    await waitFor(() => expect(result.current.error).toBeTruthy());
    expect(result.current.data?.render_id).toBe('r1');
  });
});

describe('photo rules', () => {
  it('crops a square inside the photo', () => {
    expect(cropFor(1000, 500, 1, 0.5, 0.5)).toEqual({ x: 0.25, y: 0, w: 0.5, h: 1 });
    const zoomed = cropFor(1000, 500, 2, 1, 1);
    expect(zoomed.x + zoomed.w).toBeCloseTo(1);
    expect(zoomed.y + zoomed.h).toBeCloseTo(1);
    expect(cropFor(800, 800, 1, 9, -3)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
  });
  it('rejects the wrong type and a file over 5 MB', () => {
    expect(checkPhotoFile({ type: 'application/pdf', size: 10 })).toBe('type');
    expect(checkPhotoFile({ type: 'image/png', size: MAX_PHOTO_BYTES + 1 })).toBe('tooBig');
    expect(checkPhotoFile({ type: 'image/jpeg', size: 1000 })).toBeNull();
  });
});

describe('in the app', () => {
  it('previews a finished CV, then switches up a tier for the difference', async () => {
    const t = await renderApp('/new', { as: 'happy' });
    await walkTo(t.user, 'price');
    await t.user.click(await startButton());
    await screen.findByRole('button', { name: 'Download CV' }, { timeout: 4000 });
    expect(await screen.findByAltText('CV preview page 1 of 2')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Download CV' })).toBeInTheDocument();

    await t.user.click(screen.getByRole('button', { name: 'Change template' }));
    const dialog = await screen.findByRole('dialog', { name: 'Change template' });
    await t.user.click(await within(dialog).findByRole('radio', { name: /Elegant/ }));
    expect(await screen.findByText(/Preview only/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Download CV' })).not.toBeInTheDocument();

    await t.user.click(screen.getByRole('button', { name: 'Use this template' }));
    const confirm = await screen.findByRole('dialog', { name: 'Use Elegant?' });
    expect(confirm).toHaveTextContent('adds 4 credits');
    await t.user.click(within(confirm).getByRole('button', { name: /Use this template \(\+4 credits\)/ }));
    await waitFor(() => expect(t.requests).toContain('POST /sessions/session-1/template'));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Use Elegant?' })).not.toBeInTheDocument());
  }, 20000);

  it('rejects a big file before sending it', async () => {
    const t = await renderApp('/profile', { as: 'happy' });
    const chooser = await screen.findByLabelText('Choose a photo');
    const big = new File([new Uint8Array(MAX_PHOTO_BYTES + 1)], 'big.jpg', { type: 'image/jpeg' });
    await t.user.upload(chooser, big);
    expect(await screen.findByText(/larger than 5 MB/)).toBeInTheDocument();
    expect(t.requests).not.toContain('POST /profile/photo');
  });
});

describe('switching', () => {
  async function toConfirm() {
    const t = await renderApp('/new', { as: 'happy' });
    await walkTo(t.user, 'price');
    await t.user.click(await startButton());
    await screen.findByRole('button', { name: 'Download CV' }, { timeout: 4000 });
    await t.user.click(screen.getByRole('button', { name: 'Change template' }));
    await t.user.click(await screen.findByRole('radio', { name: /Elegant/ }));
    await t.user.click(screen.getByRole('button', { name: 'Use this template' }));
    return { t, dialog: await screen.findByRole('dialog', { name: 'Use Elegant?' }) };
  }
  const press = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: /Use this template \(\+4/ });

  it('shows the shortfall the server answers with', async () => {
    const { t, dialog } = await toConfirm();
    t.server.userFor('happy@example.test').balance = 0;
    await t.user.click(press(dialog));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('You need 4 more credits');
  }, 20000);

  it('retries with the same key after a lost connection', async () => {
    const { t, dialog } = await toConfirm();
    const real = t.server.handle;
    let dropped = false;
    t.server.handle = async (request: Request) => {
      if (!dropped && request.url.endsWith('/template')) {
        dropped = true;
        keys.push(request.headers.get('idempotency-key'));
        throw new TypeError('offline');
      }
      if (request.url.endsWith('/template')) keys.push(request.headers.get('idempotency-key'));
      return real(request);
    };
    const keys: (string | null)[] = [];
    await t.user.click(press(dialog));
    await within(dialog).findByRole('alert');
    await t.user.click(press(dialog));
    await waitFor(() => expect(keys).toHaveLength(2));
    expect(keys[1]).toBe(keys[0]);
  }, 20000);
});
