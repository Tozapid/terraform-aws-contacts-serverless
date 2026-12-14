// The loading indicator of the page. A site nobody has opened for a while
// answers slowly: Lambda starts its functions afresh (a cold start) and
// Cognito takes its time as well, and for those seconds the page looked
// stuck. While a request to the API (/api) or to Cognito is under way, a
// thin bar runs along the top of the page; when it takes longer than a few
// seconds, a note says that the server is waking up. A warm request ends
// before the bar shows, so it does not flicker.
//
// The same file is in every *-serverless module. It wraps window.fetch, so
// the page itself calls nothing: it only has to load before app.js. The
// look is in loading.css, with the first screen while the page starts
// (<div class="page-loading"> in index.html).
(function () {
  "use strict";

  const BAR_AFTER = 300;
  const NOTE_AFTER = 2500;

  const TEXT = {
    en: "The server is waking up, it takes a few seconds…",
    ru: "Сервер просыпается, это займёт несколько секунд…",
    fr: "Le serveur se réveille, cela prend quelques secondes…",
    it: "Il server si sta svegliando, ci vuole qualche secondo…",
  };

  const original = window.fetch;
  if (typeof original !== "function") return;

  let pending = 0;
  let timers = [];
  let bar = null;
  let note = null;

  // The API of the module is /api on the same origin; Cognito answers from
  // cognito-idp.<region>.amazonaws.com and, for a hosted sign-in, from
  // <domain>.auth.<region>.amazoncognito.com. Photos, uploads and the rest
  // have their own signs on the page.
  function watched(input) {
    let url;
    try {
      url = new URL(input instanceof Request ? input.url : String(input), location.href);
    } catch (error) {
      return false;
    }
    if (url.origin === location.origin) return url.pathname === "/api" || url.pathname.startsWith("/api/");
    return /^cognito-idp\.[a-z0-9-]+\.amazonaws\.com$/.test(url.hostname) || /\.amazoncognito\.com$/.test(url.hostname);
  }

  function text() {
    const lang = (document.documentElement.lang || "").slice(0, 2).toLowerCase();
    return TEXT[lang] || TEXT.en;
  }

  function showBar() {
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "net-loading";
      bar.setAttribute("aria-hidden", "true");
    }
    document.body.append(bar);
  }

  function showNote() {
    if (!note) {
      note = document.createElement("div");
      note.className = "net-loading-note";
      note.setAttribute("role", "status");
      const spinner = document.createElement("span");
      spinner.className = "net-spinner";
      spinner.setAttribute("aria-hidden", "true");
      note.append(spinner, document.createElement("span"));
    }
    note.lastChild.textContent = text();
    document.body.append(note);
  }

  function begin() {
    pending += 1;
    if (pending > 1) return;
    timers = [setTimeout(showBar, BAR_AFTER), setTimeout(showNote, NOTE_AFTER)];
  }

  function end() {
    pending = Math.max(0, pending - 1);
    if (pending > 0) return;
    timers.forEach(clearTimeout);
    timers = [];
    if (bar) bar.remove();
    if (note) note.remove();
  }

  window.fetch = function (input, init) {
    if (!watched(input)) return original.apply(this, arguments);
    begin();
    let request;
    try {
      request = original.apply(this, arguments);
    } catch (error) {
      end();
      throw error;
    }
    return request.then(
      (response) => { end(); return response; },
      (error) => { end(); throw error; },
    );
  };
})();
