"use strict";

const by = (id) => document.getElementById(id);
const guest = by("guest");
const setup = by("setup");
const signedIn = by("signed-in");
const notice = by("notice");
let status;

function message(text = "") {
  notice.textContent = text;
}

async function api(path, options = {}) {
  const init = { credentials: "same-origin", ...options };
  if (init.body) init.headers = { "Content-Type": "application/json" };
  const response = await fetch(path, init);
  if (response.status === 204) return null;
  const body = await response.json();
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : "Check the form and try again.");
  }
  return body;
}

function show(view) {
  guest.hidden = view !== "guest";
  setup.hidden = view !== "setup";
  signedIn.hidden = view !== "owner";
  by("title").textContent = { guest: "Sign in", setup: "Create owner account", owner: "You’re signed in" }[view];
}

async function refresh() {
  status = await api("/api/auth/status");
  const owner = status.owner;
  if (!owner) {
    by("show-setup").hidden = !status.setup_available;
    by("google").hidden = !status.google_sign_in;
    show("guest");
    return;
  }
  by("owner-email").textContent = owner.email;
  by("auth-methods").textContent = [
    owner.has_password ? "Password" : "", owner.google_linked ? "Google" : ""
  ].filter(Boolean).join(" · ");
  by("local-docs").hidden = !status.local_docs;
  by("connect-hint").hidden = !status.google_enabled || owner.google_linked || owner.fresh_password;
  by("link").hidden = !status.google_enabled || owner.google_linked || !owner.fresh_password;
  show("owner");
}

async function act(button, action) {
  button.disabled = true;
  message();
  try {
    await action();
  } catch (error) {
    message(error.message || "Unable to complete this request.");
  } finally {
    button.disabled = false;
  }
}

for (const [id, path] of [["login", "/api/session"], ["setup-form", "/api/auth/setup"]]) {
  by(id).addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    act(form.querySelector("button"), async () => {
      const { confirmation, ...data } = Object.fromEntries(new FormData(form));
      if (confirmation !== undefined && data.password !== confirmation) throw new Error("Passwords do not match.");
      await api(path, { method: "POST", body: JSON.stringify(data) });
      form.reset();
      by("login-password").type = "password";
      by("password-visibility").setAttribute("aria-pressed", "false");
      by("password-visibility").textContent = "Show";
      await refresh();
      by("workspace-link").focus();
    });
  });
}

for (const id of ["google", "link"]) {
  const button = by(id);
  button.addEventListener("click", () => act(button, async () => {
    const { url } = await api("/api/auth/google/start", { method: "POST" });
    window.location.assign(url);
  }));
}

by("password-visibility").addEventListener("click", () => {
  const field = by("login-password");
  const shown = field.type === "password";
  field.type = shown ? "text" : "password";
  by("password-visibility").setAttribute("aria-pressed", String(shown));
  by("password-visibility").textContent = shown ? "Hide" : "Show";
});

by("logout-others").addEventListener("click", () => act(by("logout-others"), async () => {
  const { revoked } = await api("/api/session/others", { method: "DELETE" });
  message(revoked ? "Signed out " + revoked + " other session" + (revoked === 1 ? "." : "s.") : "No other active sessions.");
}));

by("logout").addEventListener("click", () => act(by("logout"), async () => {
  await api("/api/session", { method: "DELETE" });
  window.location.replace("/?session=signed-out");
}));
by("show-setup").addEventListener("click", () => { message(); show("setup"); by("setup-form").elements.email.focus(); });
by("back").addEventListener("click", () => { message(); by("setup-form").reset(); show("guest"); });

const postingHandoff = window.location.hash;
const workspaceLink = by("workspace-link");
if (workspaceLink && postingHandoff.startsWith("#save-posting?") && postingHandoff.length <= 9500) {
  workspaceLink.hash = postingHandoff;
}

const query = new URLSearchParams(window.location.search);
const callback = query.get("auth");
if (query.get("session") === "signed-out") {
  window.history.replaceState(null, "", "/");
  message("You’ve been signed out.");
}
if (callback) {
  window.history.replaceState(null, "", "/");
  if (callback === "failed") message("Google sign-in could not be completed. Confirm you selected the configured Google account.");
}
refresh().catch((error) => message(error.message));
