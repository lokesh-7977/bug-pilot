import { createServerFn } from "@tanstack/react-start";
import { z } from "zod";
import type { Schemas } from "~/shared/api/client";
import { ANONYMOUS, callApi } from "~/shared/api/upstream.server";
import { clearToken, writeToken } from "./session.server";

/** What page code learns. The token itself stays on the server, in the encrypted cookie. */
type Entered = { problem: string | null };

const text = (max: number) => z.string().min(1).max(max);
const email = z.string().trim().min(3).max(254);
const password = text(200);

function send(path: string, body: unknown, signedIn = false) {
  return callApi(
    path,
    {
      method: "POST",
      headers: new Headers({ "content-type": "application/json" }),
      body: JSON.stringify(body),
    },
    signedIn ? undefined : ANONYMOUS,
  );
}

/** The API answers with a sentence, or with a list of fields that have the wrong form. */
async function problemOf(response: Response) {
  const body = (await response.json().catch(() => null)) as {
    detail?: string | { msg?: string }[];
  } | null;
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  const first = detail?.[0]?.msg?.replace(/^Value error, /, "");
  return first ?? "That did not work. Try again.";
}

async function enter(path: string, body: unknown): Promise<Entered> {
  const response = await send(path, body);
  if (!response.ok) return { problem: await problemOf(response) };
  writeToken(((await response.json()) as Schemas["SignedIn"]).token);
  return { problem: null };
}

export const signIn = createServerFn({ method: "POST" })
  .validator(z.object({ email, password }))
  .handler(({ data }) => enter("/sign-in", data));

/** True until the operator made the first account. */
export const needsSetup = createServerFn({ method: "GET" }).handler(
  async (): Promise<boolean> => {
    const response = await callApi("/setup", {}, ANONYMOUS);
    if (!response.ok) return false;
    return ((await response.json()) as Schemas["SetupState"]).needed;
  },
);

export const setUp = createServerFn({ method: "POST" })
  .validator(z.object({ name: text(100), email, password }))
  .handler(({ data }) => enter("/setup", data));

export const choosePassword = createServerFn({ method: "POST" })
  .validator(z.object({ code: z.string().min(20).max(100), password }))
  .handler(({ data }) => enter("/password", data));

const Invitation = z.object({
  code: z.string().min(20).max(100),
  name: z.string().max(100),
  email: z.string().max(254),
  password: z.string().max(200),
  signedIn: z.boolean(),
});

/** A new person is signed in at once. */
export const join = createServerFn({ method: "POST" })
  .validator(Invitation)
  .handler(async ({ data: { signedIn, ...data } }): Promise<Entered> => {
    const response = await send("/join", data, signedIn);
    if (!response.ok) return { problem: await problemOf(response) };
    const { token } = (await response.json()) as Schemas["Joined"];
    if (token) writeToken(token);
    return { problem: null };
  });

export const signOut = createServerFn({ method: "POST" }).handler(async () => {
  // Also ends it in the API, so that a copy of the cookie is worth nothing.
  await callApi("/sign-out", { method: "POST" });
  clearToken();
});
