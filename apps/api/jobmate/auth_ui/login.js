"use strict";

const by = (id) => document.getElementById(id);
const THEMES = ["auto", "light", "dark"];
const THEME_LABELS = { auto: "Theme: Auto", light: "Theme: Light", dark: "Theme: Dark" };

function applyTheme(mode) {
  const chosen = THEMES.includes(mode) ? mode : "auto";
  if (chosen === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = chosen;
  const button = by("theme-toggle");
  if (button) button.textContent = THEME_LABELS[chosen];
}

try {
  applyTheme(localStorage.getItem("jobmate-theme") || "auto");
} catch {
  applyTheme("auto");
}

by("theme-toggle")?.addEventListener("click", () => {
  let current = "auto";
  try { current = localStorage.getItem("jobmate-theme") || "auto"; } catch {}
  const next = THEMES[(THEMES.indexOf(current) + 1) % THEMES.length];
  try { localStorage.setItem("jobmate-theme", next); } catch {}
  applyTheme(next);
});

const guest = by("guest");
const signedIn = by("signed-in");
const notice = by("notice");
const query = new URLSearchParams(window.location.search);
const accountMode = query.get("account") === "1";
const postingHandoff = window.location.hash;
let authMode = "signin";
let status;

function workspaceDestination() {
  return "/workspace/" + (postingHandoff.startsWith("#save-posting?") && postingHandoff.length <= 9500 ? postingHandoff : "");
}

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

function setAuthMode(nextMode) {
  authMode = nextMode === "signup" ? "signup" : "signin";
  const isSignup = authMode === "signup";
  by("tab-signin")?.classList.toggle("is-active", !isSignup);
  by("tab-signin")?.setAttribute("aria-selected", String(!isSignup));
  by("tab-signup")?.classList.toggle("is-active", isSignup);
  by("tab-signup")?.setAttribute("aria-selected", String(isSignup));
  if (by("register-name-field")) by("register-name-field").hidden = !isSignup;
  if (by("register-confirm-field")) by("register-confirm-field").hidden = !isSignup;
  if (by("register-confirm")) by("register-confirm").required = isSignup;
  if (by("login-password")) {
    by("login-password").autocomplete = isSignup ? "new-password" : "current-password";
    by("login-password").minLength = isSignup ? 12 : 1;
  }
  if (by("submit-auth-label")) {
    by("submit-auth-label").textContent = isSignup ? "Create workspace & enter" : "Enter live workspace";
  }
  if (by("title")) by("title").textContent = isSignup ? "Create account" : "Sign in";
  message();
}

function show(view) {
  guest.hidden = view !== "guest";
  signedIn.hidden = view !== "owner";
  by("title").textContent = view === "owner" ? "Workspace session" : (authMode === "signup" ? "Create account" : "Sign in");
  if (by("subtitle")) {
    by("subtitle").textContent = view === "owner"
      ? "Manage active sessions and connected Google identity."
      : "One-click Google Sign-In auto-provisions your private real-time workspace.";
  }
}

async function probeHealth() {
  const pill = by("live-pill");
  const text = by("live-pill-text");
  if (!pill || !text) return;
  const started = performance.now();
  try {
    const res = await fetch("/healthz", { cache: "no-store" });
    const ms = Math.max(1, Math.round(performance.now() - started));
    if (res.ok) {
      pill.classList.remove("is-offline");
      text.textContent = `System Live · ${ms}ms`;
      if (by("metric-ws")) by("metric-ws").textContent = `${ms}ms WS`;
      return;
    }
  } catch {}
  pill.classList.add("is-offline");
  text.textContent = "Reconnecting…";
  if (by("metric-ws")) by("metric-ws").textContent = "Syncing";
}

function policyDescription(policy) {
  const mode = policy?.mode || "owner_only";
  if (mode === "open_google") {
    return "Instant Google Sign-In: any verified Google account provisions an isolated real-time workspace automatically.";
  }
  if (mode === "domain_only") {
    const domain = policy?.allowed_domain ? `@${policy.allowed_domain}` : "your organization domain";
    return `Organization SSO: restricted to verified ${domain} Google accounts.`;
  }
  if (mode === "invite_only") {
    return "Organization SSO: restricted to approved Google emails.";
  }
  return "Administrator-only workspace access is active.";
}

function updateLiveTelemetry(data) {
  const t = data?.telemetry || {};
  if (by("metric-jobs")) by("metric-jobs").textContent = typeof t.live_jobs === "number" ? t.live_jobs.toLocaleString() : "Live";
  if (by("metric-boards")) by("metric-boards").textContent = typeof t.boards_enabled === "number" ? `${t.boards_enabled} feeds` : "Active";
}

async function refresh() {
  status = await api("/api/auth/status");
  updateLiveTelemetry(status);
  const owner = status.owner;
  if (owner && !accountMode && !query.get("session") && !query.get("auth")) {
    window.location.replace(workspaceDestination());
    return;
  }
  if (!owner) {
    by("google").hidden = !status.google_sign_in;
    if (by("card-kicker")) by("card-kicker").textContent = "Real-Time Workspace";
    if (by("google-policy-note")) {
      const showPolicy = Boolean(status.google_sign_in);
      by("google-policy-note").hidden = !showPolicy;
      if (showPolicy) by("google-policy-note").textContent = policyDescription(status.auth_policy);
    }
    if (by("sso-divider")) {
      by("sso-divider").hidden = !status.google_sign_in;
    }
    if (by("auth-tabs")) {
      by("auth-tabs").hidden = !status.registration_enabled;
      if (!status.registration_enabled && authMode === "signup") setAuthMode("signin");
    }
    show("guest");
    return;
  }
  by("owner-email").textContent = owner.email;
  if (by("card-kicker")) {
    by("card-kicker").textContent = owner.role === "admin" ? "Admin Session" : "Member Session";
  }
  by("auth-methods").textContent = [
    owner.role === "admin" ? "Admin" : "Member",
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

by("tab-signin")?.addEventListener("click", () => setAuthMode("signin"));
by("tab-signup")?.addEventListener("click", () => setAuthMode("signup"));

by("login").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  act(by("submit-auth-btn") || form.querySelector("button[type='submit']"), async () => {
    const raw = Object.fromEntries(new FormData(form));
    const isSignup = authMode === "signup";
    if (isSignup) {
      if ((raw.password || "").length < 12) throw new Error("Use at least 12 characters for your password.");
      if (raw.password !== raw.confirmation) throw new Error("Passwords do not match.");
      await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email: raw.email,
          password: raw.password,
          display_name: raw.display_name || "",
        }),
      });
    } else {
      await api("/api/session", {
        method: "POST",
        body: JSON.stringify({ email: raw.email, password: raw.password }),
      });
    }
    window.location.assign(workspaceDestination());
  });
});

for (const id of ["google", "link"]) {
  const button = by(id);
  button?.addEventListener("click", () => act(button, async () => {
    const { url } = await api("/api/auth/google/start", { method: "POST" });
    window.location.assign(url);
  }));
}

by("password-visibility")?.addEventListener("click", () => {
  const field = by("login-password");
  const shown = field.type === "password";
  field.type = shown ? "text" : "password";
  by("password-visibility").setAttribute("aria-pressed", String(shown));
  by("password-visibility").textContent = shown ? "Hide" : "Show";
});

by("logout-others")?.addEventListener("click", () => act(by("logout-others"), async () => {
  const { revoked } = await api("/api/session/others", { method: "DELETE" });
  message(revoked ? "Signed out " + revoked + " other session" + (revoked === 1 ? "." : "s.") : "No other active sessions.");
}));

by("logout")?.addEventListener("click", () => act(by("logout"), async () => {
  await api("/api/session", { method: "DELETE" });
  window.location.replace("/?session=signed-out");
}));

const workspaceLink = by("workspace-link");
if (workspaceLink && postingHandoff.startsWith("#save-posting?") && postingHandoff.length <= 9500) {
  workspaceLink.hash = postingHandoff;
}

const callback = query.get("auth");
if (query.get("session") === "signed-out") {
  window.history.replaceState(null, "", "/");
  message("You’ve been signed out.");
}
if (callback) {
  const reason = query.get("reason");
  window.history.replaceState(null, "", "/");
  if (callback === "failed") {
    const reasons = {
      missing_cookie: "Google callback cookie was not retained across redirect (embedded tabs can isolate cookies). Open http://127.0.0.1:18080/ in a standard Chrome/Edge window and retry.",
      flow_expired: "This Google sign-in attempt expired or belonged to an older tab. Click Continue with Google again.",
      exchange_failed: "Google token exchange failed. Confirm the Client Secret and Redirect URI (http://127.0.0.1:18080/api/auth/google/callback) match Google Cloud.",
      password_window_expired: "Your 5-minute password check expired before Google completed. Sign out, sign in with your password, and link Google immediately.",
      provider_error: "Google sign-in was cancelled or denied at the consent screen.",
      policy_blocked: "Your Google email is not permitted by this organization’s access policy. Ask the workspace admin to invite your email or allow your domain.",
    };
    message(reasons[reason] || "Google sign-in could not be completed. Confirm you selected a valid Google account.");
  }
}

refresh().catch((error) => message(error.message));
probeHealth();
setInterval(() => {
  probeHealth();
  api("/api/auth/status").then(updateLiveTelemetry).catch(() => {});
}, 15000);
