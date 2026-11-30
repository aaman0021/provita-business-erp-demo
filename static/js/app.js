// Small progressive enhancements only. Every rule is still enforced on the server.
document.addEventListener("DOMContentLoaded", function () {
  // Ask for confirmation before important actions (NFR-USE-03), using the standard dialog in base.html.
  var modalEl = document.getElementById("confirmModal");
  var pendingForm = null;
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.confirmed === "1") return;
      event.preventDefault();
      if (!modalEl || !window.bootstrap) {
        if (window.confirm(form.dataset.confirm)) { form.dataset.confirmed = "1"; form.submit(); }
        return;
      }
      pendingForm = form;
      document.getElementById("confirmModalBody").textContent = form.dataset.confirm;
      window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
    });
  });
  if (modalEl) {
    document.getElementById("confirmModalOk").addEventListener("click", function () {
      if (!pendingForm) return;
      var form = pendingForm;
      pendingForm = null;
      form.dataset.confirmed = "1";
      window.bootstrap.Modal.getOrCreateInstance(modalEl).hide();
      if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
    });
  }

  // Selects that apply immediately (e.g. rows per page).
  document.querySelectorAll("select[data-autosubmit]").forEach(function (select) {
    select.addEventListener("change", function () { select.form.submit(); });
  });

  setUpLauncherSearch();
  // Re-enable buttons when the page is restored from the browser's back/forward cache.
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("button[type=submit]").forEach(function (btn) {
      btn.disabled = false;
    });
  });
  // Prevent double submission (EC-02): disable submit buttons once a form is sent.
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      form.querySelectorAll("button[type=submit]").forEach(function (btn) {
        btn.disabled = true;
      });
    });
  });

  setUpSidebar();
});

// ---------------------------------------------------------------------------
// Dashboard launcher: filter module tiles by name or description.
// ---------------------------------------------------------------------------
function setUpLauncherSearch() {
  var input = document.getElementById("moduleSearch");
  if (!input) return;
  var tiles = Array.prototype.slice.call(document.querySelectorAll("#moduleGrid .module-tile"));
  var empty = document.getElementById("moduleEmpty");
  input.addEventListener("input", function () {
    var q = input.value.trim().toLowerCase();
    var shown = 0;
    tiles.forEach(function (tile) {
      var hit = q === "" || tile.textContent.toLowerCase().indexOf(q) !== -1;
      tile.hidden = !hit;
      if (hit) shown += 1;
    });
    if (empty) empty.hidden = shown > 0;
  });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      var first = tiles.filter(function (t) { return !t.hidden; })[0];
      if (first) window.location.href = first.href;
    } else if (event.key === "Escape") {
      input.value = "";
      input.dispatchEvent(new Event("input"));
    }
  });
}

// ---------------------------------------------------------------------------
// Sidebar: collapse to icons (remembered), menu search, "/" shortcut.
// ---------------------------------------------------------------------------
function setUpSidebar() {
  var toggle = document.getElementById("sidebarToggle");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var collapsed = document.body.classList.toggle("sidebar-collapsed");
      try { localStorage.setItem("pv-sidebar", collapsed ? "collapsed" : "expanded"); } catch (e) { /* private mode */ }
    });
  }

  var search = document.getElementById("sidebarSearch");
  var nav = document.getElementById("sidebarNav");
  if (!search || !nav) return;
  var groups = Array.prototype.slice.call(nav.querySelectorAll(".nav-group"));
  var empty = document.getElementById("sidebarEmpty");
  // Remember which groups were open, so clearing the search restores the sidebar.
  var openAtStart = groups.map(function (g) { return g.querySelector(".collapse").classList.contains("show"); });

  search.addEventListener("input", function () {
    var q = search.value.trim().toLowerCase();
    var anyMatch = false;
    groups.forEach(function (group, i) {
      var body = group.querySelector(".collapse");
      var groupName = group.querySelector(".nav-group-link").textContent.toLowerCase();
      var items = Array.prototype.slice.call(group.querySelectorAll(".nav-items li"));
      var groupHit = q !== "" && groupName.indexOf(q) !== -1;
      var itemHits = 0;
      items.forEach(function (li) {
        var hit = q === "" || groupHit || li.textContent.toLowerCase().indexOf(q) !== -1;
        li.hidden = !hit;
        if (hit) itemHits += 1;
      });
      var visible = q === "" || groupHit || itemHits > 0;
      group.hidden = !visible;
      if (visible) anyMatch = true;
      // While searching, open every group with a match; afterwards restore the original state.
      var open = q === "" ? openAtStart[i] : visible;
      body.classList.toggle("show", open);
      var caret = group.querySelector(".nav-caret");
      if (caret) {
        caret.classList.toggle("collapsed", !open);
        caret.setAttribute("aria-expanded", open ? "true" : "false");
      }
    });
    if (empty) empty.hidden = anyMatch;
  });

  search.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      search.value = "";
      search.dispatchEvent(new Event("input"));
      search.blur();
    } else if (event.key === "Enter") {
      // Jump to the first visible menu.
      var first = nav.querySelector(".nav-group:not([hidden]) li:not([hidden]) a.nav-item-link");
      if (first) window.location.href = first.href;
    }
  });

  // Press "/" anywhere (outside a text field) to search the menu.
  document.addEventListener("keydown", function (event) {
    var tag = (event.target.tagName || "").toLowerCase();
    var typing = tag === "input" || tag === "textarea" || tag === "select" || event.target.isContentEditable;
    if (event.key === "/" && !typing) {
      event.preventDefault();
      var launcher = document.getElementById("moduleSearch");
      if (launcher) { launcher.focus(); return; }  // on the dashboard, search modules
      if (document.body.classList.contains("sidebar-collapsed")) {
        document.body.classList.remove("sidebar-collapsed");
      }
      search.focus();
    }
  });

  // Keep the active menu item in view in long sidebars.
  var active = nav.querySelector(".nav-item-link.active");
  if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest" });
}
