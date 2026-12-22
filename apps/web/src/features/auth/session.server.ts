import {
  createCipheriv,
  createDecipheriv,
  createHash,
  randomBytes,
} from "node:crypto";
import {
  deleteCookie,
  getCookie,
  getRequestUrl,
  setCookie,
} from "@tanstack/react-start/server";

/**
 * The API token never reaches page code. The browser holds it only inside an encrypted cookie.
 *
 * Encryption matters even with HttpOnly: cookies ignore the port, so on localhost the browser also
 * sends this cookie to the site under test. That site must not be able to read the API token.
 */
const COOKIE = "bugpilot_session";
// As long as the API keeps a sign-in: SESSION_DAYS in bugpilot_core/accounts.py.
const MAX_AGE_SECONDS = 7 * 24 * 60 * 60;

const processState = globalThis as typeof globalThis & {
  bugpilotSessionSecret?: string;
};

function key() {
  // Without a configured secret, sessions end when the dashboard restarts.
  processState.bugpilotSessionSecret ??= randomBytes(32).toString("hex");
  const secret =
    process.env.WEB_SESSION_SECRET || processState.bugpilotSessionSecret;
  return createHash("sha256").update(secret).digest();
}

function seal(value: string) {
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", key(), iv);
  const body = Buffer.concat([cipher.update(value, "utf8"), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), body]).toString("base64url");
}

function unseal(value: string) {
  try {
    const raw = Buffer.from(value, "base64url");
    const decipher = createDecipheriv(
      "aes-256-gcm",
      key(),
      raw.subarray(0, 12),
      {
        authTagLength: 16,
      },
    );
    decipher.setAuthTag(raw.subarray(12, 28));
    return Buffer.concat([
      decipher.update(raw.subarray(28)),
      decipher.final(),
    ]).toString("utf8");
  } catch {
    return null;
  }
}

const cookieOptions = () =>
  ({
    httpOnly: true,
    sameSite: "strict",
    path: "/",
    secure: getRequestUrl({ xForwardedProto: true }).protocol === "https:",
  }) as const;

export function readToken(): string | null {
  const sealed = getCookie(COOKIE);
  const opened = sealed ? unseal(sealed) : null;
  if (!opened) return null;
  const { token, issuedAt } = JSON.parse(opened) as {
    token: string;
    issuedAt: number;
  };
  return Date.now() - issuedAt < MAX_AGE_SECONDS * 1000 ? token : null;
}

export function writeToken(token: string) {
  setCookie(COOKIE, seal(JSON.stringify({ token, issuedAt: Date.now() })), {
    ...cookieOptions(),
    maxAge: MAX_AGE_SECONDS,
  });
}

export function clearToken() {
  deleteCookie(COOKIE, cookieOptions());
}
