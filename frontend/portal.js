(() => {
  "use strict";

  const cfg = window.APP_CONFIG;
  const $ = (id) => document.getElementById(id);
  const CRITERIA = [
    ["story", "Story"],
    ["direction", "Direction"],
    ["craft", "Craft"],
    ["impact", "Impact"],
  ];

  // Build DOM nodes with textContent only, so submitted text can never run as HTML.
  function h(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    for (const child of children.flat()) {
      if (child == null) continue;
      node.append(child.nodeType ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function say(id, text, kind) {
    const el = $(id);
    el.textContent = text;
    el.className = "msg" + (kind ? " " + kind : "");
  }

  if (!cfg) {
    say("login-msg", "This site is not configured yet (config.js is missing).", "error");
    return;
  }
  $("event-name").textContent = cfg.eventName || "Film festival";

  // ---------------------------------------------------------------- auth ---
  const COGNITO = "https://cognito-idp." + cfg.region + ".amazonaws.com/";
  const store = {
    get: () => JSON.parse(sessionStorage.getItem("session") || "null"),
    set: (value) => sessionStorage.setItem("session", JSON.stringify(value)),
    clear: () => sessionStorage.removeItem("session"),
  };
  let pendingChallenge = null;

  async function cognito(target, body) {
    const res = await fetch(COGNITO, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Target": "AWSCognitoIdentityProviderService." + target,
      },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message || "Sign-in failed.");
    return data;
  }

  function decodeToken(token) {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload));
  }

  function saveTokens(result, previous) {
    const claims = decodeToken(result.IdToken);
    store.set({
      idToken: result.IdToken,
      refreshToken: result.RefreshToken || (previous && previous.refreshToken),
      expiresAt: claims.exp * 1000,
      email: claims.email,
      groups: claims["cognito:groups"] || [],
    });
  }

  async function currentSession() {
    const session = store.get();
    if (!session) return null;
    if (Date.now() < session.expiresAt - 60000) return session;
    try {
      const data = await cognito("InitiateAuth", {
        AuthFlow: "REFRESH_TOKEN_AUTH",
        ClientId: cfg.clientId,
        AuthParameters: { REFRESH_TOKEN: session.refreshToken },
      });
      saveTokens(data.AuthenticationResult, session);
      return store.get();
    } catch {
      store.clear();
      return null;
    }
  }

  async function api(path, options = {}) {
    const session = await currentSession();
    if (!session) throw new Error("Your session expired. Please sign in again.");
    const res = await fetch(cfg.apiUrl + path, {
      ...options,
      headers: { "Content-Type": "application/json", Authorization: session.idToken },
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.error || "Request failed (" + res.status + ").");
    return body;
  }

  $("login").addEventListener("submit", async (event) => {
    event.preventDefault();
    say("login-msg", "Signing in...");
    const username = $("login-email").value.trim();
    try {
      const data = await cognito("InitiateAuth", {
        AuthFlow: "USER_PASSWORD_AUTH",
        ClientId: cfg.clientId,
        AuthParameters: { USERNAME: username, PASSWORD: $("login-password").value },
      });
      $("login-password").value = "";
      if (data.ChallengeName === "NEW_PASSWORD_REQUIRED") {
        pendingChallenge = { username, session: data.Session };
        $("login").classList.add("hidden");
        $("newpass").classList.remove("hidden");
        return;
      }
      saveTokens(data.AuthenticationResult);
      say("login-msg", "");
      start();
    } catch (err) {
      say("login-msg", err.message, "error");
    }
  });

  $("newpass").addEventListener("submit", async (event) => {
    event.preventDefault();
    say("newpass-msg", "Saving...");
    try {
      const data = await cognito("RespondToAuthChallenge", {
        ChallengeName: "NEW_PASSWORD_REQUIRED",
        ClientId: cfg.clientId,
        Session: pendingChallenge.session,
        ChallengeResponses: { USERNAME: pendingChallenge.username, NEW_PASSWORD: $("new-password").value },
      });
      $("new-password").value = "";
      pendingChallenge = null;
      saveTokens(data.AuthenticationResult);
      $("newpass").classList.add("hidden");
      start();
    } catch (err) {
      say("newpass-msg", err.message, "error");
    }
  });

  $("signout").addEventListener("click", () => {
    store.clear();
    location.reload();
  });

  // ------------------------------------------------------------- films ---
  function scoreForm(film) {
    const outputs = {};
    const inputs = {};
    const fields = CRITERIA.map(([key, label]) => {
      inputs[key] = h("input", { type: "range", min: "1", max: "10", value: "5", id: film.submissionId + "-" + key, "aria-label": label });
      outputs[key] = h("output", { for: film.submissionId + "-" + key }, "5");
      inputs[key].addEventListener("input", () => (outputs[key].textContent = inputs[key].value));
      return h("div", {}, h("label", { for: film.submissionId + "-" + key }, label), inputs[key], outputs[key]);
    });
    const comment = h("textarea", { maxlength: "500", placeholder: "Optional notes for the organisers", "aria-label": "Comment" });
    const status = h("p", { class: "msg", role: "status" });
    const save = h("button", { type: "button" }, film.scoredByMe ? "Update score" : "Save score");

    save.addEventListener("click", async () => {
      save.disabled = true;
      status.className = "msg";
      status.textContent = "Saving...";
      try {
        const scores = Object.fromEntries(CRITERIA.map(([key]) => [key, Number(inputs[key].value)]));
        await api("/scores", {
          method: "POST",
          body: JSON.stringify({ submissionId: film.submissionId, scores, comment: comment.value }),
        });
        status.className = "msg ok";
        status.textContent = "Score saved.";
        save.textContent = "Update score";
      } catch (err) {
        status.className = "msg error";
        status.textContent = err.message;
      } finally {
        save.disabled = false;
      }
    });

    return h("div", {}, h("div", { class: "scores" }, fields), comment, h("p", {}, save), status);
  }

  function filmCard(film, isAdmin) {
    const slot = h("div");
    const watch = h("button", { type: "button", class: "ghost" }, "Watch");
    watch.addEventListener("click", async () => {
      watch.disabled = true;
      try {
        const { url } = await api("/submissions/" + encodeURIComponent(film.submissionId) + "/video");
        slot.replaceChildren(h("video", { src: url, controls: "", preload: "metadata" }));
        watch.remove();
      } catch (err) {
        say("app-msg", err.message, "error");
        watch.disabled = false;
      }
    });

    const meta = isAdmin
      ? film.category + " - " + film.teamName + " (" + film.teamSize + ") - " + film.email + " - " + film.judgeCount + " judge(s)"
      : film.category;

    return h(
      "article",
      { class: "card" },
      h("div", { class: "film-head" },
        h("h3", {}, film.filmTitle),
        h("span", { class: "badge" + (film.scoredByMe ? " done" : "") }, film.status === "RECEIVED" ? (film.scoredByMe ? "Scored" : "To score") : "Upload pending")),
      h("p", { class: "meta" }, meta),
      slot,
      film.status === "RECEIVED" ? [h("p", {}, watch), scoreForm(film)] : null
    );
  }

  async function loadFilms(isAdmin) {
    const { submissions } = await api("/submissions");
    $("films").replaceChildren(
      ...(submissions.length ? submissions.map((film) => filmCard(film, isAdmin)) : [h("p", { class: "meta" }, "No films yet.")])
    );
  }

  async function loadBoard() {
    const { rows } = await api("/leaderboard");
    const head = h("tr", {}, h("th", {}, "#"), h("th", {}, "Film"), h("th", {}, "Team"), h("th", {}, "Category"),
      CRITERIA.map(([, label]) => h("th", { class: "num" }, label)), h("th", { class: "num" }, "Judges"), h("th", { class: "num" }, "Average"));
    const fmt = (n) => (n == null ? "-" : n.toFixed(2));
    const body = rows.map((r) =>
      h("tr", {}, h("td", { class: "rank" }, r.rank), h("td", {}, r.filmTitle), h("td", {}, r.teamName), h("td", {}, r.category),
        CRITERIA.map(([key]) => h("td", { class: "num" }, fmt(r.criteria[key]))),
        h("td", { class: "num" }, r.judgeCount), h("td", { class: "num" }, h("strong", {}, fmt(r.average))))
    );
    $("board").replaceChildren(h("div", { class: "card" }, h("table", {}, h("thead", {}, head), h("tbody", {}, body))));
  }

  function select(tab) {
    const films = tab === "films";
    $("films").classList.toggle("hidden", !films);
    $("board").classList.toggle("hidden", films);
    $("tab-films").setAttribute("aria-selected", String(films));
    $("tab-board").setAttribute("aria-selected", String(!films));
  }

  async function start() {
    const session = await currentSession();
    if (!session) return;
    const isAdmin = session.groups.includes("admin");

    $("login").classList.add("hidden");
    $("app").classList.remove("hidden");
    $("who").classList.remove("hidden");
    $("who-email").textContent = session.email + " (" + (isAdmin ? "admin" : "judge") + ")";
    $("tab-board").classList.toggle("hidden", !isAdmin);

    $("tab-films").onclick = () => select("films");
    $("tab-board").onclick = async () => {
      select("board");
      try { await loadBoard(); } catch (err) { say("app-msg", err.message, "error"); }
    };

    if (!session.groups.some((g) => g === "admin" || g === "judge")) {
      say("app-msg", "Your account is not assigned to the judge or admin group yet.", "error");
      return;
    }
    try {
      say("app-msg", "");
      await loadFilms(isAdmin);
    } catch (err) {
      say("app-msg", err.message, "error");
    }
  }

  if (store.get()) start();
})();
