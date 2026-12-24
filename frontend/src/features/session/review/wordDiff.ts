// What changed between two versions of a line, word by word. Intl.Segmenter keeps a Bangla
// word, with its joined letters, in one piece.
export interface Part {
  type: 'same' | 'add' | 'remove';
  text: string;
}

const segmenter = new Intl.Segmenter(undefined, { granularity: 'word' });
const words = (text: string) => Array.from(segmenter.segment(text), (s) => s.segment);

export function wordDiff(before: string, after: string): Part[] {
  const a = words(before);
  const b = words(after);
  // Longest common run of words, filled from the end so it can be walked forwards.
  const size = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      size[i]![j] = a[i] === b[j] ? size[i + 1]![j + 1]! + 1 : Math.max(size[i + 1]![j]!, size[i]![j + 1]!);
    }
  }
  const parts: Part[] = [];
  const push = (type: Part['type'], text: string) => {
    const last = parts.at(-1);
    if (last?.type === type) last.text += text;
    else parts.push({ type, text });
  };
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && a[i] === b[j]) {
      push('same', a[i]!);
      i++;
      j++;
    } else if (j >= b.length || (i < a.length && size[i + 1]![j]! >= size[i]![j + 1]!)) push('remove', a[i++]!);
    else push('add', b[j++]!);
  }
  return parts;
}
