/** Shorthand for querySelector. */
const $ = (selector, root = document) => root.querySelector(selector);

/** Create an element. Strings become text, never HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c != null));
  return node;
}

// ---------- Server ----------

/** Call the server. Throws an Error whose message can be shown to the user. */
async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("The app's server is not responding. Is it still running in the terminal?");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status}).`);
  }
  return response;
}
/** Call the server and parse the JSON answer. */
const getJson = async (path, options) => (await api(path, options)).json();
/** Fetch options for a POST with a JSON body. */
const jsonBody = (value) => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value),
});

/** Follow a model call. Calls onText with all text so far; returns the final result. */
async function follow(path, options, onText) {
  const response = await api(path, { method: "POST", ...options });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", text = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      // The server keeps working, so a retry can pick up the finished result.
      throw Object.assign(new Error("The connection was lost before the answer was complete."), { lost: true });
    }
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      const event = JSON.parse(line);
      if (event.type === "text") onText?.(text += event.text);
      if (event.type === "error") throw new Error(event.message);
      if (event.type === "done") return event.result;
    }
  }
}

// ---------- Rendering model text ----------

/** Math in model text: $$..$$, \[..\], \(..\) and $..$. Code spans match first, so they are left alone. */
const MATH = /(```[\s\S]*?```|`[^`\n]*`)|\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)((?:\\[\s\S]|[^$\\\n])+?)(?<!\s)\$(?!\d)/g;
/** A citation such as [[b3]], [[b3,b7]], [[b3-b5]], [b3] or [[b3],[b7]]. Keep in step with CITATION in sections.py. */
const CITE = /\s*\[\[?\s*(b\d+\]?(?:\s*[-–,]\s*\[?b\d+\]?)*)\s*\]?\]/g;

/** The block IDs of one citation, with ranges expanded and unknown IDs dropped. */
function expandIds(group) {
  return group.split(",").flatMap((item) => {
    const ends = [...item.matchAll(/b(\d+)/g)].map((m) => Number(m[1]));
    const last = Math.min(ends.at(-1), ends[0] + 200);
    return Array.from({ length: Math.max(0, last - ends[0] + 1) }, (_, i) => `b${ends[0] + i}`);
  }).filter((id) => paper?.byId.has(id));
}

/** A small "p. 5" button that shows the given blocks in the original. */
function citeButton(ids) {
  const pages = [...new Set(ids.map((id) => paper.byId.get(id).page))];
  const label = pages.length > 1 ? `p. ${pages[0]}–${pages.at(-1)}` : `p. ${pages[0]}`;
  return el("button", { class: "cite", type: "button", title: "Show this passage in the original",
    onclick: (event) => {
      document.querySelectorAll(".cite.on").forEach((b) => b.classList.remove("on"));
      event.currentTarget.classList.add("on");
      showInOriginal(ids);
    } }, label);
}

/** Markdown with math and citations, as a safe DOM fragment. */
function render(text) {
  const slots = [];
  const slot = (make) => `${slots.push(make) - 1}`;
  const math = (tex, displayMode) => slot(() => {
    const span = el("span");
    katex.render(tex, span, { displayMode, throwOnError: false, trust: false });
    return span;
  });
  const source = text
    .replace(MATH, (all, code, d1, d2, i1, i2) =>
      code ? all : d1 ?? d2 ? math(d1 ?? d2, true) : math(i1 ?? i2, false))
    .replace(CITE, (_, group) => {
      const ids = expandIds(group);
      return ids.length ? " " + slot(() => citeButton(ids)) : "";
    })
    .replace(/\s*(?<!\\)\[\[?(?:\s*b[^\]]*)?$/, ""); // a citation that is still being streamed
  const fragment = DOMPurify.sanitize(marked.parse(source, { gfm: true }), {
    RETURN_DOM_FRAGMENT: true, USE_PROFILES: { html: true },
    FORBID_TAGS: ["img", "style", "form", "input", "button", "textarea", "select", "video", "audio"],
    FORBID_ATTR: ["style", "class", "id"],
  });
  const walker = document.createTreeWalker(fragment, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) if (walker.currentNode.data.includes("")) nodes.push(walker.currentNode);
  for (const node of nodes) {
    node.replaceWith(...node.data.split(/(\d+)/).map((part) =>
      part[0] === "" ? slots[Number(part.slice(1, -1))]() : part));
  }
  fragment.querySelectorAll(".cite").forEach((cite) =>
    cite.classList.toggle("after-math", Boolean(cite.previousElementSibling?.querySelector(".katex-display"))));
  fragment.querySelectorAll("a").forEach((a) => { a.target = "_blank"; a.rel = "noopener noreferrer"; });
  fragment.querySelectorAll("table").forEach((t) => {
    const wrap = el("div", { class: "table-wrap" });
    t.replaceWith(wrap);
    wrap.append(t);
  });
  return fragment;
}

/** Redraw streamed text at most ten times a second. */
function liveRenderer(target) {
  let latest = "", timer = null;
  const draw = () => { timer = null; target.replaceChildren(render(latest)); };
  return {
    update(text) { latest = text; timer ??= setTimeout(draw, 100); },
    stop() { clearTimeout(timer); timer = -1; },
  };
}

/** An error message, with a "Try again" button if *retry* is given. */
function errorBox(message, retry) {
  return el("div", { class: "error", role: "alert" }, message,
    retry && el("button", { class: "quiet", onclick: retry }, "Try again"));
}

/** A "busy" line that also shows the seconds waited, from 5 seconds on. */
function working(message) {
  const started = Date.now();
  const node = el("p", { class: "working", role: "status" }, message);
  const timer = setInterval(() => {
    if (!node.isConnected && Date.now() - started > 2000) return clearInterval(timer);
    const seconds = Math.round((Date.now() - started) / 1000);
    if (seconds >= 5) node.textContent = `${message} ${seconds} s`;
  }, 1000);
  return node;
}

// ---------- State and routing ----------

let paper = null;    // the open paper, plus byId: Map of blocks
let section = null;  // the open section
let leave = new AbortController(); // aborted when the user opens something else

const view = $("#view");
/** The sections that can be opened, in reading order. */
const readable = () => paper.map.sections.filter((s) => s.readable);
/** The address of a section. The address is the only navigation state. */
const sectionHash = (sid) => `#/${paper.id}/${sid}`;

/** Show what the address asks for: the library, the mapping screen or a section. */
async function route() {
  leave.abort();
  leave = new AbortController();
  const signal = leave.signal;
  const [, pid, sid] = location.hash.split("/");
  try {
    if (!models) await loadModels();
    if (signal.aborted) return;
    if (pid === "models" || models?.chosen === false) return await showWelcome(signal);
    if (!pid) return await showLibrary();
    if (paper?.id !== pid || !paper.map) {
      const loaded = await getJson(`/papers/${pid}`, { signal });
      if (signal.aborted) return;
      loaded.byId = new Map(loaded.blocks.map((b) => [b.id, b]));
      paper = loaded;
      section = null;
      showHeader();
      if (!paper.map) return await showMapping(signal);
      buildReading();
    } else if (!$("#reading")) {
      showHeader();
      buildReading();
    }
    const target = readable().find((s) => s.id === sid)
      ?? readable().find((s) => s.id === paper.current)
      ?? readable().find((s) => !paper.read.includes(s.id)) ?? readable()[0];
    if (target.id !== sid) return location.replace(sectionHash(target.id));
    await openSection(target, signal);
  } catch (error) {
    if (signal.aborted) return;
    view.replaceChildren(el("div", { class: "page" }, errorBox(error.message, route)));
  }
}

/** Update the title, the buttons and the cost in the top bar. */
function showHeader() {
  $("#paper-title").textContent = paper?.title ?? "";
  document.title = paper ? `${paper.title} · paper_cut` : "paper_cut";
  $("#glossary-button").hidden = !paper?.map;
  $("#original-button").hidden = !paper?.map;
  $("#quit-button").hidden = Boolean(paper);
  showUsage(paper?.usage);
}

/** Show what the open paper has cost and its tokens so far. An old total can have an unknown cost. */
function showUsage(usage) {
  const tokens = usage ? usage.input + usage.output : 0;
  const count = tokens >= 1e6 ? `${(tokens / 1e6).toFixed(2)}M` : tokens >= 1000 ? `${Math.round(tokens / 1000)}k` : tokens;
  $("#usage").textContent = !usage ? "" : `Cost: ${usage.cost == null ? "unknown" : `$${usage.cost.toFixed(2)}`} · Tokens: ${count}`;
}

/** Fetch the latest cost from the server. Called after each model call. */
async function refreshUsage() {
  if (!paper) return;
  const { id } = paper;
  const usage = await getJson(`/papers/${id}/usage`).catch(() => null);
  if (usage && paper?.id === id) showUsage(paper.usage = usage);
}

/** Change the reading progress here and on the server. A failed save is ignored. */
function saveProgress(changes) {
  Object.assign(paper, changes);
  api(`/papers/${paper.id}/progress`, jsonBody(changes)).catch(() => {});
}

// ---------- Welcome ----------

/** Choose a model: a free one that fits this computer, or a paid one with an API key. Shown until one is chosen. */
async function showWelcome(signal) {
  paper = section = null;
  showHeader();
  const setup = await getJson("/setup", { signal });
  if (signal.aborted) return;
  const { computer } = setup;
  const status = el("div", { id: "setup-status" });
  const free = el("section", { id: "free" });
  const paid = el("section", { id: "paid" });

  /** Do *prepare*, then start model *name* and go to the papers when it is ready. */
  const run = async (name, prepare) => {
    free.inert = paid.inert = true;
    try {
      await prepare?.();
      models = await getJson(`/models/${encodeURIComponent(name)}`, { method: "POST" });
      drawModels();
      await untilReady(status, signal);
      if (!signal.aborted) location.hash === "" || location.hash === "#/" ? route() : (location.hash = "#/");
    } catch (error) {
      if (signal.aborted) return;
      status.replaceChildren(errorBox(error.message));
      status.scrollIntoView({ block: "nearest" });
    } finally {
      free.inert = paid.inert = false;
    }
  };

  paid.append(el("h2", {}, "Paid models"),
    el("p", { class: "muted" }, "For people who have an API key. Papers are sent to the company, which charges your account for each call. "
      + "These models also read the figures and equations on the page. Prices are in US dollars per million tokens of text, read / written."),
    ...setup.companies.filter((c) => c.models.length).map((c) => companyForm(c, run, status)));
  view.replaceChildren(el("div", { class: "page" },
    el("h1", {}, setup.needed ? "Welcome to paper_cut" : "Models"),
    el("p", {}, "Choose the model that explains your papers. You can change it later."),
    el("p", { class: "muted" }, `This computer: ${computer.name}, ${computer.memory} GB memory`
      + (computer.gpu ? `, ${computer.gpu} (${computer.gpu_memory} GB)` : "")),
    status, free, paid));
  showFree(free, run, signal);
  // A download that is already running, for example after a reload.
  if (models?.chosen && ["downloading", "starting"].includes(models.state)) {
    untilReady(status, signal).then(() => { if (!signal.aborted) status.replaceChildren("The model is ready."); })
      .catch((error) => { if (!signal.aborted) status.replaceChildren(errorBox(error.message)); });
  }
}

/** The models of one company, and the field for its API key. */
function companyForm(company, run, status) {
  const { provider, name, maker } = company;
  const select = el("select", { "aria-label": `${name} model` }, ...company.models.map((m) =>
    el("option", { value: m.name, selected: m.name === models?.current },
      m.prices ? `${m.label} · $${m.prices.map((p) => p.toFixed(2)).join(" / $")}` : m.label)));
  const key = el("input", { type: "password", autocomplete: "off", spellcheck: false,
    placeholder: company.has_key ? "Key saved. Paste another to replace it" : `Paste your ${maker} API key`,
    "aria-label": `${maker} API key` });
  const form = el("form", { class: "company" },
    el("h3", {}, name),
    el("p", { class: "muted" }, `Use ${name} if you have ${/^[AO]/.test(maker) ? "an" : "a"} ${maker} API key. `,
      el("a", { href: company.key_page, target: "_blank", rel: "noopener noreferrer" }, "Get a key")),
    provider === "gemini" ? el("p", { class: "muted" }, "With a free (unpaid) key, Google may use your papers to improve "
      + "its products, and people may read them. Do not use a free key for unpublished papers.") : null,
    el("div", { class: "fields" }, select, key, el("button", { type: "submit" }, "Start")));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const typed = key.value.trim();
    if (!typed && !company.has_key) {
      status.replaceChildren(errorBox(`Paste your ${maker} API key first.`));
      status.scrollIntoView({ block: "nearest" });
      return key.focus();
    }
    run(select.value, typed && (async () => {
      status.replaceChildren(working("Checking the key."));
      const { saved } = await getJson(`/keys/${provider}`, jsonBody({ key: typed, model: select.value }));
      key.value = "";
      company.has_key = true;
      if (!saved) alert("This computer has no password store, so paper_cut forgets the key when it closes.");
    }));
  });
  return form;
}

/** List the free models that fit this computer in *box*. *run* downloads and starts one. */
async function showFree(box, run, signal) {
  const title = el("h2", {}, "Free models");
  box.replaceChildren(title, working("Looking up models that fit this computer."));
  let found;
  try {
    found = (await getJson("/setup/free", { signal })).models;
  } catch (error) {
    if (!signal.aborted) box.replaceChildren(title, errorBox(error.message, () => showFree(box, run, signal)));
    return;
  }
  const row = (m) => {
    const start = (text) => el("button", { class: "link", type: "button", onclick: () => run(m.name) }, text);
    const inUse = models?.current === m.name && models.state === "ready";
    return el("li", {},
      el("span", {},
        el("a", { href: m.page, target: "_blank", rel: "noopener noreferrer", title: "About this model" }, m.label),
        el("span", { class: "muted" }, [m.score != null ? ` · score ${m.score}` : "", m.slow ? " · slow on this computer" : ""].join(""))),
      m.downloaded ? el("span", {}, el("span", { class: "tag done" }, "✓ Downloaded "), inUse ? "in use" : start("Start"))
        : m.problem ? el("span", { class: "muted" }, m.problem) : start(`Download (${m.size})`));
  };
  box.replaceChildren(title,
    el("p", { class: "muted" }, "They run on this computer, and your papers stay here. From the ",
      el("a", { href: "https://artificialanalysis.ai/leaderboards/models?weights=open", target: "_blank", rel: "noopener noreferrer" }, "Artificial Analysis leaderboard"),
      ". They were not tested with paper_cut, and whether they fit is an estimate."),
    ...[["With a score (higher is better)", found.filter((m) => m.score != null)],
      ["Without a score, most downloaded first", found.filter((m) => m.score == null)]]
      .flatMap(([name, group]) => group.length ? [el("h3", {}, name), el("ul", {}, ...group.map(row))] : []),
    ...(found.length ? [] : [el("p", {}, "No free model fits this computer.")]));
}

/** Show the download and loading of the chosen model in *box*. Throws if it fails or is cancelled. */
async function untilReady(box, signal) {
  const bar = el("progress", { "aria-label": "Download" });
  const text = el("p", { role: "status" });
  const cancel = el("button", { class: "quiet", type: "button", onclick: async () => {
    cancel.disabled = true;
    await api("/setup/cancel", { method: "POST" }).catch(() => {});
  } }, "Cancel");
  box.replaceChildren(text, bar, cancel);
  box.scrollIntoView({ block: "nearest" });
  const started = Date.now();
  let first = null;
  while (!signal.aborted) {
    models = await getJson("/models");
    drawModels();
    cancel.hidden = models.state !== "downloading";
    if (!models.chosen) throw new Error("The download was stopped. It continues where it left off when you start it again.");
    if (models.state === "failed") throw new Error(models.message);
    if (models.state === "ready") return;
    if (models.progress) {
      const [done, total] = models.progress;
      first ??= { done, at: Date.now() };
      const speed = (done - first.done) / (Date.now() - first.at); // bytes per ms
      const minutes = speed > 0 && Date.now() - started > 8000 ? Math.ceil((total - done) / speed / 60000) : null;
      Object.assign(bar, { max: total, value: done });
      text.textContent = done >= total ? "Checking the download."
        : `Downloading: ${(done / 1e9).toFixed(1)} of ${(total / 1e9).toFixed(1)} GB`
          + (minutes ? `, about ${minutes} min left. You can leave this page open and do something else.` : "");
    } else {
      bar.removeAttribute("value");
      text.textContent = models.state === "downloading" ? "Downloading llama.cpp, the program that runs the model." : "Loading the model.";
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

$("#quit-button").addEventListener("click", async () => {
  try {
    await api("/quit", { method: "POST" });
  } catch (error) {
    return view.prepend(errorBox(error.message));
  }
  leave.abort();
  clearTimeout(modelTimer);
  $("#top").hidden = true;
  view.replaceChildren(el("div", { class: "page" }, el("h1", {}, "paper_cut has stopped"),
    el("p", {}, "You can close this tab. Your papers are saved.")));
});

// ---------- Library ----------

/** The start screen: upload a PDF or reopen a paper. */
async function showLibrary() {
  paper = section = null;
  showHeader();
  const { papers, model, local, maker } = await getJson("/papers");
  const status = el("div");
  const input = el("input", { type: "file", accept: "application/pdf,.pdf", onchange: () => upload(input.files[0]) });
  const drop = el("label", { id: "drop" }, input, el("strong", {}, "Drop a PDF here, or click to choose one"),
    el("div", { class: "muted" }, local
      ? `The paper is read by ${model}, a model on this computer. Nothing is sent over the network.`
      : `The whole paper is sent to ${maker ?? "the model's company"} (${model}).`));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    upload(e.dataTransfer.files[0]);
  });
  async function upload(file) {
    if (!file) return;
    status.replaceChildren(working(`Reading ${file.name}`));
    const form = new FormData();
    form.append("file", file);
    try {
      const { id } = await getJson("/papers", { method: "POST", body: form });
      location.hash = `#/${id}`;
    } catch (error) {
      status.replaceChildren(errorBox(error.message));
      input.value = "";
    }
  }
  view.replaceChildren(el("div", { class: "page" }, el("h1", {}, "Read a paper"), drop, status,
    papers.length ? el("h2", {}, "Your papers") : null,
    el("ul", { class: "papers" }, ...papers.map((p) => el("li", {}, el("a", { href: `#/${p.id}` },
      el("span", {}, p.title),
      el("span", { class: "muted" }, p.total ? `${p.read} of ${p.total} sections read` : "Not mapped yet")))))));
}

/** Ask the server to map the paper (a paid call), then open it. */
async function showMapping(signal) {
  const box = el("div", {}, working("Mapping the paper. This can take a minute or two."));
  view.replaceChildren(el("div", { class: "page" }, el("h1", {}, paper.title), box));
  try {
    await follow(`/papers/${paper.id}/map`, { signal });
    route();
  } catch (error) {
    if (!signal.aborted) box.replaceChildren(errorBox(error.message, route));
  }
}

// ---------- Reading ----------

/** Build the three panes: sections, clear version and original pages. */
function buildReading() {
  const { map } = paper;
  const about = el("details", { open: !paper.read.length }, el("summary", {}, "About this paper"));
  const problem = el("p"), claim = el("p");
  problem.append(el("strong", {}, "Problem. "), ...inline(map.problem));
  claim.append(el("strong", {}, "Main claim. "), ...inline(map.claim));
  about.append(problem, claim);

  const original = el("section", { id: "original", "aria-label": "Original paper" },
    ...paper.pages.map((size, i) => {
      const sheet = el("div", { class: "sheet", id: `page-${i + 1}` },
        el("img", { loading: "lazy", alt: `Page ${i + 1}`, src: `/api/papers/${paper.id}/pages/${i + 1}.png` }));
      sheet.style.aspectRatio = `${size.width} / ${size.height}`;
      return sheet;
    }));
  const wide = matchMedia("(min-width: 1101px)").matches;
  view.replaceChildren(el("div", { id: "reading", class: wide ? "" : "no-original" },
    el("nav", { id: "map", "aria-label": "Sections" }, about, el("ol", { id: "sections" })),
    el("section", { id: "reader", "aria-label": "Clear version" }), original));
  $("#original-button").setAttribute("aria-pressed", wide);
  drawSections();
}

/** Model text as nodes that fit inside a line, without the paragraph wrapper. */
const inline = (text) => {
  const fragment = render(text);
  return [...fragment.childNodes].flatMap((n) => (n.tagName === "P" ? [...n.childNodes] : [n]));
};

/** Draw the section list with read marks and the current section. */
function drawSections() {
  $("#sections").replaceChildren(...paper.map.sections.map((s) => {
    const read = paper.read.includes(s.id);
    if (!s.readable) return el("li", { class: `l${s.level}` }, el("div", { class: "head" }, s.title));
    const line = el("div", { class: "line" });
    line.append(...inline(s.summary));
    return el("li", { class: `l${s.level}${read ? " read" : ""}` },
      el("button", { "aria-current": String(s.id === section?.id), onclick: () => { location.hash = sectionHash(s.id); } },
        el("div", { class: "name" }, el("span", {}, s.title),
          el("span", { class: `tag ${s.importance}` }, read ? "✓ read" : s.importance)),
        read ? null : line));
  }));
}

/** Show a section: its saved rewrite, or a new one streamed in (a paid call). */
async function openSection(target, signal) {
  section = target;
  saveProgress({ current: target.id });
  drawSections();
  $('#sections [aria-current="true"]')?.scrollIntoView({ block: "nearest" });
  showInOriginal([target.blocks[0]], false);

  const body = el("div", { class: "prose" });
  const writer = el("p", { class: "writer muted" });
  const status = el("div");
  const after = el("div");
  const list = readable();
  const next = list[list.indexOf(target) + 1];
  $("#reader").replaceChildren(el("article", {}, el("h1", {}, target.title), writer, status, body, after));
  $("#reader").scrollTop = 0;

  const { rewrite, chat } = await getJson(`/papers/${paper.id}/sections/${target.id}`, { signal });
  if (signal.aborted) return;
  if (rewrite) finish(rewrite);
  else await write();

  // again: write a new rewrite even if one is saved. This is a paid call.
  async function write(again = false) {
    after.replaceChildren();
    body.replaceChildren();
    writer.textContent = "";
    status.replaceChildren(working(models?.state === "starting"
      ? "Waiting for the model to load, then rewriting this section." : "Rewriting this section."));
    const live = liveRenderer(body);
    try {
      const path = `/papers/${paper.id}/sections/${target.id}/rewrite${again ? "?again=true" : ""}`;
      const result = await follow(path, { signal }, live.update);
      live.stop();
      if (!signal.aborted) finish(result);
    } catch (error) {
      live.stop();
      // After a lost connection the new rewrite may be saved already, so do not force another.
      if (!signal.aborted) status.replaceChildren(errorBox(error.message, () => write(again && !error.lost)));
    }
    refreshUsage();
  }

  function finish(result) {
    status.replaceChildren();
    writer.textContent = `Written by ${result.label ?? result.model}`;
    body.replaceChildren(render(result.text));
    after.replaceChildren(...[
      uncoveredBox(result),
      askBox(target, chat, signal),
      el("div", { class: "actions" },
        el("button", { onclick: done }, next ? `Done, next: ${next.title}` : "Done, finish paper"),
        el("button", { class: "quiet", onclick: () => write(true) }, "Rewrite again")),
    ].filter(Boolean));
    if (next) api(`/papers/${paper.id}/sections/${next.id}/prepare`, { method: "POST" }).catch(() => {});
  }

  function done() {
    if (!paper.read.includes(target.id)) saveProgress({ read: [...paper.read, target.id] });
    location.hash = next ? sectionHash(next.id) : "#/";
  }
}

/** The "Not covered" box, or null if the rewrite cited everything it should. */
function uncoveredBox({ uncovered, unknown }) {
  if (!uncovered.length && !unknown.length) return null;
  return el("details", { class: "uncovered" },
    el("summary", {}, uncovered.length
      ? `Not covered: ${uncovered.length} passage${uncovered.length > 1 ? "s" : ""}` : "Some links are missing"),
    uncovered.length ? el("p", {}, "The rewrite does not cite these passages, so it may have left them out.") : null,
    el("ul", {}, ...uncovered.map((id) => {
      const text = paper.byId.get(id).text;
      return el("li", {}, text.length > 220 ? `${text.slice(0, 220)}…` : text, " ", citeButton([id]));
    })),
    unknown.length ? el("p", {}, `The rewrite also cited ${unknown.length} passage(s) that do not exist.`) : null);
}

/** The questions pane of a section. Each question is a paid call. */
function askBox(target, chat, signal) {
  const log = el("div", { "aria-live": "polite" });
  const addTurn = (question) => {
    const answer = el("div", { class: "prose answer" });
    log.append(el("div", { class: "question" }, question), answer);
    return answer;
  };
  for (const turn of chat) addTurn(turn.question).append(render(turn.answer));

  const input = el("textarea", { rows: 2, required: true, maxLength: 8000, "aria-label": "Your question",
    placeholder: "Ask about this section" });
  const button = el("button", { type: "submit" }, "Ask");
  const form = el("form", {}, input, button);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || button.disabled) return;
    button.disabled = true;
    input.value = "";
    const answer = addTurn(question);
    const wait = working("Looking through the paper.");
    answer.before(wait);
    const live = liveRenderer(answer);
    let text = "";
    try {
      await follow(`/papers/${paper.id}/sections/${target.id}/ask`, { ...jsonBody({ question }), signal },
        (t) => { text = t; live.update(t); });
      live.stop();
      answer.replaceChildren(render(text));
      chat.push({ question, answer: text });
    } catch (error) {
      live.stop();
      if (signal.aborted) return;
      answer.replaceChildren(errorBox(error.message));
      input.value ||= question;
    } finally {
      wait.remove();
      button.disabled = false;
      refreshUsage();
    }
  });
  return el("section", { id: "ask" }, el("h2", {}, "Questions"), log, form);
}

// ---------- Original ----------

/** Scroll the original to the given blocks and, unless *highlight* is false, mark them. */
function showInOriginal(ids, highlight = true) {
  document.querySelectorAll(".spot").forEach((s) => s.remove());
  const blocks = ids.map((id) => paper.byId.get(id)).filter(Boolean);
  if (!blocks.length) return;
  if (highlight) toggleOriginal(true);
  const pane = $("#original");
  let first = null;
  for (const { page, bbox: [x0, y0, x1, y1] } of blocks) {
    const { width, height } = paper.pages[page - 1];
    const spot = el("div", { class: "spot" });
    Object.assign(spot.style, { left: `${(100 * x0) / width}%`, top: `${(100 * y0) / height}%`,
      width: `${(100 * (x1 - x0)) / width}%`, height: `${(100 * (y1 - y0)) / height}%` });
    if (!highlight) spot.style.background = "none";
    $(`#page-${page}`).append(spot);
    first ??= spot;
  }
  const offset = first.getBoundingClientRect().top - pane.getBoundingClientRect().top;
  pane.scrollTo({ top: pane.scrollTop + offset - pane.clientHeight / 4 });
}

/** Show or hide the original pages. */
function toggleOriginal(show) {
  const reading = $("#reading");
  if (!reading) return;
  reading.classList.toggle("no-original", !show);
  $("#original-button").setAttribute("aria-pressed", show);
}
$("#original-button").addEventListener("click", () => toggleOriginal($("#reading").classList.contains("no-original")));

// ---------- Glossary ----------

$("#glossary-button").addEventListener("click", () => {
  $("#glossary-filter").value = "";
  drawGlossary();
  $("#glossary").showModal();
});
$("#glossary-close").addEventListener("click", () => $("#glossary").close());
$("#glossary-filter").addEventListener("input", drawGlossary);
/** Draw the glossary entries that match the filter box. */
function drawGlossary() {
  const filter = $("#glossary-filter").value.toLowerCase();
  const items = paper.map.glossary.filter((g) => `${g.term} ${g.meaning}`.toLowerCase().includes(filter));
  $("#glossary-list").replaceChildren(...items.flatMap((g) => {
    const term = el("dt"), meaning = el("dd");
    term.append(...inline(g.term));
    meaning.append(...inline(g.meaning));
    return [term, meaning];
  }));
}

// ---------- Model menu ----------

let models = null;     // the server's model status, see /api/models
let modelTimer = null;

/** Fetch the model status and draw the menu. Repeats every 2 s while a model loads. */
async function loadModels() {
  clearTimeout(modelTimer);
  try {
    models = await getJson("/models");
  } catch {
    modelTimer = setTimeout(loadModels, 5000);
    return;
  }
  drawModels();
}

/** Draw the model menu and the state of the current model. */
function drawModels(error) {
  const select = $("#model-select");
  select.replaceChildren(...models.models.map((m) =>
    el("option", { value: m.name, selected: m.name === models.current },
      m.local ? `${m.label} · this computer` : m.label)));
  $("#model-box").hidden = !models.chosen || (models.models.length < 2 && models.state === "ready");
  select.hidden = models.models.length < 2;
  const state = $("#model-state");
  const text = error ?? { starting: "loading…", failed: models.message, stopped: "not running",
    downloading: models.progress ? `downloading ${Math.floor(100 * models.progress[0] / models.progress[1])}%` : "downloading…" }[models.state] ?? "";
  state.textContent = text;
  state.title = text;
  state.className = error || models.state === "failed" ? "failed" : models.state;
  clearTimeout(modelTimer);
  if (["starting", "downloading"].includes(models.state)) modelTimer = setTimeout(loadModels, 2000);
}

$("#model-select").addEventListener("change", async (event) => {
  const select = event.currentTarget;
  select.disabled = true;
  let error;
  try {
    models = await getJson(`/models/${encodeURIComponent(select.value)}`, { method: "POST" });
  } catch (e) {
    error = e.message;
  } finally {
    select.disabled = false;
  }
  drawModels(error);
  if (!error && !paper) route(); // the start page names the model
});

window.addEventListener("hashchange", route);
route();

// On narrow screens the header can take several rows, and the original pages open below it.
new ResizeObserver(() => document.documentElement.style.setProperty("--top", `${$("#top").offsetHeight}px`)).observe($("#top"));
