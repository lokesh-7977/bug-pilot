import { describe, expect, it } from "vitest";
import {
  graphOf,
  nameOf,
  type Screen,
  stateOf,
  type Way,
} from "~/features/navigation/queries";
import { layoutPages } from "~/features/runs/page-graph";

const screen = (key: string, more: Partial<Screen> = {}) =>
  ({
    key,
    route: `/${key}`,
    title: "Orders - Shop",
    heading: "",
    opened: [],
    status: "visited",
    tested: false,
    workflows: [],
    ...more,
  }) as unknown as Screen;
const way = (source: string, more: Partial<Way>) =>
  ({
    key: source,
    source,
    target: null,
    expects: null,
    status: "pending",
    ...more,
  }) as unknown as Way;

describe("remembered screens", () => {
  it("are named after what is open on them", () => {
    expect(nameOf(screen("orders"))).toBe("Orders");
    expect(nameOf(screen("orders", { opened: ["Edit", "Add tax"] }))).toBe(
      "Add tax",
    );
  });

  it("count as tested only after a test, and never when they are old", () => {
    expect(stateOf(screen("a")).label).toBe("Opened, not tested");
    expect(stateOf(screen("a", { tested: true })).label).toBe("Tested");
    expect(stateOf(screen("a", { tested: true, status: "stale" })).label).toBe(
      "Changed or gone",
    );
  });

  it("are joined by the ways that worked, and by guesses that look different", () => {
    const { map, untried } = graphOf(
      [screen("home"), screen("list"), screen("new")],
      [
        way("home", { expects: "list" }),
        way("home", { target: "list", status: "validated" }),
        way("list", { expects: "new" }),
        way("list", { expects: "elsewhere" }),
      ],
    );
    const graph = layoutPages(map);
    expect(graph.edges.map(({ from, to }) => [from, to])).toEqual([
      ["home", "list"],
      ["list", "new"],
    ]);
    expect(untried("home", "list")).toBe(false);
    expect(untried("list", "new")).toBe(true);
  });
});
