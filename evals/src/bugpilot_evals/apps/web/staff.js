const links = [
  ["Dashboard", "/dashboard"],
  ["Employees", "/employees"],
  ["Departments", "/departments"],
  ["Leave requests", "/leave"],
  ["Reports", "/reports"],
];
const path = location.pathname;
if (CONFIG.version === "2") links[1] = ["Staff directory", "/employees"];

const departments = async () =>
  (await api("/api/departments")).data.items.map((item) => item.name);
const managers = async (state) =>
  state.department
    ? (
        await api(
          `/api/managers?department=${encodeURIComponent(state.department)}`,
        )
      ).data.items
    : [];

const employeeFields = [
  { name: "name", label: "Full name", required: true, maxlength: 60 },
  { name: "code", label: "Employee code", required: true },
  { name: "email", label: "Work email", kind: "email", required: true },
  {
    name: "department",
    label: "Department",
    kind: "choice",
    required: true,
    options: departments,
  },
  {
    name: "manager",
    label: "Manager",
    kind: "choice",
    required: true,
    options: managers,
    placeholder: "Select a department first",
    after: "department",
  },
  {
    name: "contract",
    label: "Contract",
    kind: "choice",
    options: ["Permanent", "Temporary"],
  },
  {
    name: "salary",
    label: "Monthly salary",
    kind: "number",
    min: 1,
    max: 100000,
    required: true,
  },
];

function employees() {
  const list = collection({
    source: "/api/employees",
    searchLabel: "Search employees",
    columns: [
      { key: "name", label: "Name", sort: true },
      { key: "code", label: "Code" },
      { key: "department", label: "Department" },
      { key: "salary", label: "Salary", sort: true },
    ],
    filters: [
      { key: "department", label: "Department", options: CONFIG.departments },
    ],
    extra: el(
      "button",
      {
        type: "button",
        class: "main",
        onclick: () =>
          dialog("New employee", async (box, close) => {
            box.append(el("p", { "aria-busy": "true" }, "Loading…"));
            await new Promise((done) => setTimeout(done, 400));
            box.querySelector("[aria-busy]").remove();
            box.append(
              editor({
                label: "Create employee",
                fields: employeeFields,
                state: { contract: "Permanent" },
                send: (state) => api("/api/employees", "POST", state),
                done: () => {
                  say("Done", "Employee created");
                  close();
                  list.load();
                },
              }),
            );
          }),
      },
      "Add employee",
    ),
    row: (item, load) => [
      el("a", { href: `/employees/${item.id}` }, "Details"),
      " ",
      el(
        "button",
        {
          type: "button",
          onclick: () =>
            dialog("Give a role", (box, close) => {
              box.append(
                editor({
                  label: "Save role",
                  state: {},
                  fields: [
                    {
                      name: "role",
                      label: "Role",
                      kind: "choice",
                      required: true,
                      options: ["HR", "Employee"],
                    },
                  ],
                  send: (state) =>
                    api(`/api/employees/${item.id}`, "PATCH", state),
                  done: () => {
                    close();
                    load();
                  },
                }),
              );
            }),
        },
        "Add role",
      ),
    ],
  });
  frame(links, "Employees", list.view);
}

async function employee(id) {
  const { ok, data } = await api(`/api/employees/${id}`);
  if (!ok)
    return frame(
      links,
      "Not found",
      el("p", {}, "This employee does not exist."),
    );
  frame(
    links,
    data.name,
    el("p", {}, `${data.department}, ${data.code}`),
    editor({
      title: "Change this employee",
      label: "Update employee",
      state: { ...data },
      fields: employeeFields.slice(0, 3),
      send: (state) => api(`/api/employees/${id}`, "PATCH", state),
      done: () => say("Done", "Employee updated"),
    }),
  );
}

// A list in a dialog, with a button that opens a second dialog above it.
function locations(box) {
  const rows = el("tbody");
  const search = el("input", {
    type: "search",
    placeholder: "Search locations",
    "aria-label": "Search locations",
    oninput: load,
  });
  async function load() {
    const answer = await api(
      `/api/locations?search=${encodeURIComponent(search.value)}`,
    );
    const items = answer.ok ? answer.data.items : [];
    rows.replaceChildren(
      ...items.map((item) => el("tr", {}, el("td", {}, item.name))),
    );
    if (!items.length)
      rows.append(
        el(
          "tr",
          {},
          el(
            "td",
            {},
            answer.ok ? "No locations found" : "Could not be loaded",
          ),
        ),
      );
  }
  box.append(
    search,
    el(
      "button",
      {
        type: "button",
        onclick: () =>
          dialog("New location", (inner, close) => {
            inner.append(
              editor({
                label: "Save location",
                fields: [{ name: "name", label: "Location", required: true }],
                send: (state) => api("/api/locations", "POST", state),
                done: () => {
                  close();
                  load();
                },
              }),
            );
          }),
      },
      "Add location",
    ),
    el(
      "table",
      {},
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Location"))),
      rows,
    ),
  );
  load();
}

function departmentsPage() {
  const list = collection({
    source: "/api/departments",
    searchLabel: "Search departments",
    columns: [
      { key: "name", label: "Name" },
      { key: "code", label: "Code" },
    ],
    extra: el(
      "button",
      {
        type: "button",
        class: "main",
        onclick: () =>
          dialog("New department", (box, close) => {
            box.append(
              editor({
                label: "Save department",
                fields: [
                  { name: "name", label: "Name", required: true },
                  { name: "code", label: "Code", required: true, quiet: true },
                ],
                send: (state) => api("/api/departments", "POST", state),
                done: () => {
                  close();
                  list.load();
                },
              }),
            );
          }),
      },
      "Add department",
    ),
  });
  list.view.prepend(
    el(
      "button",
      { type: "button", onclick: () => dialog("Locations", locations) },
      "Locations",
    ),
  );
  frame(links, "Departments", list.view);
}

function leave() {
  const list = collection({
    source: "/api/leave",
    searchLabel: "Search requests",
    columns: [
      { key: "reason", label: "Reason" },
      { key: "from", label: "From" },
      { key: "to", label: "To" },
    ],
  });
  frame(
    links,
    "Leave requests",
    el("a", { href: "/leave/new" }, "New request"),
    list.view,
  );
}

function newLeave() {
  frame(
    links,
    "New leave request",
    editor({
      label: "Create request",
      note: "All dates are inclusive.",
      // Suggested values do not make this an existing record.
      state: { reason: "Holiday", place: "Home", days: "2" },
      fields: [
        { name: "reason", label: "Reason", required: true },
        { name: "place", label: "Place" },
        { name: "from", label: "First day", kind: "day", required: true },
        { name: "to", label: "Last day until", kind: "day", required: true },
        {
          name: "days",
          label: "Working days",
          kind: "number",
          min: 1,
          max: 30,
        },
      ],
      send: (state) => api("/api/leave", "POST", state),
      done: () => {
        location.href = "/leave";
      },
    }),
  );
}

function reports() {
  const button = el(
    "button",
    {
      type: "button",
      onclick: () => {
        if (has("broken-button")) CONFIG.missing.total();
        result.textContent = `${CONFIG.departments.length} departments`;
      },
    },
    "Calculate totals",
  );
  const result = el("p", { role: "status" });
  frame(
    links,
    "Reports",
    el("div", { class: "bar" }, button),
    result,
    has("missing-label")
      ? el("input", { type: "text", name: "q" })
      : el(
          "label",
          {},
          "Title of the report",
          el("input", { type: "text", name: "q" }),
        ),
    el(
      "p",
      { class: has("faint-text") ? "faint" : "" },
      "Numbers are updated every night.",
    ),
    has("wide-page") &&
      el("div", { class: "wide" }, "Yearly overview of all departments"),
    has("dead-link") && el("a", { href: "/reports/archive" }, "Older reports"),
  );
}

function signIn() {
  const result = el("p", { role: "alert" });
  const form = el(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        const answer = await api("/api/sign-in", "POST", {
          user: form.user.value,
          password: form.password.value,
        });
        if (answer.ok) location.href = "/dashboard";
        else result.textContent = "The user name or the password is wrong";
      },
    },
    el(
      "label",
      {},
      "User name",
      el("input", { name: "user", required: true, autocomplete: "username" }),
    ),
    el(
      "label",
      {},
      "Password",
      el("input", {
        name: "password",
        type: "password",
        required: true,
        autocomplete: "current-password",
      }),
    ),
    el("button", { class: "main" }, "Sign in"),
  );
  root.replaceChildren(el("main", {}, el("h1", {}, "Sign in"), form, result));
  document.title = `Sign in - ${CONFIG.title}`;
}

async function start() {
  if (CONFIG.login) {
    const me = await api("/api/me");
    if (!me.ok) {
      if (path !== "/") {
        location.href = "/";
        return;
      }
      return signIn();
    }
    links.push([`${me.data.name} (${me.data.role})`, "/dashboard"]);
  }
  if (path === "/employees") employees();
  else if (path.startsWith("/employees/")) await employee(path.split("/")[2]);
  else if (path === "/departments") departmentsPage();
  else if (path === "/leave") leave();
  else if (path === "/leave/new") newLeave();
  else if (path === "/reports") reports();
  else
    frame(
      links,
      "Dashboard",
      el("p", {}, "Welcome to the employee management."),
    );
}
start();
