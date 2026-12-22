export interface SseFrame {
  id: string | null;
  event: string | null;
  data: string;
}

/** Incremental SSE parser: push() text as it arrives. Comment lines (": ping") are dropped. */
export function createSseParser(onFrame: (frame: SseFrame) => void) {
  let pending = '';
  let frame: { id: string | null; event: string | null; data: string[] } = { id: null, event: null, data: [] };
  let sawCr = false;

  function line(text: string) {
    if (text === '') {
      if (frame.data.length || frame.event) {
        onFrame({ id: frame.id, event: frame.event, data: frame.data.join('\n') });
      }
      frame = { id: null, event: null, data: [] };
      return;
    }
    if (text.startsWith(':')) return;
    const at = text.indexOf(':');
    const field = at === -1 ? text : text.slice(0, at);
    let value = at === -1 ? '' : text.slice(at + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'id') frame.id = value;
    else if (field === 'event') frame.event = value;
    else if (field === 'data') frame.data.push(value);
  }

  return {
    push(chunk: string) {
      pending += chunk;
      let start = 0;
      for (let i = 0; i < pending.length; i++) {
        const ch = pending[i];
        if (ch === '\n' && sawCr && i === start) {
          start = i + 1;
          sawCr = false;
          continue;
        }
        sawCr = false;
        if (ch === '\n' || ch === '\r') {
          line(pending.slice(start, i));
          start = i + 1;
          sawCr = ch === '\r';
        }
      }
      pending = pending.slice(start);
    },
  };
}
