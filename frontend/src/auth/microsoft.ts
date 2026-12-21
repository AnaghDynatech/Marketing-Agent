// Microsoft (Entra ID) sign-in in the browser, with MSAL.
//
// Flow: the sign-in page calls startMicrosoftSignIn(), which sends the browser to
// Microsoft (authorization code with PKCE; no client secret anywhere). Microsoft sends
// it back to /login, where finishMicrosoftSignIn() reads the reply and returns
// Microsoft's ID token. AuthContext swaps that token once for the app's own sign-in
// token (POST /auth/microsoft). MSAL keeps nothing afterwards: the app's own token
// is what keeps the person signed in, and signing out of the app is unchanged.
//
// Off until frontend/.env has VITE_ENTRA_TENANT_ID and VITE_ENTRA_CLIENT_ID
// (backend/README.md, "Microsoft sign-in"). MSAL is downloaded only when the
// Microsoft button is pressed or Microsoft has just sent the browser back.

import type { PublicClientApplication } from "@azure/msal-browser";

const TENANT_ID = (import.meta.env.VITE_ENTRA_TENANT_ID ?? "").trim();
const CLIENT_ID = (import.meta.env.VITE_ENTRA_CLIENT_ID ?? "").trim();

/** True when both IDs are set; the sign-in page shows the Microsoft button only then. */
export const microsoftConfigured = Boolean(TENANT_ID && CLIENT_ID);

// "openid" and "profile" give the person's name; "email" asks Microsoft to include it.
const SCOPES = ["openid", "profile", "email"];

let client: Promise<PublicClientApplication> | null = null;
let reply: Promise<string | null> | null = null;

// One MSAL instance for the page, created and initialised on first use.
function msal(): Promise<PublicClientApplication> {
  if (!client) {
    client = import("@azure/msal-browser").then(async ({ PublicClientApplication }) => {
      const app = new PublicClientApplication({
        auth: {
          clientId: CLIENT_ID,
          authority: `https://login.microsoftonline.com/${TENANT_ID}`,
          redirectUri: `${window.location.origin}/login`,
        },
        // Only needed while the browser is away at Microsoft; cleared once the reply is read.
        cache: { cacheLocation: "sessionStorage" },
      });
      await app.initialize();
      return app;
    });
  }
  return client;
}

/** True when the address holds a reply from Microsoft that is still to be read. */
export function hasMicrosoftReply(): boolean {
  return microsoftConfigured && /[#&](code|error)=/.test(window.location.hash);
}

/**
 * Read Microsoft's reply after it sends the browser back, once per page load.
 * Resolves with the ID token, or null when there is no reply to read. Rejects when
 * Microsoft reported a problem, for example when the person cancelled.
 */
export function finishMicrosoftSignIn(): Promise<string | null> {
  if (!microsoftConfigured) return Promise.resolve(null);
  if (!reply) {
    reply = msal().then(async (app) => {
      // The reply always lands on /login, the page the sign-in starts from, so
      // MSAL reads it here instead of moving to another page first.
      const result = await app.handleRedirectPromise({ navigateToLoginRequestUrl: false });
      if (!result) return null;
      // The ID token is all the app needs; keep no Microsoft account or tokens in the browser.
      await app.clearCache().catch(() => undefined);
      return result.idToken || null;
    });
  }
  return reply;
}

/**
 * True when the person stopped the sign-in themselves: Back from Microsoft's page
 * (MSAL's "user_cancelled") or Cancel on it (Microsoft's "cancel" sub-error).
 */
export function isMicrosoftCancel(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const { errorCode, subError } = err as { errorCode?: unknown; subError?: unknown };
  return errorCode === "user_cancelled" || subError === "cancel";
}

/** Send the browser to Microsoft. Only returns (by throwing) when that could not start. */
export async function startMicrosoftSignIn(): Promise<void> {
  // MSAL must have checked for a reply on this page before it starts a new sign-in;
  // this also clears a sign-in left half-way (the person pressed Back at Microsoft).
  await finishMicrosoftSignIn().catch(() => null);
  const app = await msal();
  await app.loginRedirect({ scopes: SCOPES, prompt: "select_account" });
}
