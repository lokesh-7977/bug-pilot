import { plural } from "~/shared/lib/format";
import { Table, Td, Th } from "~/shared/ui/layout";
import { statusLook } from "~/shared/ui/status";
import { type EntityField, type Fact, spoken } from "./queries";

const listed = (value: unknown) => (Array.isArray(value) ? value : []);

/** What a claim says beyond its name. Each kind has its own shape. */
export function FactSummary({ fact }: { fact: Fact }) {
  const { data, counts } = fact;
  switch (fact.kind) {
    case "conflict":
      return (
        <dl className="grid max-w-xl gap-x-6 gap-y-1 sm:grid-cols-2">
          {listed(data.sides).map((side: { says: string; value: string }) => (
            <div key={side.says} className="rounded-md bg-tint px-3 py-2">
              <dt className="text-sm text-ink-3">{side.says}</dt>
              <dd className="font-mono">{side.value}</dd>
            </div>
          ))}
        </dl>
      );
    case "gap":
      return (
        <>
          <p className="max-w-prose text-ink-2">{String(data.why ?? "")}</p>
          <Items items={listed(data.items)} />
        </>
      );
    case "feature":
      return (
        <p className="text-ink-2">
          {[
            listed(data.screens).length > 0 &&
              plural(listed(data.screens).length, "page or form", "pages"),
            listed(data.endpoints).length > 0 &&
              plural(listed(data.endpoints).length, "endpoint"),
            listed(data.rules).length > 0
              ? plural(listed(data.rules).length, "rule")
              : "no rules",
            Number(counts.parts) > 0 &&
              `${counts.tested} of ${counts.parts} parts have a saved test`,
          ]
            .filter(Boolean)
            .join(", ")}
        </p>
      );
    case "entity":
      return (
        <details>
          <summary className="cursor-pointer text-ink-2">
            {plural(listed(data.fields).length, "field")}
            {fact.links.length > 0 &&
              `, ${fact.links.map((link) => link.relation).join(", ")}`}
          </summary>
          <EntityFields fields={listed(data.fields)} />
        </details>
      );
    case "rule":
      return data.stated && data.text !== fact.name ? (
        <p className="max-w-prose text-ink-2">{String(data.text)}</p>
      ) : null;
    case "role":
      return listed(data.rules).length > 0 ? (
        <p className="text-ink-2">
          Named in {listed(data.rules).join(", ")}
          {data.login ? ". BugPilot has a login" : ""}
        </p>
      ) : data.login ? (
        <p className="text-ink-2">BugPilot has a login for this role</p>
      ) : null;
    case "persona":
      return <Items items={listed(data.goals)} />;
    case "workflow":
      return (
        <p className="text-ink-2">
          <span className="font-mono text-sm">{String(data.page)}</span>
          {counts.last_result
            ? `, last result: ${statusLook(String(counts.last_result)).label.toLowerCase()}`
            : ""}
          {listed(data.needs).length > 0 &&
            `, needs ${listed(data.needs).join(", ")} first`}
        </p>
      );
    case "integration":
      return (
        <p className="text-ink-2">
          {data.why
            ? String(data.why)
            : `${plural(Number(data.endpoints), "endpoint")}, ${data.secured} need a login`}
        </p>
      );
  }
  return null;
}

const SHORT = 6;

function Items({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  const list = (part: string[]) => (
    <ul className="grid list-disc gap-0.5 pl-5 text-ink-2 marker:text-ink-3">
      {part.map((item) => (
        <li key={item} className="[overflow-wrap:anywhere]">
          {item}
        </li>
      ))}
    </ul>
  );
  if (items.length <= SHORT) return list(items);
  return (
    <details>
      <summary className="cursor-pointer text-ink-2">
        {items.slice(0, 3).join(", ")} and {items.length - 3} more
      </summary>
      {list(items)}
    </details>
  );
}

function EntityFields({ fields }: { fields: EntityField[] }) {
  return (
    <Table className="mt-2 max-w-2xl">
      <thead>
        <tr>
          <Th className="pl-0">Field</Th>
          <Th>Type</Th>
          <Th>Limits the app showed</Th>
        </tr>
      </thead>
      <tbody>
        {fields.map((item) => (
          <tr key={item.name}>
            <Td className="py-1.5 pl-0">{item.name}</Td>
            <Td className="py-1.5">{item.kind}</Td>
            <Td className="py-1.5">{spoken(item) || "None"}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
