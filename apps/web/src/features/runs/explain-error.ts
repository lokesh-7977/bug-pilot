/** Errors are stored as "Execution stopped (failure class): ExceptionName". Say what to do instead. */
const BY_CLASS: Record<string, string> = {
  requires_authorization:
    "BugPilot may not open this address. If the site sends visitors to a different address, add that address as the project instead.",
  application_unavailable:
    "The site could not be opened. Check the address, that the site is running and that its security certificate is valid. An app on this computer has to listen on 127.0.0.1: for Vite, start it with --host 127.0.0.1. Then start a new run.",
  requires_human_input:
    "A service refused BugPilot's credentials. An operator has to check them.",
  recoverable:
    "Something kept failing after several tries. Starting a new run may help.",
  non_recoverable:
    "BugPilot hit an unexpected problem. The worker's log has the details.",
};

export function explainError(error: string) {
  const [, failure = ""] = error.match(/\((\w+)\)/) ?? [];
  const advice = BY_CLASS[failure];
  if (!advice) return error;
  return error.startsWith("Planner failed")
    ? `The AI model could not be used: ${error.split("): ")[1]}. ${advice}`.replace(
        "..",
        ".",
      )
    : advice;
}
