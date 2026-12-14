import { windowFetch, newWindowSession } from "./session.js?v=2";
const id = new URLSearchParams(location.search).get("id");
const login = document.getElementById("login");
const consent = document.getElementById("consent");
const error = document.getElementById("error");

async function request(path, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
  const response = await windowFetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "Požadavek se nepodařilo dokončit.");
  return result;
}

function showUser(user) {
  login.hidden = !!user;
  consent.hidden = !user;
  if (user) document.getElementById("account").textContent = user.login;
}

async function act(button, action) {
  error.hidden = true;
  if (button) button.disabled = true;
  try {
    await action();
  } catch (issue) {
    error.textContent = issue.message;
    error.hidden = false;
  } finally {
    if (button) button.disabled = false;
  }
}

login.addEventListener("submit", event => {
  event.preventDefault();
  act(event.submitter, async () => {
    const data = Object.fromEntries(new FormData(login));
    newWindowSession();
    const result = await request("/auth/login", data);
    login.reset();
    showUser(result.user);
  });
});

for (const name of ["allow", "deny"]) {
  const button = document.getElementById(name);
  button.addEventListener("click", () => act(button, async () => {
    const result = await request("/auth/codex-consent", { id, allow: name === "allow" });
    location.replace(result.redirect);
  }));
}

act(null, async () => {
  if (!id) throw new Error("Žádost o propojení chybí. Otevřete propojení znovu v Codexu.");
  showUser((await request("/auth/session")).user);
});
