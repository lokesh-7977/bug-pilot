/**
 * Copied from a real BugPilot run on a small practice shop with bugs planted on purpose.
 * The numbers, findings and screenshots are what that run recorded. A script chose the order of
 * its tests, not an AI model, and the page says so.
 */
const SITE = "http://localhost:3001";

const page = (path: string, image: string, note = "Checked", bugs = 0) => ({
  url: SITE + path,
  path,
  image: `/example/${image}.webp`,
  note,
  bugs,
});

export const pages = [
  page("/", "home"),
  page("/plants", "plants", "1 bug", 1),
  page("/cart", "cart", "2 bugs", 2),
  page("/contact", "contact", "6 of 6 tests"),
  page("/plants/fern", "plants-fern", "1 bug", 1),
  page("/plants/cactus", "plants-cactus", "2 bugs", 2),
  page("/plants/lily", "plants-lily"),
  page("/care-guide", "care-guide"),
  page("/checkout", "checkout", "9 of 9 tests, 1 bug", 1),
];

export const links: [string, string][] = [
  ["/", "/plants"],
  ["/", "/cart"],
  ["/", "/contact"],
  ["/", "/plants/fern"],
  ["/", "/plants/cactus"],
  ["/", "/plants/lily"],
  ["/plants", "/care-guide"],
  ["/cart", "/checkout"],
].map(([from, to]) => [SITE + from, SITE + to]);

export const run = {
  goal: "Make sure people can order and contact us, and that forms refuse bad input",
  passed: 14,
  failed: 1,
  forms: 2,
  seconds: 64,
};

export const findings = [
  {
    severity: "high",
    title: "Images must have alternative text",
    path: "/plants/cactus",
  },
  { severity: "medium", title: "Link leads to an HTTP error", path: "/plants" },
  {
    severity: "medium",
    title: "Page content overflows the phone screen",
    path: "/cart",
  },
  {
    severity: "medium",
    title: "Text has too little color contrast",
    path: "/plants/fern",
  },
  {
    severity: "low",
    title: "Wrong input accepted. Postcode: shorter than 4 characters",
    path: "/checkout",
  },
  {
    severity: "low",
    title: "Page content overflows the tablet screen",
    path: "/cart",
  },
  {
    severity: "low",
    title: "Page requests an image that does not exist",
    path: "/plants/cactus",
  },
];

export const total = run.passed + run.failed;
