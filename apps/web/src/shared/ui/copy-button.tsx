import { Check, Copy, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { copyText } from "~/shared/lib/clipboard";
import { Button } from "./button";

const RESULT = {
  copied: { icon: Check, label: "Copied" },
  refused: { icon: TriangleAlert, label: "Not copied. Select the text" },
};

export function CopyButton({
  value,
  label,
  onCopied,
}: {
  value: string;
  label: string;
  onCopied?: () => void;
}) {
  const [result, setResult] = useState<keyof typeof RESULT | null>(null);
  const { icon: Icon, label: shown } = result
    ? RESULT[result]
    : { icon: Copy, label };
  return (
    <Button
      size="sm"
      onClick={async () => {
        const copied = await copyText(value);
        setResult(copied ? "copied" : "refused");
        setTimeout(() => setResult(null), copied ? 2000 : 6000);
        if (copied) onCopied?.();
      }}
    >
      <Icon aria-hidden />
      <span aria-live="polite">{shown}</span>
    </Button>
  );
}
