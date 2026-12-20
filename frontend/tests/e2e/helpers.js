export const API = "http://127.0.0.1:5000/api";
export const PASSWORD = "E2ePassword!123";
export const SHARED_EMAIL = "e2e-shared@example.com";

const tokenCache = new Map();

export function authHeaders(token) {
  return { Authorization: `Bearer ${token}` };
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Register a test user, or log in when it already exists.
 * Tokens are cached per email and 429 responses (auth is rate limited to
 * 5/minute) are retried once after the window resets.
 */
export async function getToken(request, email = SHARED_EMAIL) {
  if (tokenCache.has(email)) return tokenCache.get(email);

  const credentials = {
    name: "E2E User",
    email,
    password: PASSWORD,
  };

  const postWithRetry = async (url, data) => {
    let response = await request.post(url, { data });
    if (response.status() === 429) {
      await wait(61000);
      response = await request.post(url, { data });
    }
    return response;
  };

  const registered = await postWithRetry(`${API}/auth/register`, credentials);
  let token;

  if (registered.status() === 409) {
    const login = await postWithRetry(`${API}/auth/login`, {
      email,
      password: PASSWORD,
    });
    const body = await login.json();
    token = body.access_token || body.token;
  } else {
    const body = await registered.json();
    token = body.access_token || body.token;
  }

  tokenCache.set(email, token);
  return token;
}

/** Seed the JWT into localStorage, then open the agents workspace. */
export async function openAgents(page, token) {
  await page.addInitScript((value) => {
    window.localStorage.setItem("access_token", value);
  }, token);
  await page.goto("/agents");
}

export async function createKnowledgeBase(request, token, name) {
  const response = await request.post(`${API}/knowledge-bases`, {
    headers: authHeaders(token),
    data: { name },
  });
  const body = await response.json();
  return body.knowledge_base?.id;
}

export async function createConversation(request, token) {
  const response = await request.post(`${API}/conversations`, {
    headers: authHeaders(token),
    data: {},
  });
  const body = await response.json();
  return body.conversation?.id || body.id;
}
