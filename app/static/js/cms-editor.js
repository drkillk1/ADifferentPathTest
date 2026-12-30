"use strict";
(() => {
  const config = JSON.parse(document.getElementById("cms-page-state").textContent);
  const fields = config.fields;
  const fieldByKey = new Map(fields.map(field => [field.key, field]));
  let version = config.state.version;
  let published = {...config.state.values};
  let values = {...published};
  let active = fields[0]?.key;
  let busy = false;
  const select = document.getElementById("cms-field");
  const search = document.getElementById("cms-search");
  const textarea = document.getElementById("cms-value");
  const label = document.getElementById("cms-fieldlabel");
  const section = document.getElementById("cms-fieldsection");
  const count = document.getElementById("cms-count");
  const message = document.getElementById("cms-message");
  const publish = document.getElementById("cms-publish");
  const discard = document.getElementById("cms-discard");
  const reset = document.getElementById("cms-reset-field");
  const preview = document.getElementById("cms-preview");
  const mode = document.getElementById("cms-click-mode");
  const history = document.getElementById("cms-history-dialog");
  const historyList = document.getElementById("cms-revision-list");
  const historyMessage = document.getElementById("cms-history-message");
  const dirty = () => fields.some(field => values[field.key] !== published[field.key]);
  const valid = () => fields.every(field => typeof values[field.key] === "string" && values[field.key].trim() && values[field.key].length <= field.max_length);
  const stateMessage = (text, kind) => ADPCMS.status(message, text, kind);

  function updateControls() {
    publish.disabled = busy || !dirty() || !valid();
    discard.disabled = busy || !dirty();
    textarea.disabled = busy || !active;
    select.disabled = busy;
    search.disabled = busy;
    reset.disabled = busy || !active;
    document.getElementById("cms-version").textContent = "Published version " + version;
    if (active) count.textContent = values[active].length + " / " + fieldByKey.get(active).max_length + " characters";
  }

  function populateOptions() {
    const term = search.value.trim().toLowerCase();
    select.replaceChildren();
    for (const field of fields) {
      const haystack = [field.label, field.section, field.default, values[field.key]].join(" ").toLowerCase();
      if (!haystack.includes(term)) continue;
      const option = document.createElement("option");
      option.value = field.key;
      const full = field.label + " · " + values[field.key];
      option.title = full;
      option.textContent = full.length > 38 ? full.slice(0, 37) + "…" : full;
      select.append(option);
    }
    if ([...select.options].some(o => o.value === active)) select.value = active;
    else if (select.options.length) choose(select.options[0].value, false);
    else select.selectedIndex = -1;
  }

  function syncPreview(scroll = false) {
    try {
      const doc = preview.contentDocument;
      if (!doc) return;
      doc.documentElement.classList.toggle("adp-edit-click", mode.checked);
      for (const el of doc.querySelectorAll("[data-cms-key]")) {
        const key = el.dataset.cmsKey;
        if (!fieldByKey.has(key)) continue;
        const value = values[key];
        if (el.textContent.trim() !== value) el.textContent = value;
        el.classList.toggle("adp-preview-selected", key === active);
      }
      if (scroll && active) {
        const visible = [...doc.querySelectorAll("[data-cms-key]")]
          .find(el => el.dataset.cmsKey === active && el.getClientRects().length && getComputedStyleInFrame(el, "visibility") !== "hidden");
        if (visible) visible.scrollIntoView({block: "center", behavior: "smooth"});
      }
    } catch {
      // If the preview fails to load, the field list remains fully usable.
    }
  }
  function getComputedStyleInFrame(el, prop) {
    return el.ownerDocument.defaultView.getComputedStyle(el)[prop];
  }

  function choose(key, scroll = true) {
    if (!fieldByKey.has(key) || busy) return;
    active = key;
    const field = fieldByKey.get(key);
    if (![...select.options].some(o => o.value === key)) {
      search.value = "";
      populateOptions();
    }
    select.value = key;
    label.textContent = field.label;
    section.textContent = field.section;
    textarea.maxLength = field.max_length;
    textarea.rows = field.max_length <= 240 ? 3 : 8;
    textarea.value = values[key];
    syncPreview(scroll);
    updateControls();
  }

  preview.addEventListener("load", () => {
    try {
      const doc = preview.contentDocument;
      if (!doc || !doc.head) return;
      const style = doc.createElement("style");
      style.textContent = ".adp-edit-click [data-cms-key]{outline:1px dashed #347080;outline-offset:3px;cursor:text!important}.adp-edit-click [data-cms-key]:hover,.adp-edit-click .adp-preview-selected{outline:3px solid #64dde3!important;outline-offset:4px}.adp-edit-click [data-cms-key]:hover{background-color:rgba(100,221,227,.13)}";
      doc.head.append(style);
      doc.addEventListener("click", event => {
        const target = event.target.closest?.("[data-cms-key]");
        if (mode.checked && target && fieldByKey.has(target.dataset.cmsKey)) {
          event.preventDefault();
          event.stopImmediatePropagation();
          choose(target.dataset.cmsKey, false);
          textarea.focus();
          return;
        }
        // Allow the page's carousel, FAQ accordion and dialogs to be explored,
        // but do not navigate, open external forms or submit contact messages.
        const link = event.target.closest?.("a");
        if (link && !link.getAttribute("href")?.startsWith("#")) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      }, true);
      doc.addEventListener("submit", event => {
        event.preventDefault();
        event.stopImmediatePropagation();
      }, true);
      syncPreview(false);
    } catch {
      stateMessage("The preview could not load, but you can still edit the text fields.", "error");
    }
  });
  mode.addEventListener("change", () => syncPreview(false));
  select.addEventListener("change", () => choose(select.value));
  search.addEventListener("input", populateOptions);
  textarea.addEventListener("input", () => {
    if (!active || busy) return;
    values[active] = textarea.value;
    syncPreview(false);
    updateControls();
    stateMessage(valid() ? "Unpublished changes — review the preview, then publish." : "Text fields cannot be empty or exceed their character limit.");
  });
  reset.addEventListener("click", () => {
    if (!active) return;
    values[active] = fieldByKey.get(active).default;
    choose(active, false);
    stateMessage(dirty() ? "Original text is ready to publish." : "No unpublished changes.");
  });
  discard.addEventListener("click", () => {
    if (!confirm("Discard all unpublished changes to this page?")) return;
    values = {...published};
    populateOptions();
    choose(active, false);
    stateMessage("Unpublished changes discarded.");
  });
  window.addEventListener("beforeunload", event => {
    if (dirty()) { event.preventDefault(); event.returnValue = ""; }
  });

  function acceptResult(result) {
    version = result.version;
    published = {...result.values};
    values = {...published};
    populateOptions();
    choose(active, false);
    syncPreview(false);
  }

  publish.addEventListener("click", async () => {
    if (busy || !dirty() || !valid()) return;
    if (!confirm("Publish these text changes to the public website?")) return;
    busy = true;
    updateControls();
    stateMessage("Publishing changes…");
    try {
      const result = await ADPCMS.api(config.publishUrl, {version, values});
      acceptResult(result);
      stateMessage("Changes published successfully.", "success");
    } catch (error) {
      stateMessage(error.message, "error");
    } finally {
      busy = false;
      choose(active, false);
      updateControls();
    }
  });

  async function showHistory() {
    historyList.replaceChildren();
    historyMessage.textContent = "Loading revisions…";
    if (!history.open) history.showModal();
    try {
      const data = await ADPCMS.api(config.historyUrl, null, "GET");
      historyMessage.textContent = "Restore an earlier version to undo published changes.";
      for (const revision of data.revisions) {
        const row = document.createElement("div");
        row.className = "cms-revision";
        const copy = document.createElement("div");
        const title = document.createElement("strong");
        title.textContent = "Version " + revision.version + (revision.version === version ? " · Current" : "");
        const details = document.createElement("small");
        const date = revision.date ? new Date(revision.date).toLocaleString() : "";
        details.textContent = [revision.note, revision.email, date].filter(Boolean).join(" · ");
        copy.append(title, details);
        row.append(copy);
        if (revision.version !== version && revision.version <= version) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "cms-secondary";
          button.textContent = "Restore";
          button.addEventListener("click", async () => {
            if (busy || !confirm("Restore version " + revision.version + " and publish it now? Any unpublished changes here will be discarded.")) return;
            busy = true;
            updateControls();
            button.disabled = true;
            try {
              const result = await ADPCMS.api(config.restoreUrl, {version, restore_version: revision.version});
              acceptResult(result);
              history.close();
              stateMessage("Earlier content restored and published.", "success");
            } catch (error) {
              historyMessage.textContent = error.message;
            } finally {
              busy = false;
              button.disabled = false;
              choose(active, false);
              updateControls();
            }
          });
          row.append(button);
        }
        historyList.append(row);
      }
    } catch (error) { historyMessage.textContent = error.message; }
  }
  document.getElementById("cms-history").addEventListener("click", showHistory);
  document.getElementById("cms-close-history").addEventListener("click", () => history.close());
  populateOptions();
  choose(active, false);
  // Cover a cached frame that may have finished loading before the listener.
  if (preview.contentDocument?.readyState === "complete" && preview.contentDocument.URL !== "about:blank") {
    preview.dispatchEvent(new Event("load"));
  }
})();
