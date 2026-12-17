import { createServerFn } from "@tanstack/react-start";
import { z } from "zod";
import type { Schemas } from "~/shared/api/client";
import { ANONYMOUS, callApi } from "~/shared/api/upstream.server";
import { clearToken, writeToken } from "./session.server";

const Credentials = z.object({
  token: z
    .string()
    .trim()
    .min(1, "Enter your access token")
    .max(500)
    .regex(/^[\x21-\x7e]+$/, "A token has no spaces or special symbols"),
});

export const signIn = createServerFn({ method: "POST" })
  .validator(Credentials)
  .handler(async ({ data }): Promise<{ problem: string | null }> => {
    const response = await callApi("/sign-in", { method: "POST" }, data.token);
    if (response.ok) {
      writeToken(data.token);
      return { problem: null };
    }
    if (response.status === 401) {
      return {
        problem:
          "That token was not accepted. It may be mistyped, replaced or expired.",
      };
    }
    const body = (await response.json().catch(() => null)) as {
      detail?: string;
    } | null;
    return { problem: body?.detail ?? "Sign-in failed. Try again." };
  });

const Invitation = z.object({
  code: z.string().min(20).max(100),
  name: z.string().max(100),
  signedIn: z.boolean(),
});
type Outcome = { problem: string | null; joined: Schemas["Joined"] | null };

/** A new person is signed in at once, and gets the token to keep for next time. */
export const join = createServerFn({ method: "POST" })
  .validator(Invitation)
  .handler(async ({ data }): Promise<Outcome> => {
    const response = await callApi(
      "/join",
      {
        method: "POST",
        headers: new Headers({ "content-type": "application/json" }),
        body: JSON.stringify({ code: data.code, name: data.name }),
      },
      data.signedIn ? undefined : ANONYMOUS,
    );
    const body: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = (body as { detail?: unknown } | null)?.detail;
      const problem =
        typeof detail === "string" ? detail : "Joining failed. Try again.";
      return { problem, joined: null };
    }
    const joined = body as Schemas["Joined"];
    if (joined.token) writeToken(joined.token);
    return { problem: null, joined };
  });

export const signOut = createServerFn({ method: "POST" }).handler(async () => {
  clearToken();
});
