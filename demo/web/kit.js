// The static demo: the page of web/ with no server behind it. This file
// stands in for Cognito and for the API: the visitor is signed in already,
// and every request to /api is answered here, in the browser, by the rules
// of api.js. What a visitor changes stays in the localStorage of their
// browser; "Start over" brings the examples back.
//
// The same file is in demo/web/ of every module. It loads after loading.js,
// whose window.fetch it wraps, and before app.js.
(function () {
  "use strict";

  const site = window.STATIC_DEMO || {};
  const STATE_KEY = `static-demo:${site.name}:state`;
  const ACCOUNT_KEY = `static-demo:${site.name}:account`;
  // The examples count their times back from the first visit; after this
  // long they are made again, so that the demo looks recent.
  const KEEP_MS = 7 * 24 * 3600 * 1000;

  const TEXT = {
    en: { note: "Static demo: no server, your changes stay in this browser.", reset: "Start over", off: "Not available in the demo" },
    ru: { note: "Статичное демо: сервера нет, изменения остаются в этом браузере.", reset: "Начать заново", off: "В демо это недоступно" },
    fr: { note: "Démo statique : pas de serveur, vos modifications restent dans ce navigateur.", reset: "Recommencer", off: "Indisponible dans la démo" },
    it: { note: "Demo statica: nessun server, le modifiche restano in questo browser.", reset: "Ricomincia", off: "Non disponibile nella demo" },
  };

  const words = () => TEXT[(document.documentElement.lang || "").slice(0, 2)] || TEXT.en;

  // Storage ------------------------------------------------------------------

  // A private window may refuse storage: the demo then lasts until reload.
  function read(key) {
    try {
      return JSON.parse(localStorage.getItem(key));
    } catch (error) {
      return null;
    }
  }

  function write(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      // Refused or full; the copy in memory serves.
    }
  }

  async function startOver() {
    try {
      localStorage.removeItem(STATE_KEY);
      localStorage.removeItem(ACCOUNT_KEY);
    } catch (error) {
      // Nothing was kept.
    }
    await files.clear();
    location.reload();
  }

  // The files a visitor uploads: kept in IndexedDB, shown as blob: URLs, which
  // live as long as the page. Where there is no IndexedDB, until a reload.
  const files = {
    kept: new Map(),
    async store(mode, work) {
      try {
        const base = await new Promise((resolve, reject) => {
          const open = indexedDB.open(`static-demo:${site.name}`, 1);
          open.onupgradeneeded = () => open.result.createObjectStore("files");
          open.onsuccess = () => resolve(open.result);
          open.onerror = () => reject(open.error);
        });
        const result = await new Promise((resolve, reject) => {
          const transaction = base.transaction("files", mode);
          const answer = work(transaction.objectStore("files"));
          transaction.oncomplete = () => resolve(answer);
          transaction.onerror = () => reject(transaction.error);
          transaction.onabort = () => reject(transaction.error);
        });
        base.close();
        return result;
      } catch (error) {
        return null;
      }
    },
    hold(key, blob) { this.kept.set(key, { blob, url: URL.createObjectURL(blob) }); },
    async load() {
      await this.store("readonly", (store) => {
        store.openCursor().onsuccess = ({ target: { result } }) => {
          if (!result) return;
          this.hold(result.key, result.value);
          result.continue();
        };
      });
    },
    async put(key, blob) {
      this.hold(key, blob);
      await this.store("readwrite", (store) => { store.put(blob, key); });
    },
    async drop(key) {
      this.kept.delete(key);
      await this.store("readwrite", (store) => { store.delete(key); });
    },
    async clear() {
      this.kept.clear();
      await this.store("readwrite", (store) => { store.clear(); });
    },
    has(key) { return this.kept.has(key); },
    blob(key) { return this.kept.has(key) ? this.kept.get(key).blob : null; },
    url(key) { return this.kept.has(key) ? this.kept.get(key).url : ""; },
    // Elements that show or link a file under "/<prefix>" get the copy in the
    // browser, if there is one, in place of that address.
    showUnder(prefix) {
      const { setAttribute } = Element.prototype;
      Element.prototype.setAttribute = function (name, value) {
        const key = /^(src|href|data-full)$/.test(name) && String(value).startsWith(`/${prefix}`) ? String(value).slice(1) : "";
        setAttribute.call(this, name, files.has(key) ? files.url(key) : value);
      };
    },
  };

  // API ----------------------------------------------------------------------

  class ApiError extends Error {
    constructor(status, code, message, detail) {
      super(message || code);
      Object.assign(this, { status, code, detail });
    }
  }

  let api = null;
  let state = null;
  let loading = null;

  async function load() {
    const kept = read(STATE_KEY);
    const fresh = kept && kept.version === site.version && Date.now() - kept.since < KEEP_MS;
    state = fresh ? kept : { version: site.version, since: Date.now(), data: await api.seed(new Date()) };
    if (fresh) {
      await files.load();
    } else {
      await files.clear();
      write(STATE_KEY, state);
    }
  }

  // What the demo shows and does not do.
  function refuse() {
    throw new ApiError(403, "demo_readonly", words().off);
  }

  // { seed(now) -> data, handle(request, data) -> body, [status, body] or
  // a Response }, both may be async. A request has method, path (without
  // /api), parts, query and body: an object, or the FormData of an upload.
  function serve(definition) {
    api = definition;
  }

  // Settings → Backups (backups.js), as with site_backup = true: the settings
  // and a few backups to look at; nothing can be changed.
  function backups(method, rest) {
    if (method !== "GET" || rest) throw new ApiError(403, "demo", "demo");
    const day = 24 * 3600 * 1000;
    const last = new Date();
    last.setUTCHours(3, 0, 0, 0);
    if (last > Date.now()) last.setTime(last - day);
    const contents = site.backups || {};
    const list = [[0, ["daily", "weekly", "monthly"]], [1, ["daily"]], [2, ["daily"]], [7, ["weekly"]], [14, ["weekly"]], [31, ["monthly"]]];
    return {
      settings: {
        enabled: true, frequency: "daily", hours: 6, weekday: "SUN", day: 1, time: "03:00", timezone: "UTC",
        keep_hourly: 3, keep_daily: 3, keep_weekly: 3, keep_monthly: 3,
      },
      bucket: `${site.name}-backups-123456789012`,
      contents,
      version: site.version,
      running: null,
      backups: list.map(([age, keep], index) => {
        const started = new Date(last - age * day).toISOString();
        return {
          id: `demo-${index}`, status: "done", trigger: "scheduled", version: site.version, started, keep,
          archive: `${site.name}-${site.version}-${started.slice(0, 10)}.tar.gz`,
          counts: { table: 120 - index * 4, users: 3, ...((contents.files || []).length ? { files: 24 - index } : {}) },
          bytes: 2400000 - index * 70000,
        };
      }),
    };
  }

  async function answer(url, init) {
    const path = url.pathname.replace(/^\/api(?=\/|$)/, "");
    const method = String((init && init.method) || "GET").toUpperCase();
    const reply = (status, body) => new Response(JSON.stringify(body), {
      status, headers: { "Content-Type": "application/json; charset=utf-8" },
    });
    try {
      let body = init && init.body;
      if (typeof body === "string" && body) {
        try {
          body = JSON.parse(body);
        } catch (error) {
          throw new ApiError(400, "bad_json", "Invalid JSON");
        }
      }
      const section = path.match(/^\/backups(?:\/(.*))?$/);
      if (!section) await (loading = loading || load());
      const result = section ? backups(method, section[1]) : await api.handle({
        method,
        path,
        parts: path.split("/").filter(Boolean).map(decodeURIComponent),
        query: url.searchParams,
        body: body || {},
      }, state.data);
      if (!section && method !== "GET") write(STATE_KEY, state);
      if (result instanceof Response) return result;
      return Array.isArray(result) ? reply(result[0], result[1]) : reply(200, result);
    } catch (error) {
      if (!(error instanceof ApiError)) {
        console.error(error);
        return reply(500, { error: "Internal error", code: "internal" });
      }
      return reply(error.status, { error: error.message, code: error.code, ...(error.detail ? { detail: error.detail } : {}) });
    }
  }

  const original = window.fetch;
  window.fetch = function (input, init) {
    const url = new URL(input instanceof Request ? input.url : String(input), location.href);
    if (url.origin === location.origin && /^\/api(\/|$)/.test(url.pathname)) return answer(url, init);
    return original.apply(this, arguments);
  };

  // Sign-in --------------------------------------------------------------------

  // What app.js uses of amazon-cognito-identity-js, for one account: the one
  // published on the sign-in page.
  const account = read(ACCOUNT_KEY) || { signedIn: true, attributes: {} };
  const keepAccount = () => write(ACCOUNT_KEY, account);
  const later = (done, ...args) => setTimeout(() => done(...args), 0);
  const token = { getJwtToken: () => "static-demo", payload: { email: site.email, email_verified: true, "cognito:groups": ["admins"] } };
  const session = {
    isValid: () => true,
    getIdToken: () => token,
    getAccessToken: () => token,
    getRefreshToken: () => ({ getToken: () => "static-demo" }),
  };

  class CognitoUser {
    constructor({ Username }) {
      this.username = Username;
    }
    getUsername() { return this.username; }
    getSession(done) { later(done, account.signedIn ? null : new Error("auth"), account.signedIn ? session : null); }
    refreshSession(refreshToken, done) { later(done, null, session); }
    getSignInUserSession() { return account.signedIn ? session : null; }
    authenticateUser(details, callbacks) {
      if (String(details.Username).toLowerCase() !== site.email || details.Password !== site.password) {
        later(callbacks.onFailure, Object.assign(new Error("Incorrect username or password."), { code: "NotAuthorizedException" }));
        return;
      }
      account.signedIn = true;
      keepAccount();
      later(callbacks.onSuccess, session);
    }
    signOut(done) {
      account.signedIn = false;
      keepAccount();
      if (done) later(done);
    }
    getUserAttributes(done) {
      later(done, null, Object.entries({ email: site.email, ...account.attributes })
        .map(([Name, Value]) => ({ getName: () => Name, getValue: () => Value })));
    }
    updateAttributes(attributes, done) {
      attributes.forEach(({ Name, Value }) => { account.attributes[Name] = Value; });
      keepAccount();
      later(done, null, "SUCCESS");
    }
    getUserData(done) { later(done, null, { UserMFASettingList: [] }); }
    // The password and the authenticator app: the forms and the QR code are
    // there to look at, the last step refuses.
    changePassword(current, next, done) { later(done, new Error(words().off)); }
    associateSoftwareToken(callbacks) { later(callbacks.associateSecretCode, "STATICDEMOSTATICDEMOSTATICDEMO22"); }
    verifySoftwareToken(code, device, callbacks) { later(callbacks.onFailure, new Error(words().off)); }
    setUserMfaPreference(sms, totp, done) { later(done, new Error(words().off)); }
  }

  window.AmazonCognitoIdentity = {
    CognitoUser,
    CognitoUserPool: class {
      getCurrentUser() { return account.signedIn ? new CognitoUser({ Username: site.email }) : null; }
    },
    AuthenticationDetails: class {
      constructor(details) { Object.assign(this, details); }
    },
  };

  // The note --------------------------------------------------------------------

  const note = document.createElement("aside");
  note.className = "static-demo";
  const text = document.createElement("span");
  const button = document.createElement("button");
  button.type = "button";
  button.addEventListener("click", startOver);
  note.append(text, button);
  function draw() {
    text.textContent = words().note;
    button.textContent = words().reset;
  }
  draw();
  new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
  document.body.append(note);

  // Time zones -------------------------------------------------------------------

  const formats = {};

  // The wall clock of a zone at a moment; weekday 0 is Monday.
  function wallClock(moment, zone) {
    formats[zone] = formats[zone] || new Intl.DateTimeFormat("en-US", {
      timeZone: zone, hourCycle: "h23", weekday: "short",
      year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric",
    });
    const parts = Object.fromEntries(formats[zone].formatToParts(moment).map((part) => [part.type, part.value]));
    return {
      year: Number(parts.year), month: Number(parts.month), day: Number(parts.day),
      hour: Number(parts.hour), minute: Number(parts.minute),
      weekday: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(parts.weekday),
    };
  }

  // Times as the Lambda writes them: UTC to the second.
  const iso = (moment) => new Date(moment).toISOString().replace(/\.\d+Z$/, "Z");

  // The id of a new item: hex digits, as secrets.token_hex(bytes).
  const hex = (bytes) => Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (byte) => byte.toString(16).padStart(2, "0")).join("");

  const sha256 = async (text) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));

  window.StaticDemo = { site, serve, ApiError, refuse, wallClock, iso, hex, sha256, files };
})();
