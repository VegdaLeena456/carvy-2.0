const DEFAULT_BACKEND = "ws://127.0.0.1:8001/extension";
const KEEPALIVE_ALARM = "carvy-keepalive";

let BACKEND_URL = DEFAULT_BACKEND;
let AUTH_TOKEN = "";
let ws = null;
let reconnectDelay = 1000;
let reconnectTimer = null;
let pingTimer = null;
let manualClose = false;

function setBadge(on) {
  try {
    chrome.action.setBadgeText({ text: on ? "ON" : "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: on ? "#1a7f37" : "#b42318" });
  } catch (e) {
    /* action may be unavailable in some contexts */
  }
}

function send(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  }
}

function startPing() {
  stopPing();
  pingTimer = setInterval(() => send({ id: "ping", action: "ping", params: {} }), 20000);
}

function stopPing() {
  if (pingTimer) clearInterval(pingTimer);
  pingTimer = null;
}

function scheduleReconnect() {
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(connect, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, 15000);
}

async function focusWindow(windowId) {
  if (windowId === undefined || windowId === null) return;
  try {
    const win = await chrome.windows.get(windowId);
    const update = { focused: true };
    if (win && win.state === "minimized") update.state = "normal";
    await chrome.windows.update(windowId, update);
  } catch (e) {
    /* window may already be closed */
  }
}

function waitForLoad(tabId, timeoutMs = 10000) {
  return new Promise((resolve) => {
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      try {
        chrome.tabs.onUpdated.removeListener(listener);
      } catch (e) {
        /* ignore */
      }
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info && info.status === "complete") finish();
    };
    chrome.tabs.onUpdated.addListener(listener);
    setTimeout(finish, timeoutMs);
    chrome.tabs
      .get(tabId)
      .then((tab) => {
        if (tab && tab.status === "complete") finish();
      })
      .catch(() => {});
  });
}

function tabInfo(tab) {
  return {
    id: tab.id,
    windowId: tab.windowId,
    title: tab.title || "",
    url: tab.url || "",
    active: !!tab.active,
  };
}

async function activeTab() {
  let tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  let tab = tabs && tabs[0];
  if (!tab) {
    tabs = await chrome.tabs.query({ active: true });
    tab = tabs && tabs[0];
  }
  if (!tab || tab.id === undefined) throw new Error("No active Chrome tab found.");
  return tab;
}

async function runInTab(tabId, func, args) {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      func,
      args: args || [],
    });
    const first = results && results[0];
    return first ? first.result : null;
  } catch (e) {
    throw new Error(
      "Can't access this page (" +
        (e && e.message ? e.message : e) +
        "). Chrome blocks extensions on chrome:// pages and the Web Store."
    );
  }
}

async function ping() {
  return { pong: true, at: Date.now() };
}

async function getActiveTab() {
  return tabInfo(await activeTab());
}

async function listTabs() {
  const tabs = await chrome.tabs.query({});
  return tabs.map(tabInfo);
}

async function switchTab({ tab_id }) {
  const id = Number(tab_id);
  if (!Number.isFinite(id)) throw new Error("tab_id is required.");
  const tab = await chrome.tabs.update(id, { active: true });
  if (tab) await focusWindow(tab.windowId);
  return tabInfo(tab);
}

async function openUrl({ url, new_tab }) {
  if (!url) throw new Error("A url is required.");
  let target = String(url).trim();
  if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target)) target = "https://" + target;
  if (new_tab !== true) {
    try {
      const tab = await activeTab();
      const updated = await chrome.tabs.update(tab.id, { url: target, active: true });
      await focusWindow(tab.windowId);
      await waitForLoad(tab.id);
      const fresh = await chrome.tabs.get(tab.id).catch(() => null);
      return tabInfo(fresh || updated);
    } catch (e) {
      /* No usable active Chrome window/tab; open a fresh one below. */
    }
  }
  let created = null;
  try {
    created = await chrome.tabs.create({ url: target, active: true });
  } catch (e) {
    created = null;
  }
  if (!created) {
    const win = await chrome.windows.create({ url: target, focused: true });
    created = win && win.tabs && win.tabs[0];
    if (win) await focusWindow(win.id);
  }
  if (!created) throw new Error("Could not create a Chrome tab.");
  await focusWindow(created.windowId);
  await waitForLoad(created.id);
  const fresh = await chrome.tabs.get(created.id).catch(() => null);
  return tabInfo(fresh || created);
}

async function searchWeb({ query, new_tab }) {
  if (!query) throw new Error("A search query is required.");
  return openUrl({
    url: "https://www.google.com/search?q=" + encodeURIComponent(query),
    new_tab,
  });
}

async function youtubeSearchAndPlay({ query, play }) {
  if (!query) throw new Error("A YouTube search query is required.");
  const searchUrl =
    "https://www.youtube.com/results?search_query=" + encodeURIComponent(query);
  let tab;
  try {
    tab = await activeTab();
    await chrome.tabs.update(tab.id, { url: searchUrl, active: true });
  } catch (e) {
    tab = await chrome.tabs.create({ url: searchUrl, active: true });
  }
  await focusWindow(tab.windowId);
  await waitForLoad(tab.id);

  const candidates = await runInTab(tab.id, async (queryText) => {
    const normalize = (value) =>
      String(value || "")
        .toLowerCase()
        .replace(/[^a-z0-9\s]+/g, " ")
        .replace(/\s+/g, " ")
        .trim();
    const tokens = Array.from(
      new Set(
        normalize(queryText)
          .split(" ")
          .filter((part) => part.length > 1)
      )
    );
    const parseViews = (text) => {
      const match = String(text || "").match(
        /([\d.,]+)\s*([KMB])?\s*(?:views?|watching)/i
      );
      if (!match) return 0;
      const base = parseFloat(match[1].replace(/,/g, "")) || 0;
      const suffix = (match[2] || "").toUpperCase();
      const scale = suffix === "B" ? 1e9 : suffix === "M" ? 1e6 : suffix === "K" ? 1e3 : 1;
      return Math.round(base * scale);
    };
    const parseAgeDays = (text) => {
      const match = String(text || "").match(
        /(\d+)\s*(second|minute|hour|day|week|month|year)s?\s+ago/i
      );
      if (!match) return 3650;
      const value = Number(match[1]) || 0;
      const unit = match[2].toLowerCase();
      const days = {
        second: 1 / 86400,
        minute: 1 / 1440,
        hour: 1 / 24,
        day: 1,
        week: 7,
        month: 30,
        year: 365,
      };
      return value * (days[unit] || 365);
    };
    const collect = () => {
      const raw = [];
      const seen = new Set();
      const add = (anchor, container) => {
        if (!anchor) return;
        const href = anchor.href || "";
        if (!href.includes("/watch")) return;
        const title = (
          anchor.innerText ||
          anchor.getAttribute("title") ||
          anchor.textContent ||
          ""
        )
          .replace(/\s+/g, " ")
          .trim();
        if (!title) return;
        const videoId = new URL(href).searchParams.get("v") || href.split("&")[0];
        if (!videoId || seen.has(videoId)) return;
        const rect = anchor.getBoundingClientRect();
        if (rect.width === 0 && rect.height === 0) return;
        seen.add(videoId);
        const text = (container && container.innerText) || "";
        const channelEl =
          container &&
          container.querySelector(
            "ytd-channel-name a, #channel-name a, #channel-name yt-formatted-string"
          );
        const channel = ((channelEl && channelEl.innerText) || "")
          .replace(/\s+/g, " ")
          .trim();
        const meta =
          (container &&
            container.querySelector("#metadata-line") &&
            container.querySelector("#metadata-line").innerText) ||
          text;
        const ageMatch = text.match(
          /\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago/i
        );
        const durationEl =
          container &&
          container.querySelector(
            "ytd-thumbnail-overlay-time-status-renderer, #text.ytd-thumbnail-overlay-time-status-renderer"
          );
        raw.push({
          title,
          url: href,
          videoId,
          channel,
          views: parseViews(meta) || parseViews(text),
          age: ageMatch ? ageMatch[0] : "",
          ageDays: parseAgeDays(ageMatch ? ageMatch[0] : ""),
          duration: ((durationEl && durationEl.innerText) || "").trim(),
        });
      };

      const renderers = document.querySelectorAll(
        "ytd-video-renderer, ytd-compact-video-renderer, ytd-grid-video-renderer"
      );
      for (const renderer of renderers) {
        const anchor = renderer.querySelector(
          "a#video-title, a#video-title-link, a[href^='/watch']"
        );
        add(anchor, renderer);
        if (raw.length >= 20) break;
      }
      if (!raw.length) {
        for (const anchor of document.querySelectorAll("a[href*='/watch']")) {
          add(anchor, anchor.closest("ytd-video-renderer") || anchor.parentElement);
          if (raw.length >= 20) break;
        }
      }

      const queryNorm = normalize(queryText);
      const scored = raw.map((item) => {
        const titleNorm = normalize(item.title);
        const overlap = tokens.filter((token) => titleNorm.includes(token)).length;
        const coverage = tokens.length ? overlap / tokens.length : 0;
        const exactPhrase = queryNorm && titleNorm.includes(queryNorm);
        const relevance = coverage * 110 + (exactPhrase ? 25 : 0);
        const quality = item.views > 0 ? Math.log10(item.views + 1) * 14 : 0;
        const freshness =
          item.ageDays <= 7 ? 12 : item.ageDays <= 30 ? 8 : item.ageDays <= 365 ? 4 : 0;
        const score = Math.round((relevance + quality + freshness) * 10) / 10;
        const reasons = [];
        if (coverage >= 1) reasons.push("matches all query terms");
        else if (overlap) reasons.push(`${overlap}/${tokens.length || 1} query terms match`);
        if (exactPhrase) reasons.push("exact phrase in title");
        if (item.views > 0) reasons.push(`${item.views.toLocaleString()} views`);
        if (item.age) reasons.push(item.age);
        if (item.channel) reasons.push(item.channel);
        return { ...item, score, reason: reasons.join(" · ") || "relevant result" };
      });
      scored.sort(
        (a, b) =>
          b.score - a.score ||
          b.views - a.views ||
          a.title.localeCompare(b.title)
      );
      return scored.slice(0, 5);
    };

    const deadline = Date.now() + 12000;
    let results = [];
    while (Date.now() < deadline) {
      results = collect();
      if (results.length) break;
      await new Promise((r) => setTimeout(r, 350));
    }
    if (results.length) {
      await new Promise((r) => setTimeout(r, 350));
      const settled = collect();
      if (settled.length) results = settled;
    }
    return results;
  }, [query]);

  const ranked = Array.isArray(candidates) ? candidates : [];
  const found = ranked[0] || null;
  const searchTab = await chrome.tabs.get(tab.id).catch(() => tab);
  if (!found) {
    return {
      ok: !play,
      error: play
        ? "No playable YouTube video result was found for '" + query + "'."
        : "",
      query,
      searched: true,
      found: false,
      playing: false,
      candidates: [],
      url: (searchTab && searchTab.url) || searchUrl,
    };
  }
  const publicCandidates = ranked.map((item, index) => ({
    rank: index + 1,
    title: item.title,
    url: item.url,
    channel: item.channel || "",
    views: item.views || 0,
    age: item.age || "",
    duration: item.duration || "",
    score: item.score,
    reason: item.reason,
  }));
  if (!play) {
    return {
      ok: true,
      query,
      searched: true,
      found: true,
      playing: false,
      videoTitle: found.title,
      videoUrl: found.url,
      top: publicCandidates[0],
      candidates: publicCandidates,
      url: (searchTab && searchTab.url) || searchUrl,
    };
  }

  await chrome.tabs.update(tab.id, { url: found.url, active: true });
  await waitForLoad(tab.id, 15000);
  await new Promise((r) => setTimeout(r, 800));

  const playing = !!(await runInTab(tab.id, async () => {
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      const video = document.querySelector("video");
      if (video) {
        if (!video.paused) return true;
        try {
          await video.play();
        } catch (e) {
          /* autoplay may require a click */
        }
        if (!video.paused) return true;
        const btn = document.querySelector(
          ".ytp-play-button, button[aria-label*='Play'], button[aria-label*='play']"
        );
        if (btn) {
          try {
            btn.click();
          } catch (e) {
            /* ignore */
          }
        }
        await new Promise((r) => setTimeout(r, 400));
        if (!video.paused) return true;
      } else {
        await new Promise((r) => setTimeout(r, 350));
      }
    }
    return false;
  }));

  const finalTab = await chrome.tabs.get(tab.id).catch(() => searchTab);
  const finalUrl = (finalTab && finalTab.url) || found.url;
  return {
    ok: playing,
    error: playing
      ? ""
      : "Opened '" +
        found.title +
        "' but YouTube playback did not start. The page may require a click on the video player.",
    query,
    searched: true,
    found: true,
    playing,
    videoTitle: found.title,
    videoUrl: found.url,
    pageTitle: (finalTab && finalTab.title) || "",
    top: publicCandidates[0],
    candidates: publicCandidates,
    url: finalUrl,
  };
}

async function readPage({ max_chars }) {
  const tab = await activeTab();
  const limit = Math.max(500, Math.min(Number(max_chars) || 12000, 40000));
  const data = await runInTab(tab.id, () => {
    const body = document.body;
    return {
      url: location.href,
      title: document.title,
      text: body ? body.innerText || body.textContent || "" : "",
    };
  });
  const text = (data && data.text) || "";
  return {
    url: (data && data.url) || tab.url,
    title: (data && data.title) || tab.title,
    text: text.slice(0, limit),
    length: text.length,
    truncated: text.length > limit,
  };
}

async function inspectFormFields({ max_fields }) {
  const tab = await activeTab();
  const cap = Math.max(1, Math.min(Number(max_fields) || 40, 120));
  const fields = await runInTab(
    tab.id,
    (limit) => {
      const clean = (value) =>
        String(value || "")
          .replace(/\s+/g, " ")
          .trim();
      const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return (
          (rect.width > 0 || rect.height > 0) &&
          style.visibility !== "hidden" &&
          style.display !== "none" &&
          style.opacity !== "0"
        );
      };
      const labelFor = (el) => {
        const aria = clean(el.getAttribute("aria-label"));
        if (aria) return aria;
        const id = el.getAttribute("id");
        if (id) {
          const explicit = document.querySelector(
            `label[for="${CSS.escape(id)}"]`
          );
          if (explicit) {
            const text = clean(explicit.innerText || explicit.textContent);
            if (text) return text;
          }
        }
        const wrapping = el.closest("label");
        if (wrapping) {
          const text = clean(wrapping.innerText || wrapping.textContent);
          if (text) return text.slice(0, 180);
        }
        return (
          clean(el.getAttribute("placeholder")) ||
          clean(el.getAttribute("title")) ||
          clean(el.getAttribute("name")) ||
          clean(el.getAttribute("id")) ||
          clean(el.innerText) ||
          "(unlabeled)"
        );
      };
      const selectorFor = (el) => {
        const id = el.getAttribute("id");
        if (id) return `#${CSS.escape(id)}`;
        const name = el.getAttribute("name");
        if (name) {
          const tag = el.tagName.toLowerCase();
          const same = document.querySelectorAll(`${tag}[name="${CSS.escape(name)}"]`);
          if (same.length === 1) return `${tag}[name="${CSS.escape(name)}"]`;
        }
        return "";
      };
      const nodes = Array.from(
        document.querySelectorAll(
          'input:not([type="hidden"]), textarea, select, [contenteditable="true"], [contenteditable=""], button[type="submit"], button, input[type="submit"], input[type="button"]'
        )
      ).filter(visible);
      const out = [];
      for (const el of nodes) {
        const tag = el.tagName.toLowerCase();
        const type =
          (el.getAttribute("type") || "").toLowerCase() ||
          (tag === "textarea" ? "textarea" : tag === "select" ? "select" : "text");
        const isButton =
          (tag === "button" || type === "submit" || type === "button" || type === "reset") &&
          tag !== "input";
        if (tag === "button" || type === "submit" || type === "button") {
          const text = clean(el.innerText || el.value || el.getAttribute("aria-label"));
          if (!text) continue;
        }
        const field = {
          tag,
          type,
          label: labelFor(el),
          selector: selectorFor(el),
          name: el.getAttribute("name") || "",
          id: el.getAttribute("id") || "",
          placeholder: el.getAttribute("placeholder") || "",
          required: !!el.required || el.getAttribute("aria-required") === "true",
          disabled: !!el.disabled,
          readOnly: !!el.readOnly,
          isButton: isButton || type === "submit" || type === "button" || type === "reset",
          value:
            type === "password"
              ? el.value
                ? "(filled)"
                : ""
              : type === "checkbox" || type === "radio"
                ? !!el.checked
                : clean(el.value || "").slice(0, 200),
        };
        if (tag === "select") {
          field.options = Array.from(el.options || [])
            .slice(0, 40)
            .map((option) => ({
              value: option.value,
              text: clean(option.textContent).slice(0, 100),
              selected: option.selected,
            }));
        }
        out.push(field);
        if (out.length >= limit) break;
      }
      return out;
    },
    [cap]
  );
  return {
    url: tab.url,
    count: Array.isArray(fields) ? fields.length : 0,
    fields: Array.isArray(fields) ? fields : [],
  };
}

async function fillForm({ fields, selector, value }) {
  const tab = await activeTab();
  const list = Array.isArray(fields)
    ? fields
    : selector !== undefined && value !== undefined
      ? [{ selector, value }]
      : [];
  if (!list.length) throw new Error("Provide fields to fill or a selector and value.");
  const result = await runInTab(
    tab.id,
    (items) => {
      const clean = (input) =>
        String(input || "")
          .replace(/\s+/g, " ")
          .trim();
      const visible = (el) => {
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return (
          (rect.width > 0 || rect.height > 0) &&
          style.visibility !== "hidden" &&
          style.display !== "none"
        );
      };
      const normalized = (input) => clean(input).toLowerCase();
      const labelFor = (el) => {
        const aria = clean(el.getAttribute("aria-label"));
        if (aria) return aria;
        const id = el.getAttribute("id");
        if (id) {
          const explicit = document.querySelector(
            `label[for="${CSS.escape(id)}"]`
          );
          if (explicit) return clean(explicit.innerText || explicit.textContent);
        }
        const wrapping = el.closest("label");
        if (wrapping) return clean(wrapping.innerText || wrapping.textContent);
        return (
          clean(el.getAttribute("placeholder")) ||
          clean(el.getAttribute("title")) ||
          clean(el.getAttribute("name")) ||
          ""
        );
      };
      const candidates = () =>
        Array.from(
          document.querySelectorAll(
            'input:not([type="hidden"]):not([type="submit"]):not([type="button"]), textarea, select, [contenteditable="true"], [contenteditable=""]'
          )
        ).filter(visible);
      const findField = (item) => {
        if (item.selector) {
          try {
            const el = document.querySelector(item.selector);
            if (el) return el;
          } catch (e) {
            /* invalid selector, fall through */
          }
        }
        const wantedName = normalized(item.name);
        const wantedLabel = normalized(item.label);
        return (
          candidates().find((el) => {
            const name = normalized(el.getAttribute("name"));
            const id = normalized(el.getAttribute("id"));
            const label = normalized(labelFor(el));
            if (wantedName && (name === wantedName || id === wantedName)) return true;
            if (wantedLabel && label && (label === wantedLabel || label.includes(wantedLabel))) {
              return true;
            }
            return false;
          }) || null
        );
      };
      const results = [];
      for (const item of items) {
        const target = findField(item || {});
        if (!target) {
          results.push({
            filled: false,
            selector: (item && item.selector) || "",
            label: (item && item.label) || "",
            error: "No matching visible field found.",
          });
          continue;
        }
        const type = (target.getAttribute("type") || "").toLowerCase();
        const nextValue = item.value === undefined || item.value === null ? "" : String(item.value);
        const clear = item.clear !== false;
        target.scrollIntoView({ block: "center" });
        try {
          target.focus();
        } catch (e) {
          /* ignore */
        }
        if (target.tagName === "SELECT") {
          const option = Array.from(target.options).find(
            (candidate) =>
              candidate.value === nextValue ||
              normalized(candidate.textContent) === normalized(nextValue)
          );
          if (!option) {
            results.push({
              filled: false,
              label: labelFor(target),
              error: "No matching select option.",
            });
            continue;
          }
          target.value = option.value;
          target.dispatchEvent(new Event("input", { bubbles: true }));
          target.dispatchEvent(new Event("change", { bubbles: true }));
        } else if (type === "checkbox" || type === "radio") {
          const truthy = /^(?:true|yes|1|on|checked|agree)$/i.test(nextValue.trim());
          target.checked = truthy;
          target.dispatchEvent(new Event("input", { bubbles: true }));
          target.dispatchEvent(new Event("change", { bubbles: true }));
        } else if (target.isContentEditable) {
          const selection = window.getSelection && window.getSelection();
          if (selection) {
            const range = document.createRange();
            range.selectNodeContents(target);
            if (!clear) range.collapse(false);
            selection.removeAllRanges();
            selection.addRange(range);
          }
          let handled = false;
          try {
            if (nextValue) {
              handled = document.execCommand("insertText", false, nextValue);
            } else if (clear) {
              handled = document.execCommand("delete", false);
            } else {
              handled = true;
            }
          } catch (e) {
            handled = false;
          }
          if (!handled) {
            target.textContent = clear
              ? nextValue
              : (target.textContent || "") + nextValue;
            target.dispatchEvent(
              new InputEvent("input", {
                bubbles: true,
                composed: true,
                inputType: nextValue ? "insertText" : "deleteContentBackward",
                data: nextValue || null,
              })
            );
          }
          target.dispatchEvent(new Event("change", { bubbles: true }));
        } else {
          const proto =
            target instanceof HTMLTextAreaElement
              ? HTMLTextAreaElement.prototype
              : HTMLInputElement.prototype;
          const desc = Object.getOwnPropertyDescriptor(proto, "value");
          const next = clear ? nextValue : (target.value || "") + nextValue;
          if (desc && desc.set) desc.set.call(target, next);
          else target.value = next;
          target.dispatchEvent(new Event("input", { bubbles: true }));
          target.dispatchEvent(new Event("change", { bubbles: true }));
        }
        results.push({
          filled: true,
          label: labelFor(target),
          selector: item.selector || "",
          value: type === "password" ? "(filled)" : nextValue.slice(0, 200),
        });
      }
      return results;
    },
    [list]
  );
  return {
    url: tab.url,
    submitted: false,
    count: Array.isArray(result) ? result.filter((item) => item.filled).length : 0,
    fields: Array.isArray(result) ? result : [],
    note: "Form filled but not submitted. Ask the user for approval before submitting.",
  };
}

async function extractLinks({ limit }) {
  const tab = await activeTab();
  const max = Math.max(1, Math.min(Number(limit) || 30, 100));
  const links = await runInTab(
    tab.id,
    (cap) => {
      const out = [];
      const seen = new Set();
      for (const a of document.querySelectorAll("a[href]")) {
        const href = a.href;
        if (!href || seen.has(href)) continue;
        const text = (a.innerText || a.textContent || "").replace(/\s+/g, " ").trim();
        if (!text) continue;
        const rect = a.getBoundingClientRect();
        const style = getComputedStyle(a);
        if (rect.width === 0 && rect.height === 0) continue;
        if (style.visibility === "hidden" || style.display === "none") continue;
        seen.add(href);
        out.push({ text: text.slice(0, 140), href });
        if (out.length >= cap) break;
      }
      return out;
    },
    [max]
  );
  return { url: tab.url, count: (links || []).length, links: links || [] };
}

async function clickElement({ selector, text, index }) {
  const tab = await activeTab();
  const result = await runInTab(
    tab.id,
    (selector, text, index) => {
      const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return (
          r.width > 0 &&
          r.height > 0 &&
          s.visibility !== "hidden" &&
          s.display !== "none" &&
          s.opacity !== "0"
        );
      };
      const labelOf = (el) =>
        norm(
          el.innerText ||
            el.value ||
            el.getAttribute("aria-label") ||
            el.getAttribute("title")
        );
      let matches = [];
      if (selector) {
        try {
          const el = document.querySelector(selector);
          if (el && visible(el)) matches = [el];
        } catch (e) {
          /* invalid selector */
        }
      }
      if (!matches.length && text) {
        const target = norm(text);
        const candidates = Array.from(
          document.querySelectorAll(
            'a, button, [role="button"], [role="link"], [role="menuitem"], [role="tab"], input[type="submit"], input[type="button"], summary, label, [onclick]'
          )
        ).filter(visible);
        matches = candidates.filter((el) => labelOf(el) === target);
        if (!matches.length) {
          matches = candidates.filter((el) => labelOf(el).includes(target));
        }
      }
      if (!matches.length) return { clicked: false, error: "No matching element found." };
      const el = matches[Math.min(Math.max(index | 0, 0), matches.length - 1)];
      if (
        el.disabled ||
        el.getAttribute("aria-disabled") === "true" ||
        el.getAttribute("disabled") !== null
      ) {
        return {
          clicked: false,
          error: "Matching element is disabled.",
          tag: el.tagName,
          matches: matches.length,
        };
      }
      el.scrollIntoView({ block: "center", inline: "center" });
      try {
        el.focus({ preventScroll: true });
      } catch (e) {
        /* ignore */
      }
      if (typeof el.click === "function") {
        el.click();
      } else {
        el.dispatchEvent(
          new MouseEvent("click", { bubbles: true, cancelable: true, view: window })
        );
      }
      return {
        clicked: true,
        tag: el.tagName,
        text: (
          el.innerText ||
          el.value ||
          el.getAttribute("aria-label") ||
          ""
        )
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 140),
        href: el.href || null,
        matches: matches.length,
      };
    },
    [selector || "", text || "", Number(index) || 0]
  );
  return { url: tab.url, ...(result || { clicked: false, error: "No result." }) };
}

async function typeInto({ selector, text, submit, clear }) {
  const tab = await activeTab();
  const value = String(text === undefined || text === null ? "" : text);
  const result = await runInTab(
    tab.id,
    async (selector, value, submit, clear) => {
      const visible = (el) => {
        if (!el || !el.getBoundingClientRect) return false;
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return (
          r.width > 0 &&
          r.height > 0 &&
          s.visibility !== "hidden" &&
          s.display !== "none" &&
          s.opacity !== "0"
        );
      };
      const isDisabled = (el) =>
        !!el.disabled ||
        el.getAttribute("aria-disabled") === "true" ||
        el.getAttribute("disabled") !== null;
      const insertContentEditable = (el, text, replace) => {
        try {
          el.focus({ preventScroll: true });
        } catch (e) {
          /* ignore */
        }
        const selection = window.getSelection && window.getSelection();
        if (selection) {
          const range = document.createRange();
          range.selectNodeContents(el);
          if (!replace) range.collapse(false);
          selection.removeAllRanges();
          selection.addRange(range);
        }
        let handled = false;
        try {
          if (text) {
            handled = document.execCommand("insertText", false, text);
          } else if (replace) {
            handled = document.execCommand("delete", false);
          } else {
            handled = true;
          }
        } catch (e) {
          handled = false;
        }
        if (!handled) {
          el.textContent = replace ? text : (el.textContent || "") + text;
          el.dispatchEvent(
            new InputEvent("input", {
              bubbles: true,
              composed: true,
              inputType: text ? "insertText" : "deleteContentBackward",
              data: text || null,
            })
          );
        }
        el.dispatchEvent(new Event("change", { bubbles: true }));
      };
      const findSubmitButton = (root) => {
        if (!root || typeof root.querySelectorAll !== "function") return null;
        const selectors = [
          'button[data-testid="send-button"]',
          'button[aria-label*="send" i]',
          'button[aria-label*="submit" i]',
          '[role="button"][aria-label*="send" i]',
          '[role="button"][aria-label*="submit" i]',
          'button[title*="send" i]',
          'button[type="submit"]',
          'input[type="submit"]',
        ];
        for (const item of selectors) {
          const found = Array.from(root.querySelectorAll(item)).find(
            (button) => visible(button) && !isDisabled(button)
          );
          if (found) return found;
        }
        return (
          Array.from(root.querySelectorAll('button, [role="button"]')).find(
            (button) =>
              visible(button) &&
              !isDisabled(button) &&
              /^(send|submit|ask|search)$/i.test(
                (button.innerText ||
                  button.getAttribute("aria-label") ||
                  button.getAttribute("title") ||
                  "").trim()
              )
          ) || null
        );
      };

      let el = null;
      let matchedBy = "selector";
      if (selector) {
        try {
          const candidate = document.querySelector(selector);
          if (candidate && visible(candidate)) el = candidate;
        } catch (e) {
          /* invalid selector */
        }
      }
      if (!el) {
        matchedBy = "auto";
        const candidates = Array.from(
          document.querySelectorAll(
            'textarea, input:not([type="hidden"]):not([type="submit"]):not([type="button"]):not([type="checkbox"]):not([type="radio"]), [contenteditable="true"], [contenteditable=""]'
          )
        ).filter(visible);
        el =
          candidates.find((candidate) => candidate.id === "prompt-textarea") ||
          candidates.find(
            (candidate) =>
              candidate.isContentEditable &&
              candidate.getAttribute("role") === "textbox"
          ) ||
          candidates[0] ||
          null;
      }
      if (!el) return { typed: false, error: "No visible input field found." };
      const isEditable =
        el.isContentEditable ||
        el.tagName === "INPUT" ||
        el.tagName === "TEXTAREA";
      if (!isEditable) {
        return { typed: false, error: "Matched element is not an editable field." };
      }
      if (isDisabled(el)) {
        return { typed: false, error: "Input field is disabled." };
      }
      el.scrollIntoView({ block: "center" });
      try {
        el.focus({ preventScroll: true });
      } catch (e) {
        /* ignore */
      }
      if (el.isContentEditable) {
        insertContentEditable(el, value, clear);
      } else {
        const proto =
          el instanceof HTMLTextAreaElement
            ? HTMLTextAreaElement.prototype
            : HTMLInputElement.prototype;
        const desc = Object.getOwnPropertyDescriptor(proto, "value");
        const next = clear ? value : (el.value || "") + value;
        if (desc && desc.set) desc.set.call(el, next);
        else el.value = next;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }

      let submitted = false;
      let submitMethod = "";
      if (submit) {
        await new Promise((resolve) => setTimeout(resolve, 120));
        const form = el.closest ? el.closest("form") : null;
        let button = form ? findSubmitButton(form) : null;
        if (!button) {
          let scope = el.parentElement;
          for (let depth = 0; !button && scope && depth < 6; depth += 1) {
            button = findSubmitButton(scope);
            scope = scope.parentElement;
          }
        }
        if (button) {
          button.click();
          submitted = true;
          submitMethod = "button";
        } else if (form && typeof form.requestSubmit === "function") {
          form.requestSubmit();
          submitted = true;
          submitMethod = "form";
        } else {
          for (const type of ["keydown", "keypress", "keyup"]) {
            el.dispatchEvent(
              new KeyboardEvent(type, {
                key: "Enter",
                code: "Enter",
                keyCode: 13,
                which: 13,
                bubbles: true,
                cancelable: true,
              })
            );
          }
          submitted = true;
          submitMethod = "enter-key";
        }
      }
      return {
        typed: true,
        submitted,
        submitMethod,
        tag: el.tagName,
        contentEditable: !!el.isContentEditable,
        matchedBy,
        valueLength: value.length,
      };
    },
    [selector || "", value, !!submit, clear !== false]
  );
  return { url: tab.url, ...(result || { typed: false, error: "No result." }) };
}

async function pressKey({ key }) {
  const tab = await activeTab();
  const result = await runInTab(
    tab.id,
    (key) => {
      const codes = {
        Enter: 13,
        Escape: 27,
        Tab: 9,
        Backspace: 8,
        " ": 32,
        ArrowUp: 38,
        ArrowDown: 40,
        ArrowLeft: 37,
        ArrowRight: 39,
        PageUp: 33,
        PageDown: 34,
        Home: 36,
        End: 35,
      };
      const el = document.activeElement || document.body;
      for (const type of ["keydown", "keypress", "keyup"]) {
        el.dispatchEvent(
          new KeyboardEvent(type, {
            key,
            code: key,
            keyCode: codes[key] || 0,
            which: codes[key] || 0,
            bubbles: true,
            cancelable: true,
          })
        );
      }
      if (key === "Enter" && el.closest) {
        const form = el.closest("form");
        if (form && typeof form.requestSubmit === "function") form.requestSubmit();
      }
      return { pressed: key };
    },
    [String(key || "")]
  );
  return { url: tab.url, ...(result || { pressed: key }) };
}

async function controlVideo({ action, seconds }) {
  const tab = await activeTab();
  const act = String(action || "toggle").toLowerCase();
  const allowed = [
    "play",
    "pause",
    "toggle",
    "stop",
    "mute",
    "unmute",
    "seek",
    "fullscreen",
  ];
  if (!allowed.includes(act)) {
    throw new Error(
      "Unsupported video action. Use one of: " + allowed.join(", ") + "."
    );
  }
  const requestedSeconds = Number(seconds);
  if (act === "seek" && !Number.isFinite(requestedSeconds)) {
    return {
      ok: false,
      action: act,
      error: "Seeking requires seconds as a finite number.",
      url: tab.url,
      title: tab.title,
    };
  }
  const result = await runInTab(
    tab.id,
    async (act, requestedSeconds) => {
      const all = Array.from(document.querySelectorAll("video, audio"));
      const media =
        all.find((item) => {
          const rect = item.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0;
        }) ||
        all[0] ||
        null;
      if (!media) {
        return {
          ok: false,
          action: act,
          error: "No video or audio element was found on this page.",
        };
      }
      const before = {
        paused: media.paused,
        muted: media.muted,
        currentTime: media.currentTime,
        duration: Number.isFinite(media.duration) ? media.duration : null,
        volume: media.volume,
        fullscreen: Boolean(document.fullscreenElement),
      };
      let error = "";
      let seekTarget = null;
      let fullscreenTarget = null;
      try {
        if (act === "play" || (act === "toggle" && media.paused)) {
          try {
            await media.play();
          } catch (e) {
            /* autoplay may be blocked; try the page's play button below */
          }
          if (media.paused) {
            const playButton = document.querySelector(
              ".ytp-play-button, .vjs-play-control, button[aria-label*='Play'], button[aria-label*='play']"
            );
            if (playButton) {
              try {
                playButton.click();
              } catch (e) {
                /* ignore */
              }
              await new Promise((resolve) => setTimeout(resolve, 250));
            }
          }
        } else if (act === "pause" || act === "toggle" || act === "stop") {
          media.pause();
          if (act === "stop") {
            try {
              media.currentTime = 0;
            } catch (e) {
              /* ignore */
            }
          }
        } else if (act === "mute") {
          media.muted = true;
        } else if (act === "unmute") {
          media.muted = false;
          if (media.volume === 0) media.volume = 1;
        } else if (act === "seek") {
          const limit = Number.isFinite(media.duration)
            ? media.duration
            : Math.max(0, requestedSeconds);
          seekTarget = Math.max(0, Math.min(requestedSeconds, limit));
          media.currentTime = seekTarget;
        } else if (act === "fullscreen") {
          if (document.fullscreenElement) {
            fullscreenTarget = false;
            await document.exitFullscreen();
          } else {
            fullscreenTarget = true;
            const target =
              media.closest(".html5-video-player, .video-js, [class*='player']") ||
              media;
            if (target.requestFullscreen) {
              await target.requestFullscreen();
            } else {
              error = "This player does not expose a fullscreen target.";
            }
          }
        }
      } catch (e) {
        error = e && e.message ? e.message : String(e);
      }
      return {
        ok: !error,
        action: act,
        error,
        title: document.title,
        before,
        paused: media.paused,
        muted: media.muted,
        currentTime: media.currentTime,
        duration: Number.isFinite(media.duration) ? media.duration : null,
        volume: media.volume,
        fullscreen: Boolean(document.fullscreenElement),
        seekTarget,
        fullscreenTarget,
      };
    },
    [act, requestedSeconds]
  );

  await new Promise((resolve) => setTimeout(resolve, 450));
  const verified = await runInTab(tab.id, () => {
    const all = Array.from(document.querySelectorAll("video, audio"));
    const media =
      all.find((item) => {
        const rect = item.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      }) ||
      all[0] ||
      null;
    if (!media) return null;
    return {
      paused: media.paused,
      muted: media.muted,
      currentTime: media.currentTime,
      duration: Number.isFinite(media.duration) ? media.duration : null,
      volume: media.volume,
      fullscreen: Boolean(document.fullscreenElement),
    };
  });

  const response = { url: tab.url, title: tab.title, ...(result || {}), verified };
  if (!response.ok) {
    if (!response.error) response.error = "The video action failed.";
    return response;
  }
  let verifyError = "";
  if (!verified) {
    verifyError = "Could not observe the video player after the action.";
  } else if (act === "play" && verified.paused) {
    verifyError =
      "Playback did not start. The page may require a click on the video player.";
  } else if (act === "pause" && !verified.paused) {
    verifyError = "The video is still playing after pause was requested.";
  } else if (act === "toggle") {
    const expectedPaused = !(result && result.before && result.before.paused);
    if (verified.paused !== expectedPaused) {
      verifyError = "Playback did not toggle to the expected state.";
    }
  } else if (act === "stop") {
    if (!verified.paused) {
      verifyError = "The video is still playing after stop was requested.";
    } else if (verified.currentTime > 1) {
      verifyError = "Playback paused but did not return to the start.";
    }
  } else if (act === "mute" && !verified.muted) {
    verifyError = "The video is not muted after mute was requested.";
  } else if (act === "unmute" && verified.muted) {
    verifyError = "The video is still muted after unmute was requested.";
  } else if (act === "seek") {
    const target = Number(result && result.seekTarget);
    if (
      !Number.isFinite(target) ||
      Math.abs(verified.currentTime - target) > Math.max(2, target * 0.02)
    ) {
      verifyError =
        "The video did not seek to the requested time (expected " +
        target +
        "s, observed " +
        verified.currentTime.toFixed(1) +
        "s).";
    }
  } else if (act === "fullscreen") {
    const expectedFullscreen = !(result && result.before && result.before.fullscreen);
    if (verified.fullscreen !== expectedFullscreen) {
      verifyError = "The fullscreen state did not change as requested.";
    }
  }
  if (verifyError) {
    response.ok = false;
    response.error = verifyError;
  }
  return response;
}

async function scrollPage({ direction, amount }) {
  const tab = await activeTab();
  const dir = String(direction || "down").toLowerCase();
  const screens = Math.max(1, Math.min(Number(amount) || 1, 10));
  const result = await runInTab(
    tab.id,
    (dir, screens) => {
      const step = Math.max(
        200,
        Math.round((window.innerHeight || 800) * 0.85 * screens)
      );
      if (dir === "top") window.scrollTo({ top: 0, behavior: "smooth" });
      else if (dir === "bottom")
        window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" });
      else window.scrollBy({ top: dir === "up" ? -step : step, behavior: "smooth" });
      return {
        direction: dir,
        scrollY: Math.round(window.scrollY),
        scrollHeight: document.documentElement.scrollHeight,
      };
    },
    [dir, screens]
  );
  return { url: tab.url, ...(result || { direction: dir }) };
}

async function goBack() {
  const tab = await activeTab();
  const result = await runInTab(tab.id, () => {
    history.back();
    return { ok: true };
  });
  return { url: tab.url, ...(result || { ok: true }) };
}

async function closeTab({ tab_id }) {
  let id = Number(tab_id);
  if (!Number.isFinite(id)) {
    const tab = await activeTab();
    id = tab.id;
  }
  await chrome.tabs.remove(id);
  return { closed: true, tab_id: id };
}

const handlers = {
  ping,
  get_active_tab: getActiveTab,
  list_tabs: listTabs,
  switch_tab: switchTab,
  open_url: openUrl,
  search_web: searchWeb,
  youtube_search_and_play: youtubeSearchAndPlay,
  read_page: readPage,
  inspect_form_fields: inspectFormFields,
  fill_form: fillForm,
  extract_links: extractLinks,
  click: clickElement,
  type: typeInto,
  press_key: pressKey,
  control_video: controlVideo,
  scroll: scrollPage,
  go_back: goBack,
  close_tab: closeTab,
};

async function handleMessage(event) {
  let message;
  try {
    message = JSON.parse(event.data);
  } catch (e) {
    return;
  }
  if (!message || !message.action) return;
  const { id, action, params } = message;
  try {
    const handler = handlers[action];
    if (!handler) throw new Error("Unknown action: " + action);
    const result = await handler(params || {});
    send({ id, ok: true, result });
  } catch (e) {
    send({ id, ok: false, error: e && e.message ? e.message : String(e) });
  }
}

function backendUrlWithToken() {
  if (!AUTH_TOKEN) return BACKEND_URL;
  try {
    const url = new URL(BACKEND_URL);
    url.searchParams.set("token", AUTH_TOKEN);
    return url.toString();
  } catch (e) {
    return BACKEND_URL;
  }
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  let socket;
  try {
    socket = new WebSocket(backendUrlWithToken());
  } catch (e) {
    scheduleReconnect();
    return;
  }
  ws = socket;
  socket.onopen = () => {
    if (ws !== socket) return;
    reconnectDelay = 1000;
    setBadge(true);
    startPing();
  };
  socket.onmessage = handleMessage;
  socket.onerror = () => {
    try {
      socket.close();
    } catch (e) {
      /* ignore */
    }
  };
  socket.onclose = (event) => {
    if (ws !== socket) return;
    ws = null;
    setBadge(false);
    stopPing();
    if (manualClose) {
      manualClose = false;
      return;
    }
    // Keep retrying with backoff (up to 15s) even after auth/origin rejection
    // so the bridge reconnects as soon as the backend is configured.
    scheduleReconnect();
  };
}

chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  connect();
});
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === KEEPALIVE_ALARM) connect();
});
chrome.action.onClicked.addListener(() => {
  if (ws && ws.readyState === WebSocket.OPEN) {
    manualClose = true;
    try {
      ws.close();
    } catch (e) {
      /* ignore */
    }
  } else {
    manualClose = false;
    reconnectDelay = 1000;
    connect();
  }
});

chrome.storage.onChanged.addListener((changes) => {
  if (!changes.backendUrl && !changes.authToken) return;
  if (changes.backendUrl) {
    BACKEND_URL = changes.backendUrl.newValue || DEFAULT_BACKEND;
  }
  if (changes.authToken) {
    AUTH_TOKEN = changes.authToken.newValue || "";
  }
  manualClose = false;
  try {
    if (ws) ws.close();
  } catch (e) {
    /* ignore */
  }
  ws = null;
  reconnectDelay = 1000;
  connect();
});

setBadge(false);
chrome.storage.local.get(
  { backendUrl: DEFAULT_BACKEND, authToken: "" },
  (items) => {
    if (items && items.backendUrl) BACKEND_URL = items.backendUrl;
    if (items && items.authToken) AUTH_TOKEN = items.authToken;
    connect();
  }
);
