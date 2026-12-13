export type Bookmark = { entry?: string; block: number; offset: number; top: number };

export function readingPosition(box: HTMLElement): Bookmark {
  const top = box.getBoundingClientRect().top;
  const entry = Array.from(
    box.querySelectorAll<HTMLElement>(".coding-message[id]"),
  ).find((row) => row.getBoundingClientRect().bottom > top);
  const blocks = Array.from(
    entry?.querySelectorAll<HTMLElement>(".coding-markdown > *") ?? [],
  );
  const block = blocks.findIndex(
    (child) => child.getBoundingClientRect().bottom > top,
  );
  const anchor = blocks[block] ?? entry;
  return {
    entry: entry?.id,
    block,
    offset: anchor ? top - anchor.getBoundingClientRect().top : 0,
    top: box.scrollTop,
  };
}

export function restorePosition(box: HTMLElement, position: Bookmark) {
  const entry = position.entry && document.getElementById(position.entry);
  const anchor =
    entry &&
    (entry.querySelectorAll(".coding-markdown > *")[position.block] ?? entry);
  box.scrollTop =
    anchor && box.contains(anchor)
      ? box.scrollTop +
        anchor.getBoundingClientRect().top -
        box.getBoundingClientRect().top +
        position.offset
      : position.top;
}

export function savedReadingPosition(key: string): Bookmark | undefined {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "null") as Bookmark | null;
    if (saved && Number.isFinite(saved.top) && Number.isFinite(saved.offset) && Number.isInteger(saved.block))
      return saved;
  } catch {
    sessionStorage.removeItem(key);
  }
}

