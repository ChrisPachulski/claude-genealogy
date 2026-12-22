import parts from "./pages/index.mjs";

const respond = (statusCode, body, headers = {}) => ({
  statusCode,
  headers: { "content-type": "application/json", "cache-control": "private, no-store", ...headers },
  body: typeof body === "string" ? body : JSON.stringify(body),
});

// Netlify leaves sign-up open to anyone by default. Being signed in only proves an invitation while
// sign-up is closed, so the tree stays shut until the site is set to Invite only.
async function inviteOnly(identity) {
  if (!identity?.url) return false;
  try {
    const response = await fetch(`${identity.url}/settings`);
    return response.ok && (await response.json()).disable_signup === true;
  } catch {
    return false;
  }
}

export async function handler(event, context) {
  if (event.httpMethod !== "GET") return respond(405, { error: "method not allowed" }, { allow: "GET" });
  const { user, identity } = context.clientContext ?? {};
  if (!user?.email) return respond(401, { error: "Sign in to see this page." });
  if (!(await inviteOnly(identity))) {
    return respond(503, { error: "This page is closed until this site's registration is set to Invite only." });
  }
  const part = parts[Number(event.queryStringParameters?.part ?? 0)];
  if (part === undefined) return respond(404, { error: "no such part" });
  return respond(200, part, { "content-type": "text/plain; charset=utf-8", "x-parts": String(parts.length) });
}
