// Signs people in with a code and a proof (PKCE), and calls the API in their name.
const TOKEN = "token";
const PENDING = "sign-in";

const base64url = (bytes) =>
  btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const random = () => base64url(crypto.getRandomValues(new Uint8Array(32)));
const home = () => `${location.origin}/`;

async function addresses() {
  const response = await fetch("/v1/sign-in");
  if (!response.ok) throw new Error("Signing in is not possible at the moment.");
  return response.json();
}

export async function signIn() {
  const where = await addresses();
  const pending = { state: random(), verifier: random() };
  sessionStorage.setItem(PENDING, JSON.stringify(pending));
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(pending.verifier));
  const question = new URLSearchParams({
    client_id: where.client_id,
    response_type: "code",
    response_mode: "query",
    redirect_uri: home(),
    scope: `openid profile ${where.scope}`,
    state: pending.state,
    code_challenge: base64url(new Uint8Array(digest)),
    code_challenge_method: "S256",
  });
  location.assign(`${where.authorization_endpoint}?${question}`);
}

// After the return from signing in the address holds a code. It is changed into a token and removed.
export async function finishSignIn() {
  const given = new URLSearchParams(location.search);
  if (!given.has("code") && !given.has("error")) return;
  history.replaceState(null, "", home());
  const pending = JSON.parse(sessionStorage.getItem(PENDING) ?? "null");
  sessionStorage.removeItem(PENDING);
  if (given.has("error")) throw new Error(given.get("error_description") ?? given.get("error"));
  if (!pending || pending.state !== given.get("state")) throw new Error("This sign-in was not started here.");
  const where = await addresses();
  const response = await fetch(where.token_endpoint, {
    method: "POST",
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: where.client_id,
      code: given.get("code"),
      redirect_uri: home(),
      code_verifier: pending.verifier,
      scope: where.scope,
    }),
  });
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error_description ?? "Signing in failed.");
  sessionStorage.setItem(TOKEN, answer.access_token);
}

export const isSignedIn = () => sessionStorage.getItem(TOKEN) !== null;

export function signOut() {
  sessionStorage.removeItem(TOKEN);
  location.assign(home());
}

// Only to greet the person. What they may see is decided by the server.
export function myName() {
  const payload = sessionStorage.getItem(TOKEN).split(".")[1].replaceAll("-", "+").replaceAll("_", "/");
  const bytes = Uint8Array.from(atob(payload), (letter) => letter.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes)).name;
}

async function call(path, options = {}) {
  const headers = { ...options.headers, Authorization: `Bearer ${sessionStorage.getItem(TOKEN)}` };
  const response = await fetch(path, { ...options, headers });
  if (response.status === 401) {
    sessionStorage.removeItem(TOKEN);
    await signIn();
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem.detail === "string" ? problem.detail : `The server answered ${response.status}.`);
  }
  return response;
}

export const get = async (path) => (await call(path)).json();

// Asks a question and gives every event of the answer as [name, data].
export async function* ask(question, earlier, signal) {
  const response = await call("/v1/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, earlier }),
    signal,
  });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let text = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    text += value;
    const events = text.split(/\r?\n\r?\n/);
    text = events.pop();
    for (const event of events) {
      const lines = event.split(/\r?\n/);
      const field = (name) =>
        lines.filter((line) => line.startsWith(`${name}:`)).map((line) => line.slice(name.length + 1).trimStart());
      const data = field("data").join("\n");
      if (data) yield [field("event")[0] ?? "message", JSON.parse(data)];
    }
  }
}
