export const NODE = { width: 168, height: 150, gapX: 60, gapY: 34, pad: 32 };
const MAX_ROWS = 3;

export type PageNode = { url: string; column: number; x: number; y: number };
type Column = { top: number; rows: number };

const ROW = NODE.height + NODE.gapY;
const columnX = (index: number) => NODE.pad + index * (NODE.width + NODE.gapX);

/**
 * A line from one page to another. A line that has to cross a column runs through the gap
 * between two cards there, because a line behind a card looks as if it starts at that card.
 */
function edgePath(from: PageNode, to: PageNode, columns: Column[]) {
  const endY = to.y + NODE.height / 2;
  let x = from.x + NODE.width;
  let y = from.y + NODE.height / 2;
  let path = `M${x} ${y}`;
  const curveTo = (nextX: number, nextY: number) => {
    const middle = (x + nextX) / 2;
    path += `C${middle} ${y} ${middle} ${nextY} ${nextX} ${nextY}`;
    [x, y] = [nextX, nextY];
  };
  for (let index = from.column + 1; index < to.column; index++) {
    const column = columns[index];
    if (!column) continue;
    const firstGap = column.top - NODE.gapY / 2;
    const gap = Math.round((endY - firstGap) / ROW);
    curveTo(
      columnX(index),
      firstGap + Math.min(column.rows, Math.max(0, gap)) * ROW,
    );
    x += NODE.width;
    path += `H${x}`;
  }
  curveTo(to.x, endY);
  return path;
}

/**
 * Place pages in columns by how many clicks they are from the start page. Only the first link
 * that reached each page is drawn: showing every link on a small site is an unreadable tangle.
 * A distance with many pages takes several columns, so the map stays wide and readable.
 */
export function layoutPages(map: {
  pages?: { url?: string }[];
  navigation?: string[][];
}) {
  const urls = [
    ...new Set(
      (map.pages ?? []).flatMap((page) => (page.url ? [page.url] : [])),
    ),
  ];
  const known = new Set(urls);
  const links = new Map<string, string[]>();
  for (const [from, to] of map.navigation ?? []) {
    if (from && to && from !== to && known.has(from) && known.has(to)) {
      links.set(from, [...(links.get(from) ?? []), to]);
    }
  }

  const parent = new Map<string, string | null>();
  const levels: string[][] = [];
  let frontier = urls.slice(0, 1);
  if (urls[0]) parent.set(urls[0], null);
  while (frontier.length) {
    levels.push(frontier);
    const next: string[] = [];
    for (const from of frontier) {
      for (const to of links.get(from) ?? []) {
        if (parent.has(to)) continue;
        parent.set(to, from);
        next.push(to);
      }
    }
    frontier = next;
  }
  // Reached some other way, such as by opening a menu.
  const loose = urls.filter((url) => !parent.has(url));
  if (loose.length) levels[1] = [...(levels[1] ?? []), ...loose];

  const columns = levels.flatMap((level) => {
    const rows = Math.ceil(level.length / Math.ceil(level.length / MAX_ROWS));
    return Array.from({ length: Math.ceil(level.length / rows) }, (_, index) =>
      level.slice(index * rows, (index + 1) * rows),
    );
  });

  const tallest = Math.max(1, ...columns.map((column) => column.length));
  const placed: Column[] = columns.map((column) => ({
    top: NODE.pad + ((tallest - column.length) * ROW) / 2,
    rows: column.length,
  }));
  const nodes = new Map<string, PageNode>();
  columns.forEach((column, columnIndex) => {
    const top = placed[columnIndex]?.top ?? NODE.pad;
    column.forEach((url, row) => {
      nodes.set(url, {
        url,
        column: columnIndex,
        x: columnX(columnIndex),
        y: top + row * ROW,
      });
    });
  });

  const edges: { from: string; to: string; path: string }[] = [];
  for (const [url, from] of parent) {
    const source = from && nodes.get(from);
    const target = nodes.get(url);
    if (from && source && target)
      edges.push({ from, to: url, path: edgePath(source, target, placed) });
  }
  return {
    nodes: [...nodes.values()],
    edges,
    width: columnX(columns.length) - NODE.gapX + NODE.pad,
    height: NODE.pad * 2 + tallest * ROW - NODE.gapY,
  };
}
