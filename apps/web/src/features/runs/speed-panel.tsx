import type { Schemas } from "~/shared/api/client";
import {
  formatMilliseconds,
  formatNumber,
  pagePath,
} from "~/shared/lib/format";
import { Panel, PanelHeader, Table, Td, Th } from "~/shared/ui/layout";

/** Above the same limits, the audit also reports a finding. */
const slow = (value: boolean) => (value ? "font-medium text-fail-ink" : "");

export function SpeedPanel({ pages }: { pages: Schemas["PageSpeed"][] }) {
  return (
    <Panel>
      <PanelHeader
        title="Page speed"
        description="One load of each page, measured on the machine that ran BugPilot. Visitors with other devices and connections see other numbers."
      />
      <Table>
        <thead>
          <tr>
            <Th>Page</Th>
            <Th>Main content shown</Th>
            <Th>Server answer</Th>
            <Th>Layout shift</Th>
            <Th>Size</Th>
            <Th>Slowest request</Th>
          </tr>
        </thead>
        <tbody>
          {pages.map((page) => (
            <tr key={page.page_url}>
              <Td className="font-mono text-sm">{pagePath(page.page_url)}</Td>
              <Td className={slow((page.largest_paint_ms ?? 0) > 4000)}>
                {page.largest_paint_ms === null
                  ? "Not measured"
                  : formatMilliseconds(page.largest_paint_ms)}
              </Td>
              <Td className={slow(page.first_byte_ms > 1800)}>
                {formatMilliseconds(page.first_byte_ms)}
              </Td>
              <Td className={slow(page.layout_shift > 0.25)}>
                {page.layout_shift.toFixed(2)}
              </Td>
              <Td>
                {formatNumber(Math.round(page.bytes / 1000))} kB in{" "}
                {formatNumber(page.requests)} requests
              </Td>
              <Td className="[overflow-wrap:anywhere]">
                {page.slowest[0]
                  ? `${pagePath(page.slowest[0].url)}, ${formatMilliseconds(page.slowest[0].ms)}`
                  : "None"}
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Panel>
  );
}
