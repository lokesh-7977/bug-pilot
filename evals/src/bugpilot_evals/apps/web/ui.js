// Parts that behave like the component libraries of real applications: lists and calendars that
// open above the page, messages in a corner, and errors that are only red text under a field.
const root = document.getElementById("root");
const has = (name) => CONFIG.defects.includes(name);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "value") node.value = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(
    ...children
      .flat()
      .filter(
        (child) => child !== null && child !== undefined && child !== false,
      ),
  );
  return node;
}

async function api(path, method = "GET", body) {
  let answer;
  try {
    answer = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    return {
      ok: method !== "GET" && has("false-success"),
      status: 0,
      data: null,
    };
  }
  const text = await answer.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: text };
  }
  return { ok: answer.ok, status: answer.status, data };
}

const corner = el("div", { class: "corner" });
document.body.append(corner);
function say(title, text) {
  const note = el("div", {}, el("strong", {}, title), text);
  corner.append(note);
  setTimeout(() => note.remove(), 2500);
}

function popup(anchor, content, props) {
  const box = anchor.getBoundingClientRect();
  const pop = el("div", { class: "pop", ...props }, content);
  pop.style.left = `${box.left + scrollX}px`;
  pop.style.top = `${box.bottom + scrollY + 2}px`;
  document.body.append(pop);
  anchor.setAttribute("aria-expanded", "true");
  const close = () => {
    pop.remove();
    anchor.setAttribute("aria-expanded", "false");
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("mousedown", onDown, true);
  };
  const onKey = (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close();
    }
  };
  const onDown = (event) => {
    if (!pop.contains(event.target) && event.target !== anchor) close();
  };
  document.addEventListener("keydown", onKey, true);
  document.addEventListener("mousedown", onDown, true);
  return { pop, close };
}

// A field is {name, label, kind, required, ...}. The label is plain text, as in many applications.
function field(spec, state, changed) {
  const hint = el("p", { class: "hint" });
  const star = spec.required ? " *" : "";
  let control;
  if (spec.kind === "choice") {
    const text = () =>
      state[spec.name]?.label ||
      state[spec.name] ||
      spec.placeholder ||
      `Select ${spec.label}`;
    control = el(
      "button",
      { type: "button", role: "combobox", "aria-expanded": "false" },
      text(),
    );
    control.addEventListener("click", async () => {
      if (control.getAttribute("aria-expanded") === "true") return;
      const list = el("div", { role: "listbox" }, "Loading…");
      const { close } = popup(control, list, {});
      const options =
        typeof spec.options === "function"
          ? await spec.options(state)
          : spec.options;
      list.replaceChildren(
        ...(options.length
          ? options.map((option) =>
              el(
                "div",
                {
                  role: "option",
                  "aria-selected": String(state[spec.name] === option),
                  onclick: () => {
                    // Choosing the same option once more switches it off.
                    state[spec.name] =
                      state[spec.name] === option ? undefined : option;
                    control.textContent = text();
                    close();
                    changed(spec.name);
                  },
                },
                option,
              ),
            )
          : ["No results found"]),
      );
    });
    control.refresh = () => {
      control.textContent = text();
    };
  } else if (spec.kind === "day") {
    const text = () => state[spec.name] || "Pick a date";
    control = el(
      "button",
      { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false" },
      text(),
    );
    control.addEventListener("click", () => {
      const month = spec.month || "2030-01";
      const days = el(
        "div",
        { role: "grid", "aria-label": "Calendar", class: "days" },
        Array.from({ length: 28 }, (_, index) =>
          el(
            "button",
            {
              type: "button",
              name: "day",
              onclick: () => {
                state[spec.name] =
                  `${month}-${String(index + 1).padStart(2, "0")}`;
                control.textContent = text();
                opened.close();
                changed(spec.name);
              },
            },
            String(index + 1),
          ),
        ),
      );
      const opened = popup(control, days, {
        role: "dialog",
        "aria-label": "Choose a date",
      });
    });
  } else {
    const tag = spec.kind === "long" ? "textarea" : "input";
    control = el(tag, {
      type: spec.kind === "long" ? undefined : spec.kind || "text",
      name: spec.name,
      placeholder: spec.placeholder,
      "aria-label": spec.quiet ? undefined : spec.label,
      value: state[spec.name] ?? "",
      min: spec.min,
      max: spec.max,
      maxlength: spec.maxlength,
      oninput: (event) => {
        state[spec.name] = event.target.value;
        changed(spec.name);
      },
    });
  }
  const part = el(
    "div",
    { class: "part" },
    el("span", {}, spec.label + star),
    control,
    hint,
  );
  return {
    part,
    control,
    tell: (message) => {
      hint.textContent = message || "";
    },
  };
}

// The server decides. Its answer names each field that is wrong.
function editor({ title, fields, label, send, done, state = {}, note }) {
  const shown = new Map();
  const button = el("button", { type: "button", class: "main" }, label);
  const changed = (name) => {
    shown.get(name)?.tell("");
    for (const spec of fields)
      if (spec.after === name) {
        state[spec.name] = undefined;
        shown.get(spec.name)?.control.refresh?.();
      }
  };
  const parts = fields.map((spec) => {
    const made = field(spec, state, changed);
    shown.set(spec.name, made);
    return made.part;
  });
  button.addEventListener("click", async () => {
    button.disabled = true;
    const answer = await send(state);
    button.disabled = false;
    for (const [name, made] of shown) made.tell(answer.data?.errors?.[name]);
    if (answer.status === 422)
      say("Validation error", "Please check the highlighted fields.");
    else if (!answer.ok) say("Error", "Something went wrong. Try again.");
    else done(answer.data);
  });
  return el(
    "div",
    {},
    title && el("h2", {}, title),
    note && el("p", {}, note),
    parts,
    button,
  );
}

function dialog(title, build) {
  const box = el("div", {
    class: "box",
    role: "dialog",
    "aria-modal": "true",
    "aria-label": title,
  });
  const shade = el("div", { class: "shade" }, box);
  const close = () => {
    shade.remove();
    document.removeEventListener("keydown", onKey);
  };
  const onKey = (event) => {
    if (event.key === "Escape" && !document.querySelector(".pop")) close();
  };
  document.addEventListener("keydown", onKey);
  box.append(
    el(
      "button",
      { type: "button", "aria-label": "Close", onclick: close },
      "×",
    ),
    el("h2", {}, title),
  );
  document.body.append(shade);
  build(box, close);
  return close;
}

function frame(links, title, ...content) {
  document.title = `${title} - ${CONFIG.title}`;
  root.replaceChildren(
    el(
      "nav",
      { "aria-label": "Main" },
      links.map(([name, href]) => el("a", { href }, name)),
    ),
    el("main", {}, el("h1", {}, title), ...content),
  );
}

// A table or cards with search, filter, order and pages, filled by the server.
function collection({
  source,
  columns,
  filters = [],
  searchLabel = "Search",
  extra,
  row,
  size = 10,
  cards,
}) {
  const query = new URLSearchParams(location.search);
  const state = {
    search: query.get("search") || "",
    sort: "",
    dir: "asc",
    page: 1,
    filters: {},
  };
  const body = el(
    cards ? "div" : "tbody",
    cards ? { class: "cards", role: "list" } : {},
  );
  const count = el("p", { role: "status" });
  const pages = el("div", { class: "bar" });
  let turn = 0;
  let rows = [];
  async function load() {
    const mine = ++turn;
    const ask = new URLSearchParams({
      search: state.search,
      sort: state.sort,
      dir: state.dir,
      page: state.page,
      size,
      ...state.filters,
    });
    const answer = await api(`${source}?${ask}`);
    // Only the answer to the newest question may be shown.
    if (mine !== turn && !has("search-race")) return;
    if (!answer.ok) {
      rows = [];
      body.replaceChildren();
      count.textContent = "The list could not be loaded. Try again.";
      return;
    }
    rows = answer.data.items;
    draw(answer.data.total);
  }
  function draw(total) {
    body.replaceChildren(
      ...rows.map((item) =>
        cards
          ? el("div", { class: "card", role: "listitem" }, cards(item))
          : el(
              "tr",
              {},
              columns.map((column) =>
                el("td", {}, String(item[column.key] ?? "")),
              ),
              row && el("td", {}, row(item, load)),
            ),
      ),
    );
    count.textContent =
      total || has("search-empty-state")
        ? total
          ? `${total} found`
          : ""
        : "Nothing matches your search";
    const last = Math.max(1, Math.ceil(total / size));
    pages.replaceChildren(
      el(
        "button",
        {
          type: "button",
          disabled: state.page <= 1,
          onclick: () => {
            state.page--;
            load();
          },
        },
        "Previous page",
      ),
      el("span", {}, `Page ${state.page} of ${last}`),
      el(
        "button",
        {
          type: "button",
          disabled: state.page >= last,
          onclick: () => {
            state.page++;
            load();
          },
        },
        "Next page",
      ),
    );
  }
  const search = el("input", {
    type: "search",
    placeholder: searchLabel,
    "aria-label": searchLabel,
    value: state.search,
    oninput: (event) => {
      if (event.target.value === "" && has("search-clear")) return;
      state.search = event.target.value;
      state.page = 1;
      load();
    },
  });
  const bar = el(
    "div",
    { class: "bar" },
    search,
    filters.map((filter) =>
      el(
        "label",
        {},
        filter.label,
        el(
          "select",
          {
            onchange: (event) => {
              state.filters[filter.key] = event.target.value;
              state.page = 1;
              load();
            },
          },
          el("option", { value: "" }, "All"),
          filter.options.map((option) =>
            el("option", { value: option }, option),
          ),
        ),
      ),
    ),
    extra,
  );
  const head =
    !cards &&
    el(
      "thead",
      {},
      el(
        "tr",
        {},
        columns.map((column) =>
          el(
            "th",
            { scope: "col" },
            column.sort
              ? el(
                  "button",
                  {
                    type: "button",
                    onclick: (event) => {
                      state.dir =
                        state.sort === column.key && state.dir === "asc"
                          ? "desc"
                          : "asc";
                      state.sort = column.key;
                      head.querySelectorAll("th").forEach((cell) => {
                        cell.removeAttribute("aria-sort");
                      });
                      event.target
                        .closest("th")
                        .setAttribute(
                          "aria-sort",
                          state.dir === "asc" ? "ascending" : "descending",
                        );
                      load();
                    },
                  },
                  column.label,
                )
              : column.label,
          ),
        ),
        row && el("th", { scope: "col" }, "Actions"),
      ),
    );
  load();
  return {
    load,
    view: el(
      "div",
      {},
      bar,
      count,
      cards
        ? body
        : el(
            "div",
            {
              class: "scroll",
              tabindex: "0",
              role: "region",
              "aria-label": "List",
            },
            el("table", {}, head, body),
          ),
      pages,
    ),
  };
}
