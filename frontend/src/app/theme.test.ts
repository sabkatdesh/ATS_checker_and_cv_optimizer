import { act, renderHook } from '@testing-library/react';
import { useTheme } from './theme';

const system = (dark: boolean) =>
  vi.spyOn(window, 'matchMedia').mockReturnValue({
    matches: dark,
    addEventListener: () => {},
    removeEventListener: () => {},
  } as unknown as MediaQueryList);

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.theme;
  vi.restoreAllMocks();
});

it('follows the system until a choice is made', () => {
  system(true);
  const { result } = renderHook(() => useTheme());
  expect(result.current).toMatchObject({ choice: 'system', resolved: 'dark' });
  expect(document.documentElement.dataset.theme).toBeUndefined();
});

it('lets a forced dark choice win over a light system and remembers it', () => {
  system(false);
  const { result } = renderHook(() => useTheme());
  act(() => result.current.setChoice('dark'));
  expect(result.current.resolved).toBe('dark');
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(localStorage.getItem('cvo.theme')).toBe('dark');
});

it('works when localStorage throws', () => {
  system(false);
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new Error('blocked');
  });
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('blocked');
  });
  const { result } = renderHook(() => useTheme());
  act(() => result.current.setChoice('dark'));
  expect(result.current.resolved).toBe('dark');
});
