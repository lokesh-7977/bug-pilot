import { CopyButton } from "~/shared/ui/copy-button";
import { Dialog, DialogActions } from "~/shared/ui/dialog";

/** A value that BugPilot does not keep, so it has to be copied now. */
export function ShownOnce({
  value,
  title,
  description,
  onClose,
}: {
  value: string | undefined;
  title: string;
  description: string;
  onClose: () => void;
}) {
  return (
    <Dialog
      open={value !== undefined}
      onOpenChange={onClose}
      title={title}
      description={description}
    >
      <div className="grid gap-4">
        <code className="select-all rounded-md bg-tint p-3 font-mono text-sm [overflow-wrap:anywhere]">
          {value}
        </code>
        <DialogActions>
          <CopyButton value={value ?? ""} label="Copy" />
        </DialogActions>
      </div>
    </Dialog>
  );
}
