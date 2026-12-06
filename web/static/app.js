// AccessAgent UI helpers. No framework, no build step. The pages work without JavaScript;
// this only adds live status updates and protects forms from double submits.
(function () {
  "use strict";

  // 1. After an automatic reload, move focus to the status banner so keyboard and
  //    screen-reader users land on what changed.
  try {
    if (sessionStorage.getItem("aa-focus-status")) {
      sessionStorage.removeItem("aa-focus-status");
      var banner = document.getElementById("status-banner");
      if (banner) { banner.focus(); }
    }
  } catch (e) { /* storage blocked: nothing to do */ }

  // 1b. Show times in the viewer's own time zone, with the zone name (the server writes UTC).
  try {
    var fmt = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric",
      hour: "numeric", minute: "2-digit", timeZoneName: "short" });
    document.querySelectorAll("time[data-local]").forEach(function (t) {
      var d = new Date(t.getAttribute("datetime"));
      if (!isNaN(d)) { t.title = t.textContent; t.textContent = fmt.format(d); }
    });
  } catch (e) { /* keep the UTC text */ }

  // 2. Live status: while a run is working, poll its status and reload the page when
  //    the status changes (for example running -> awaiting review -> done).
  var box = document.querySelector("[data-poll-url]");
  if (box) {
    var url = box.getAttribute("data-poll-url");
    var status = box.getAttribute("data-status");
    var review = box.getAttribute("data-review") === "true";
    var stepEl = box.querySelector("[data-live-step]");
    var pauseBtn = box.querySelector("[data-pause]");
    var paused = false, timer = null, failures = 0;

    var tick = function () {
      if (paused) { return; }
      fetch(url, { cache: "no-store", headers: { "Accept": "application/json" } })
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
        .then(function (d) {
          failures = 0;
          if (d.status !== status || d.review_ready !== review) {
            try { sessionStorage.setItem("aa-focus-status", "1"); } catch (e) {}
            window.location.reload();
            return;
          }
          if (stepEl && d.last_step) { stepEl.textContent = "Step " + d.steps + ": " + d.last_step; }
          schedule();
        })
        .catch(function () { failures += 1; schedule(); });
    };
    var schedule = function () {
      clearTimeout(timer);
      timer = setTimeout(tick, Math.min(3000 * Math.pow(1.5, failures), 20000));
    };
    if (pauseBtn) {
      pauseBtn.hidden = false;
      pauseBtn.addEventListener("click", function () {
        paused = !paused;
        pauseBtn.setAttribute("aria-pressed", String(paused));
        pauseBtn.textContent = paused ? "Resume live updates" : "Pause live updates";
        if (!paused) { tick(); }
      });
    }
    schedule();
  }

  // 3. Forms: show that work started and ignore a second click while the request runs.
  //    The clicked button is not disabled, so its name/value (approve or reject) is still sent.
  document.querySelectorAll("form[data-busy]").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      if (form.getAttribute("data-sent") === "1") { ev.preventDefault(); return; }
      form.setAttribute("data-sent", "1");
      var btn = ev.submitter || form.querySelector("button[type=submit]");
      if (btn) {
        btn.setAttribute("aria-busy", "true");
        var busy = btn.getAttribute("data-busy-text");
        if (busy) { btn.textContent = busy; }
      }
      var note = form.querySelector("[data-busy-note]");
      if (note) { note.textContent = form.getAttribute("data-busy"); }
    });
  });

  // 4. Review form: grey out a change card when its "Reject this change" box is ticked.
  document.querySelectorAll("input[name=reject_edit]").forEach(function (cb) {
    var card = cb.closest(".change");
    var sync = function () { if (card) { card.classList.toggle("rejected", cb.checked); } };
    cb.addEventListener("change", sync); sync();
  });
})();
