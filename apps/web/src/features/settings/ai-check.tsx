import { useMutation } from "@tanstack/react-query";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Notice } from "~/shared/ui/layout";

/** Free of charge: it only lists the models that the key may use. */
export function AiCheck() {
  const check = useMutation({
    mutationFn: () => unwrap(api.GET("/ai/check")),
  });
  return (
    <div className="grid justify-items-start gap-2">
      <Button
        size="sm"
        pending={check.isPending}
        onClick={() => check.mutate()}
      >
        Check the connection
      </Button>
      {check.error && <Notice tone="error">{check.error.message}</Notice>}
      {check.data && (
        <Notice tone={check.data.works ? "info" : "error"}>
          {check.data.message}
          {!check.data.works && check.data.models.length > 0 && (
            <details className="mt-1">
              <summary className="cursor-pointer">Models you can use</summary>
              <span className="font-mono text-sm">
                {check.data.models.join(", ")}
              </span>
            </details>
          )}
        </Notice>
      )}
    </div>
  );
}
