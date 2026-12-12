"use strict";
let token = "",
  desk,
  cap,
  adminData,
  items,
  apps,
  mine,
  pins,
  tip,
  page,
  screen,
  current;
let query = "",
  filter = "All",
  sort = false,
  returnTo = "store",
  draft = "",
  term = "",
  language = "en",
  choice = null;
let projectView = "Conversations",
  domain = "All",
  findTerm = "",
  recordType = "All",
  agentView = "My agents",
  adminView = "Access requests";
let traces = [];
let turns = [],
  source = 0,
  step = 0,
  assets = [],
  searchSeq = 0,
  busy = false;
const models = {
  off: "Evidence only",
  azure: "Azure OpenAI",
  local: "Local model",
};
const identity = () =>
  `<button class="identity" data-act="profile" aria-label="Workspace settings"><span class="avatar">${esc(desk.role.slice(0, 2).toUpperCase())}</span><span class="who">${esc(desk.role)}<small>${mode()}</small></span></button>`;
const mode = () => (cap.mode === "SYNTHETIC" ? "Sample data" : "Connected");
const sample = () =>
  `<div class="demoNote">${ico("shield", 14)} ${mode()} · Read only · ${models[cap.provider]}</div>`;
const date = (s) =>
  new Date(s).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const quiet = (t) => `<p class="quiet">${esc(t)}</p>`;
const option = (label, attr, icon = "right") =>
  `<button class="option" ${attr}>${ico(icon, 17)} ${esc(label)}</button>`;
const input = (name, label, value, max = 60) =>
  `<label for="f-${name}">${label}</label><input id="f-${name}" name="${name}" required maxlength="${max}" value="${esc(value)}">`;
const select = (name, label, opts, v) =>
  `<label for="f-${name}">${label}</label><select id="f-${name}" name="${name}">${opts.map((o) => `<option ${v === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
const form = (name, fields, submit) =>
  `<form class="fields" data-form="${name}">${fields}<button class="primary">${submit}</button></form>`;
async function api(path, data, method = data ? "POST" : "GET") {
  const r = await fetch(path, {
    method,
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(data ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (!r.ok)
    throw Object.assign(
      new Error(
        {
          401: "Sign in with a fresh delegated token.",
          403: "Access denied. Check your source permissions.",
          409: "This item has changed. Refresh and try again.",
          422: "Check the search term and form fields.",
          503: "Sources unavailable or workspace suspended.",
        }[r.status] || "Could not complete this request.",
      ),
      { status: r.status },
    );
  return r.json();
}
function failure(e) {
  if (e.status === 401 || e.status === 403 || e.status === 503) {
    root.replaceChildren();
    traces = [];
    desk = undefined;
    adminData = null;
    items = [];
    assets = [];
    choice = null;
    searchSeq++;
    IrisFlows.reset("All");
    turns = [];
    modal.close();
    if (e.status === 401) {
      adminView = "Access requests";
      draft = "";
      term = "";
      token = "";
      show(
        "Sign in to Cortex",
        form(
          "login",
          '<label for="session">Delegated Cortex API token</label><input autocomplete="off" id="session" type="password" name="access" required><small>Held in this tab until reload.</small>',
          "Sign in",
        ),
      );
      return;
    }
    root.innerHTML = `<main class="start"><div class="center">${bloom()}<h1>${esc(e.message)}</h1><button class="primary" data-act="retry">Refresh workspace</button></div></main>`;
  } else {
    flash(e.message);
    if (modal.open) {
      let p = modal.querySelector(".failure") || document.createElement("p");
      p.className = "failure";
      p.textContent = e.message;
      modal.querySelector(".box").append(p);
    }
  }
}
const connector = (n) => items.findIndex((a) => a.id === "connector:" + n);
const usable = (a) => a.installed && a.ready;
const ready = (i) => usable(items[i]);
const shortName = (i) => apps[i][0];
const scopeList = () => [
  ...cap.groups.map((sources) => ({
    sources,
    skill: null,
    name: sources.join(" + "),
  })),
  ...items.filter(usable).map((a) => ({
    sources: a.sources,
    skill: a.kind === "skill" ? a.name : null,
    name: a.name,
  })),
];
const same = (a, b) =>
  a &&
  b &&
  a.skill === b.skill &&
  JSON.stringify(a.sources) === JSON.stringify(b.sources);
async function refresh() {
  const [workspace, permissions, catalog] = await Promise.all([
    api("/desk"),
    api("/capabilities"),
    api("/store/apps"),
  ]);
  desk = workspace;
  cap = permissions;
  items = catalog;
  adminData = desk.admin ? await api("/admin") : null;
  traces =
    desk.admin && adminView === "Traces" ? await api("/admin/traces") : [];
  const brandIcons = {
    salesforce: "cloud",
    outlook: "mail",
    jira: "jira",
    powerbi: "bi",
    databricks: "data",
    dynamics: "dyn",
    confluence: "wiki",
  };
  const icons = [
    "trend",
    "headset",
    "truck",
    "chart",
    "spark",
    "db",
    "route",
    "bolt",
    "box",
    "people",
    "book",
    "grid",
  ];
  apps = items.map((a, i) => [
    esc(a.name),
    esc(a.domain || a.owner),
    esc(a.description),
    a.kind === "skill"
      ? "spark"
      : brandIcons[a.adapter] || icons[i % icons.length],
    esc(a.owner),
    a.kind === "skill" ? a.sources.map(connector) : null,
  ]);
  mine = new Set(items.flatMap((a, i) => (usable(a) ? [i] : [])));
  pins = new Set([...mine].filter((i) => desk.pins.includes(items[i].id)));
  const scopes = scopeList();
  choice =
    scopes.find((s) => same(choice, s)) ||
    scopes.find((s) => same(s, { sources: cap.suggested, skill: null })) ||
    scopes[0];
  const visible = new Set(desk.history.map((c) => c.id));
  if (turns.some((t) => !visible.has(t.chat))) turns = [];
  if (!term && cap.mode === "SYNTHETIC") term = "Northwind";
  assets = desk.knowledge;
  findTerm = "";
  searchSeq++;
}
function results() {
  const ids = items.flatMap((a, i) =>
    (page !== "My apps" || mine.has(i)) &&
    (filter === "All" ||
      (filter === "Installed" ? mine.has(i) : kind(i) + "s" === filter)) &&
    [a.name, a.owner, a.description, a.domain, a.adapter, ...a.sources]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase())
      ? [i]
      : [],
  );
  return sort
    ? ids.sort((a, b) => items[a].name.localeCompare(items[b].name))
    : ids;
}
function compose(chat = false) {
  return `<form id="ask"><textarea rows="${chat ? 1 : 2}" maxlength="400" aria-label="Ask Cortex" placeholder="${chat ? "Ask another question…" : "Ask Cortex about your work…"}" ${choice?.skill ? "readonly" : ""}>${esc(choice?.skill ? items.find((a) => a.id === "skill:" + choice.skill).instruction : draft)}</textarea>
 <div class="flex"><button type="button" data-act="scope" class="scope">${ico("layers", 17)} <span>${esc(choice?.name || "Choose sources")}</span> ${ico("down", 14)}</button>
 <label class="term">${ico("search", 15)}<input id="term" aria-label="Search term" placeholder="Search term" maxlength="80" required value="${esc(term)}"></label>
 <div class="spacer"></div><span class="sandbox">${ico("shield", 15)} ${mode()}</span><button type="button" data-act="language" title="Response language" class="lang">${language.toUpperCase()}</button><button class="submit" aria-label="Send question">${ico("send", 21)}</button></div></form>`;
}
const chatTitle = (c) =>
  c.query.term + " · " + (c.query.skill || c.query.sources.join(" + "));
const chatLine = (c) =>
  `<button class="itemLine" data-thread="${c.id}">${stamp("chat")}<strong>${esc(chatTitle(c))}</strong><small>${date(c.updated)}</small>${arrow()}</button>`;
function home() {
  return `<main class="start"><div class="center">${bloom()}<h1>How can I <span>help?</span></h1></div>${compose()}${IrisFlows.suggestions()}${IrisFlows.shelf()}</main>`;
}
const directory = [
  ["Outlook", "mail", "Search mailbox subjects."],
  ["Jira", "jira", "Find issue summaries."],
  ["Confluence", "wiki", "Look up page titles."],
  ["Salesforce", "cloud", "Find matching accounts."],
  ["Dynamics", "dyn", "Find CRM accounts."],
  ["Power BI", "bi", "Review registered reporting measures."],
  ["Databricks", "data", "Search an approved data projection."],
];
function storeItems() {
  const ids = results();
  const more = ["Connectors", "All"].includes(filter)
    ? directory
        .map(([name, key, desc], i) =>
          [name, desc]
            .join(" ")
            .toLowerCase()
            .includes(query.trim().toLowerCase()) &&
          !items.some((a) => a.adapter === name.toLowerCase().replace(" ", ""))
            ? `<button data-it="${i}"><span><span class="logo"><svg viewBox="0 0 60 48" width="100%" height="100%">${logos[key]}</svg></span></span>${name}</button>`
            : "",
        )
        .join("")
    : "";
  return (
    (ids.length ? `<div class="launch">${tiles(ids)}</div>` : "") +
      (more
        ? `<div class="heading"><h3>Available through IT</h3></div><div class="launch">${more}</div>`
        : "") || empty()
  );
}
function store() {
  return `<main><div class="center">${bloom()}<h1>What do you need?</h1>${search("Search tools, skills or teams…")}${controls()}</div><div id="items">${storeItems()}</div></main>`;
}
function library() {
  return `<main class="library"><div class="heading"><h1>My apps</h1><button class="primary" data-go="store">${ico("plus", 18)} Add apps</button></div><h3>Pinned</h3><div class="pinlist">${[...pins].map((i) => `<button data-use="${i}">${logo(i)}<span>${shortName(i)}<small>${ready(i) ? kind(i) : "Setup required"}</small></span>${ico("arrow", 17)}</button>`).join("") || "<p>Pin an app below to keep it here.</p>"}</div><div class="lineup">${controls()}${search("Search my apps")}</div><div id="items" class="rows">${rows()}</div></main>`;
}
function rows() {
  return (
    results()
      .map(
        (i) =>
          `<div class="appRow"><button class="appName" data-app="${i}">${logo(i)}<span>${apps[i][0]}<small>${kind(i)} · ${apps[i][4]}</small></span></button><button data-pin="${i}" class="pin ${pins.has(i) ? "pinned" : ""}" title="${pins.has(i) ? "Unpin" : "Pin"} ${apps[i][0]}">${ico("pin", 19)}</button><button class="scope" data-use="${i}">${ready(i) ? "Open" : "Set up"}</button><button data-app="${i}" aria-label="Manage ${apps[i][0]}">${ico("right", 17)}</button></div>`,
      )
      .join("") || empty()
  );
}
const assetIcon = {
  Guide: "book",
  Dataset: "db",
  Metric: "trend",
  Report: "chart",
};

function details(i) {
  const a = items[i],
    name = apps[i][0];
  const action = a.locked
    ? a.pending
      ? "Request pending"
      : primary("Request access", `data-request="${i}"`, "lock")
    : !a.ready
      ? "Install required connectors"
      : a.installed
        ? primary("Open in workspace", `data-use="${i}"`, "arrow")
        : primary("Install " + a.kind, `data-install="${i}"`);
  return `<main class="detail"><button class="back" data-go="${returnTo}">${ico("back", 17)} ${returnTo === "library" ? "My apps" : "App store"}</button>
 <div class="detailHero">${logo(i)}<div><small>${kind(i)} · ${apps[i][1]}</small><h1>${name}</h1><p>${apps[i][2]}</p></div><div class="spacer"></div>${action}</div>
 <div class="detailGrid"><section><h3>${skill(i) ? "Required connectors" : "What you can access"}</h3>
 ${skill(i) ? apps[i][5].map((n) => `<button class="dependency" data-app="${n}">${logo(n)}${apps[n][0]}<span class="spacer"></span><small>${mine.has(n) ? "Installed" : "Required"}</small>${arrow()}</button>`).join("") + `<h3>Instructions</h3><p>${esc(a.instruction)}</p>` : `<p>Cortex reads matching records available to your account. It cannot edit or send messages.</p><h3>Connection</h3><p>${esc(a.adapter === "sample" ? "Local sample records" : a.adapter)}</p>`}
 </section><section class="permissions"><div class="flex">${ico("shield", 21)}<h3>Access & privacy</h3></div>
 <dl><dt>Owner</dt><dd>${apps[i][4]}</dd><dt>Access</dt><dd>Read only</dd><dt>Inference</dt><dd>${a.inference ? models[cap.provider] : "Evidence only"}</dd></dl><p>Installation changes your library. Your existing permissions stay the same.</p>
 ${mine.has(i) ? `<button class="remove" data-remove="${i}">Remove from my apps</button>` : ""}</section></div></main>`;
}
function response(t, k) {
  return `<section class="turn"><div class="bubble">${esc(t.query.term)} · ${esc(t.instruction || t.query.question)}</div><div class="byline">${bloom()} Cortex <small>${t.summary ? models[t.provider] : "Evidence only"}</small></div><div class="answer">
 ${t.unavailable.length ? `<p>Unavailable · ${esc(t.unavailable.join(", "))}</p>` : ""}
 <p>${esc(t.summary || (t.evidence.length ? "Matching records for " + t.query.term : "No matches. Try a different search term."))}</p>
 ${t.evidence.map((f, i) => `<p><b>${esc(f.source)}.</b> ${esc(f.title)} <button class="cite ${step === k && i === source ? "selected" : ""}" data-cite="${k}-${i}" aria-label="View source ${i + 1}">${i + 1}</button></p>`).join("")}
 <div class="tools">${t.evidence.length ? `<button data-cite="${k}-0">${ico("layers", 16)} Sources</button><button data-copy="${k}">${ico("copy", 16)} Copy</button>` : ""}<button data-savechat="${t.chat}">${ico("folder", 16)} Save to project</button></div>${IrisFlows.actions(t, k)}</div></section>`;
}
function conversation() {
  const facts = turns[step]?.evidence || [];
  const side =
    source < 0 || !facts.length
      ? ""
      : `<section class="evidence"><div class="heading"><h3>Sources <small>${facts.length}</small></h3><button data-act="hide" aria-label="Close sources">${ico("x", 18)}</button></div>${facts.map((f, i) => `<button class="proof ${source === i ? "selected" : ""}" data-cite="${step}-${i}"><div class="flex">${logo(connector(f.source))} ${esc(f.source)}<span class="spacer"></span><small>${i + 1}</small></div><strong>${esc(f.title)}</strong>${source === i ? `<p>${esc(items[connector(f.source)].owner)} · Record ${esc(f.id)}</p>` : ""}</button>`).join("")}<small class="flex">${ico("lock", 14)} ${mode()} · Read only</small></section>`;
  return `<main class="chat"><div class="chatbar"><button data-act="history" title="Conversation history">${ico("history")}</button><h3>${esc(chatTitle(turns.at(-1)))}</h3><div class="spacer"></div><button data-go="home">${ico("plus", 17)} New chat</button></div><div class="columns ${side ? "withSide" : ""}"><div class="transcript">${turns.map(response).join("")}<div class="follow">${compose(true)}</div></div>${side}</div></main>`;
}
function projects() {
  const cards = desk.projects.map(
    (s, i) =>
      `<article class="space"><button class="projectCard" data-go="project/${s.id}">${landscape(i, "p" + i)}<div><h3>${esc(s.name)}</h3><small>${s.chats.length} conversations · ${s.files.length} saved items</small><div class="members">${face(esc(desk.role.slice(0, 2).toUpperCase()), i)}<span class="spacer"></span><small>${date(s.updated)}</small></div></div></button><button class="heart ${s.pin ? "pinned" : ""}" data-fave="${i}" aria-label="Pin project">${ico("pin", 17)}</button></article>`,
  );
  const order = desk.projects
    .map((_, i) => i)
    .sort(
      (a, b) => Number(desk.projects[b].pin) - Number(desk.projects[a].pin),
    );
  return `<main class="extra">${titlebar("Projects", "Keep conversations, sources and instructions together.", primary("New project", 'data-act="newProject"'))}
 <div class="spaceGrid">${order.map((i) => cards[i]).join("") || `<button class="projectCard frost" data-act="newProject">${landscape(0, "first")}<div><h3>Create your first project</h3><small>Start with a goal or a set of sources.</small></div></button>`}</div>
 <div class="sectionHead"><h3>Recent conversations</h3><button class="text" data-act="history">View all ${ico("arrow", 16)}</button></div>
 <div class="frost list">${desk.history.slice(0, 5).map(chatLine).join("") || option("Ask Cortex", 'data-go="home"', "chat")}</div>${sample()}</main>`;
}
const currentProject = () => desk.projects.find((p) => p.id === current);
function project() {
  const s = currentProject(),
    chat = projectView === "Conversations",
    files = projectView === "Knowledge";
  const action = chat
    ? primary("Add conversation", 'data-act="addChat"')
    : files
      ? primary("Add knowledge", 'data-go="knowledge"')
      : "";
  const body = chat
    ? desk.history
        .filter((c) => s.chats.includes(c.id))
        .map(chatLine)
        .join("")
    : files
      ? desk.knowledge
          .filter((a) => s.files.includes(a.name))
          .map(assetLine)
          .join("")
      : form(
          "notes",
          `<label for="notes">Project instructions</label><textarea id="notes" rows="5" name="notes" maxlength="1200">${esc(s.notes)}</textarea>`,
          "Save instructions",
        );
  return `<main class="extra"><button class="back" data-go="projects">${ico("back", 17)} Projects</button><div class="projectHero frost">${landscape(desk.projects.indexOf(s), "hero")}<div><small>Personal project</small><h1>${esc(s.name)}</h1><p>${esc(s.notes) || "Add instructions to describe the purpose of this project."}</p>${s.notes ? '<button class="text" data-act="instructions">Use in workspace →</button>' : ""}</div></div>
 <div class="projectNav">${segment(["Conversations", "Knowledge", "Instructions"], projectView, "projectview")}${action}</div><div class="frost list">${body || quiet(chat ? "Add an existing conversation to this project." : "Save an item from Knowledge Explorer to get started.")}</div>${sample()}</main>`;
}
function assetLine(a) {
  return `<button class="itemLine assetLine" data-asset="${desk.knowledge.findIndex((x) => x.name === a.name)}">${stamp(assetIcon[a.kind], Object.keys(assetIcon).indexOf(a.kind))}<strong>${esc(a.name)}<small>${esc(a.source)}</small></strong><small class="tagline">${esc(a.domain)}</small><span class="assetKind">${a.kind}</span>${arrow()}</button>`;
}
function assetList() {
  const list = assets.filter(
    (a) =>
      (domain === "All" || domain === a.domain) &&
      (recordType === "All" || recordType === a.kind),
  );
  return `<div class="sectionHead"><h3>${esc(domain === "All" ? "All knowledge" : domain)} <small>${list.length}</small></h3><select aria-label="Content type" id="assetType">${["All", ...Object.keys(assetIcon)].map((t) => `<option value="${t}" ${t === recordType ? "selected" : ""}>${t === "All" ? "All types" : t + "s"}</option>`).join("")}</select></div><div class="frost list">${list.map(assetLine).join("") || '<div class="quiet">No matches. <button class="text" data-act="restore">Reset filters</button></div>'}</div>`;
}
function knowledge() {
  return `<main class="extra discover"><div class="center">${bloom()}<h1>Knowledge Explorer</h1><p>Find a trusted definition, report or dataset.</p><label class="search">${ico("search")}<input type="search" data-find="assets" aria-label="Search knowledge" value="${esc(findTerm)}" placeholder="Search by topic, team or source…"><kbd>/</kbd></label></div>
 <div class="domains">${segment(["All", ...new Set(desk.knowledge.map((a) => a.domain))], domain, "domain")}</div><div id="assetList">${assetList()}</div>${sample()}</main>`;
}
function showRecord(i) {
  const a = desk.knowledge[i];
  show(
    esc(a.name),
    `<div class="assetView"><div class="flex">${stamp(assetIcon[a.kind], 1)}${esc(a.domain)} · ${a.kind}</div><p>${esc(a.body)}</p><dl><dt>Published by</dt><dd>${esc(a.owner)}</dd><dt>Source</dt><dd>${esc(a.source)}</dd><dt>Access</dt><dd>Read only</dd></dl><div class="actions">${IrisFlows.star("knowledge", a.name)}<button class="secondary" data-use="${connector(a.source)}">Open source</button>${primary("Save to project", `data-saving="${i}"`, "folder")}</div></div>`,
  );
}

function agents() {
  const cards = desk.agents
    .map(
      (a, i) =>
        `<article class="frost bot bot${i % 3}"><div class="orb">${avatarArt(i % 3)}</div><h3>${esc(a.name)}</h3><p>${esc(chatTitle(a))}</p><div class="botTools"><button class="scope" data-editbot="${i}">${ico("filter", 16)} Configure</button><button class="miniPlay" data-run="${i}">${ico("run", 14)} Run now</button></div></article>`,
    )
    .join("");
  const schedules = desk.agents
    .map(
      (a, i) =>
        `<div class="itemLine schedule">${stamp("calendar", i)}<button data-editbot="${i}"><strong>${esc(a.name)}</strong><small>${a.cadence === "Manual" ? "Manual" : a.cadence + " · 9:00 AM"}</small></button><span class="spacer"></span>${a.cadence !== "Manual" ? `<small>${a.active ? "Enabled" : "Paused"}</small><button class="toggle" role="switch" aria-label="Schedule" aria-checked="${a.active}" data-togglebot="${i}"><span></span></button>` : ""}</div>`,
    )
    .join("");
  const runs = desk.runs
    .map((r) =>
      r.status === "Failed"
        ? `<div class="itemLine">${stamp("x", 2)}<strong>${esc(r.name)}<small>Failed · Sources unavailable</small></strong><small>${date(r.updated)}</small></div>`
        : `<button class="itemLine" data-thread="${r.chat}">${stamp("check", 3)}<strong>${esc(r.name)}</strong><small class="tagline">${r.count} records · ${r.unavailable.length ? "Partial" : "Complete"}</small><small>${date(r.updated)}</small>${arrow()}</button>`,
    )
    .join("");
  return `<main class="extra">${titlebar("Agents & automations", "Save a review and run it against your current sources.", primary("New agent", 'data-act="newAgent"'))}
 ${segment(["My agents", "Run history"], agentView, "agentview")}
 ${
   agentView === "Run history"
     ? `<div class="frost list runs">${runs || quiet("No completed runs yet.")}</div>`
     : `<div class="agentGrid">${cards || `<button class="frost bot bot0" data-act="newAgent"><div class="orb">${avatarArt(0)}</div><h3>Create a review agent</h3><p>Choose sources and a search term.</p></button>`}</div>
 <div class="sectionHead"><h3>Schedules</h3><small>${desk.scheduler ? "Eastern time · While server is running" : "Manual runs only"}</small></div><div class="frost list">${schedules || quiet("No agents configured.")}</div>`
 }${sample()}</main>`;
}
function botEditor(i, seed) {
  const a = desk.agents[i],
    q = a?.query || seed || { ...choice, term, question: draft, language };
  if (!choice) return go("store");
  const scopes = scopeList();
  show(
    a ? "Configure agent" : "New agent",
    form(
      "agent",
      (a ? IrisFlows.star("agent", a.id) : "") +
        input(
          "name",
          "Name",
          a?.name ||
            (seed
              ? (seed.term + " · " + (seed.skill || "Review")).slice(0, 60)
              : ""),
        ) +
        input("term", "Search term", q.term, 80) +
        `<input type="hidden" name="id" value="${a?.id || ""}"><label for="review">Review</label><select name="review" id="review">${scopes.map((s, j) => `<option value="${j}" ${same(s, q) ? "selected" : ""}>${s.skill ? "Skill · " : ""}${esc(s.name)}</option>`).join("")}</select>` +
        input(
          "question",
          "Question (skills use their published instructions)",
          q.question || "Summarize the findings",
          400,
        ) +
        select("language", "Language", ["en", "fr"], q.language) +
        select(
          "cadence",
          "Schedule",
          desk.scheduler
            ? ["Manual", "Every weekday", "Every Monday", "Every Friday"]
            : ["Manual"],
          a?.cadence,
        ) +
        `<small>${desk.scheduler ? "Recurring reviews start enabled at 9 AM Eastern." : "Run manually in this session."}</small>`,
      "Save agent",
    ),
  );
}
function administration() {
  const { grants, requests, domains, members, activity } = adminData;
  const metrics = [
    ["people", "Workspace members", members, "Registered identities"],
    ["layers", "Data domains", domains.length, "Model settings"],
    ["shield", "Pending requests", requests.length, "Read access only"],
  ];
  const body =
    adminView === "Traces"
      ? IrisFlows.traceList(traces)
      : adminView === "Access requests"
        ? requests
            .map(
              (r, i) =>
                `<div class="itemLine review">${stamp("lock", i)}<strong>${esc(r.source)}<small>${esc(r.principal)}</small></strong><button class="scope" data-review="${i}">Review ${arrow()}</button></div>`,
            )
            .join("")
        : adminView === "Approved access"
          ? grants
              .map(
                (r, i) =>
                  `<div class="itemLine review">${stamp("shield", i)}<strong>${esc(r.source)}<small>${esc(r.principal)}</small></strong><button class="scope" data-grant="${i}">Revoke</button></div>`,
              )
              .join("") || quiet("No active approvals.")
          : adminView === "Domains & models"
            ? domains
                .map(
                  (t, i) =>
                    `<button class="itemLine model" data-policy="${i}">${stamp("db", i)}<strong>${esc(t.name)}<small>${t.count} sources</small></strong><span>${models[t.provider]}</span>${arrow()}</button>`,
                )
                .join("")
            : activity
                .map(
                  (r) =>
                    `<div class="itemLine">${stamp("history", 1)}<strong>${esc(r.event)}<small>${esc(r.actor)}</small></strong><small>${date(r.updated)}</small></div>`,
                )
                .join("");
  return `<main class="extra admin">${titlebar("Administration", "Manage read access and model preferences by domain.", `<button class="previewPill" data-act="retry">${ico("shield", 16)} Refresh</button>`)}
 <div class="metricGrid">${metrics.map(([k, t, n, d], i) => `<button class="frost metric" data-adminview="${i === 2 ? "Access requests" : "Domains & models"}"><div class="flex">${stamp(k, i)}${t}</div><b>${n}</b><small>${d}</small></button>`).join("")}</div>
 ${segment(["Access requests", "Approved access", "Domains & models", "Activity", "Traces"], adminView, "adminview")}<div class="frost list runs">${body || quiet(adminView === "Activity" ? "No decisions yet." : "No pending requests.")}</div>${sample()}</main>`;
}
function draw() {
  const views = {
    home,
    discover: IrisFlows.discover,
    projects,
    project,
    knowledge,
    agents,
    store,
    library,
    chat: conversation,
    app: () => details(current),
    admin: administration,
  };
  if (
    !Object.hasOwn(views, screen) ||
    (screen === "admin" && !desk.admin) ||
    (screen === "chat" && !turns.length) ||
    (screen === "app" && !items[current]) ||
    (screen === "project" && !currentProject())
  )
    screen = "home";
  page =
    titles[screen] ||
    (screen === "library"
      ? "My apps"
      : ["app", "store"].includes(screen)
        ? "App store"
        : "Workspace");
  document.title = "Cortex · " + page;
  document.body.dataset.view = screen;
  root.innerHTML = topbar() + views[screen]();
}
function route() {
  modal.close();
  const [path, key] = location.hash.slice(1).split("/");
  screen = path || (location.pathname === "/store" ? "store" : "home");
  current =
    screen === "app"
      ? items.findIndex((a) => encodeURIComponent(a.id) === key)
      : key;
  draw();
  window.scrollTo(0, 0);
}
function go(path) {
  if (location.hash !== "#" + path) history.pushState(null, "", "#" + path);
  route();
}
function prepare(q) {
  choice = scopeList().find((s) => same(s, q));
  term = q.term;
  draft = q.skill ? "" : q.question;
  language = q.language;
}
async function answer(result, q, append = false) {
  await refresh();
  if (!desk.history.some((c) => c.id === result.chat)) return go("home");
  turns = [...(append ? turns : []), { ...result, query: q }];
  source = 0;
  step = turns.length - 1;
  prepare(q);
  draft = "";
  go("chat");
  $(".turn:last-of-type")?.scrollIntoView({ block: "nearest" });
}
async function changed(path, data, message, method) {
  await api(path, data, method);
  modal.close();
  await refresh();
  route();
  flash(message);
}
const projectPayload = ({ name, id, files, chats, notes, pin }) => ({
  name,
  id,
  files,
  chats,
  notes,
  pin,
});
function newProject(file = "", chat = "") {
  show(
    "New project",
    form(
      "project",
      input("name", "Project name", "", 80) +
        `<input type="hidden" name="file" value="${esc(file)}"><input type="hidden" name="chat" value="${chat}"><label for="notes">Instructions</label><textarea id="notes" name="notes" maxlength="1200"></textarea>`,
      "Create project",
    ),
  );
}
function saveDialog(file = "", chat = "") {
  show(
    "Save to project",
    desk.projects
      .map((p, i) =>
        option(
          p.name,
          `data-target="${i}" data-file="${esc(file)}" data-chat="${chat}"`,
          "folder",
        ),
      )
      .join("") +
      option(
        "New project",
        `data-act="newProject" data-file="${esc(file)}" data-chat="${chat}"`,
        "plus",
      ),
  );
}
async function attach(p, file, chat) {
  const payload = projectPayload(p);
  if (file) payload.files = [...new Set([...p.files, file])];
  if (chat) payload.chats = [...new Set([...p.chats, chat])];
  await changed("/projects", payload, "Saved to " + p.name);
}
async function click(d) {
  if (d.discover) {
    await refresh();
    IrisFlows.reset(d.discover);
    go("discover");
    return $("#discoveryQuery").focus();
  }
  if (d.shelf) {
    IrisFlows.selectShelf(d.shelf);
    return draw();
  }
  if (d.category) {
    IrisFlows.select(d.category);
    return draw();
  }
  if (d.team) {
    IrisFlows.reset("All", d.team);
    return draw();
  }
  if (d.workflow) return IrisFlows.workflow(+d.workflow);
  if (d.prepare) {
    const a = items[d.prepare];
    if (!a.installed)
      await api("/store/apps", { id: a.id, installed: true }, "PUT");
    await refresh();
    const i = items.findIndex((item) => item.id === a.id && usable(item));
    if (i < 0) return go("store");
    return click({ use: String(i) });
  }
  if (d.favorite) {
    const saved = d.saved === "true";
    return changed(
      "/favorites",
      { kind: d.favorite, key: d.key, saved },
      saved ? "Pinned to workspace" : "Unpinned",
      "PUT",
    );
  }
  if (d.automate) return botEditor(-1, turns[d.automate].query);
  if (d.brief) return IrisFlows.brief(turns[d.brief]);
  if (d.act === "copyBrief") {
    await navigator.clipboard.writeText($("#draftBrief").value);
    return flash("Draft copied");
  }
  if (d.rating) {
    const t = turns[d.turn];
    await api("/feedback", { chat: t.chat, rating: d.rating }, "PUT");
    t.rating = d.rating;
    draw();
    return flash("Feedback recorded");
  }
  if (d.page) {
    query = "";
    filter = "All";
    return go(routes[d.page] || "home");
  }
  if (d.go === "home") {
    draft = "";
    choice =
      scopeList().find((s) =>
        same(s, { sources: cap.suggested, skill: null }),
      ) || scopeList()[0];
  }
  if (d.go) return go(d.go);
  if (d.it) {
    const [name, , desc] = directory[d.it];
    return show(
      name,
      `<div class="assetView"><p>${desc}</p><p>Available through IT. Ask your workspace operator to register a read-only connection. This listing has no access to your data.</p></div>`,
    );
  }
  if (d.app) {
    if (screen !== "app") returnTo = screen === "library" ? "library" : "store";
    return go("app/" + encodeURIComponent(items[d.app].id));
  }
  if (d.install || d.remove) {
    const a = items[d.install || d.remove];
    return changed(
      "/store/apps",
      { id: a.id, installed: !!d.install },
      d.install ? "Added to My apps" : "Removed",
      "PUT",
    );
  }
  if (d.request)
    return show(
      "Request access",
      form(
        "request",
        `<input type="hidden" name="source" value="${apps[d.request][0]}">` +
          input("reason", "Business reason", "", 300),
        "Submit request",
      ),
    );
  if (d.pin)
    return changed(
      "/pins",
      { app: items[d.pin].id, pin: !pins.has(+d.pin) },
      "Pins updated",
      "PUT",
    );
  if (d.use) {
    const a = items[d.use];
    choice = scopeList().find(
      (s) => s.name === a.name && !!s.skill === skill(d.use),
    );
    draft = "";
    go("home");
    return $("#ask textarea").focus();
  }
  if (d.filter) {
    filter = d.filter;
    return draw();
  }
  if (d.choose) {
    choice = scopeList()[d.choose];
    modal.close();
    return draw();
  }
  if (d.thread) {
    const c = desk.history.find((x) => x.id === d.thread);
    return show(
      esc(chatTitle(c)),
      `<p>${esc(c.query.skill || c.query.question)}</p><p>${date(c.updated)} · Run again to retrieve current evidence.</p><div class="actions">${IrisFlows.star("chat", c.id)}<button class="secondary" data-savechat="${c.id}">Save to project</button>${primary("Run again", `data-rerun="${c.id}"`, "run")}</div>`,
    );
  }
  if (d.rerun) {
    const q = desk.history.find((c) => c.id === d.rerun).query;
    return answer(await api("/conversations", q), q);
  }
  if (d.cite) {
    [step, source] = d.cite.split("-").map(Number);
    draw();
    if (matchMedia("(max-width:840px)").matches)
      return show(
        "Sources",
        $(".evidence").innerHTML.replace(
          /<div class="heading">.*?<[/]div>/,
          "",
        ),
      );
    return $(".proof.selected")?.scrollIntoView({ block: "nearest" });
  }
  if (d.copy) {
    const t = turns[d.copy];
    await navigator.clipboard.writeText(
      [t.summary, ...t.evidence.map((f) => f.source + " · " + f.title)]
        .filter(Boolean)
        .join("\n"),
    );
    return flash("Copied");
  }
  if (d.asset) return showRecord(d.asset);
  if (d.saving) return saveDialog(desk.knowledge[d.saving].name);
  if (d.savechat) return saveDialog("", d.savechat);
  if (d.target) return attach(desk.projects[d.target], d.file, d.chat);
  if (d.addchat) return attach(currentProject(), "", d.addchat);
  if (d.fave) {
    const p = desk.projects[d.fave];
    return changed(
      "/projects",
      { ...projectPayload(p), pin: !p.pin },
      "Project updated",
    );
  }
  if (d.editbot) return botEditor(d.editbot);
  if (d.run) {
    const a = desk.agents[d.run];
    return answer(await api("/agents/" + a.id + "/run", {}), a.query);
  }
  if (d.togglebot) {
    const { id, query, name, cadence, active } = desk.agents[d.togglebot];
    return changed(
      "/agents",
      { id, query, name, cadence, active: !active },
      "Schedule updated",
    );
  }
  if (d.grant) {
    const r = adminData.grants[d.grant];
    return show(
      "Revoke access",
      `<p>Remove access to ${esc(r.source)} for ${esc(r.principal)}? Saved reviews using this source will be unavailable.</p><div class="actions">${primary("Revoke access", `data-revoke="${r.id}"`, "lock")}</div>`,
    );
  }
  if (d.revoke)
    return changed("/admin/revoke", { id: d.revoke }, "Access revoked");
  if (d.review) {
    const r = adminData.requests[d.review];
    return show(
      esc(r.source),
      `<p>${esc(r.principal)}</p><p>${esc(r.reason)}</p><div class="actions"><button class="secondary" data-decline="${r.id}">Decline</button>${primary("Approve", `data-approve="${r.id}"`, "check")}</div>`,
    );
  }
  if (d.approve || d.decline)
    return changed(
      "/admin/decision",
      { id: d.approve || d.decline, approve: !!d.approve },
      "Decision recorded",
    );
  if (d.policy) {
    const t = adminData.domains[d.policy];
    return show(
      esc(t.name),
      `<p>Source restrictions still apply. The operator configures available models.</p>` +
        adminData.models
          .map((m) =>
            option(
              models[m],
              `data-model="${m}" data-area="${d.policy}"`,
              m === t.provider ? "check" : "right",
            ),
          )
          .join(""),
    );
  }
  if (d.model)
    return changed(
      "/admin/model",
      { domain: adminData.domains[d.area].name, provider: d.model },
      "Domain updated",
    );
  if (d.palette) {
    const u = new URL(location.href);
    u.searchParams.set("theme", d.palette);
    history.replaceState(null, "", u);
    applyTheme();
    modal.close();
    return draw();
  }
  if (d.agentview) agentView = d.agentview;
  else if (d.adminview) {
    if (d.adminview === "Traces") traces = await api("/admin/traces");
    adminView = d.adminview;
  } else if (d.projectview) projectView = d.projectview;
  else if (d.domain) domain = d.domain;
  else
    switch (d.act) {
      case "close":
        return modal.close();
      case "retry":
        await refresh();
        return route();
      case "language":
        language = language === "en" ? "fr" : "en";
        break;
      case "hide":
        source = -1;
        break;
      case "sort":
        sort = !sort;
        break;
      case "reset":
        query = "";
        filter = "All";
        break;
      case "restore":
        domain = recordType = "All";
        findTerm = "";
        assets = desk.knowledge;
        searchSeq++;
        break;
      case "profile":
        return show(
          "Workspace settings",
          `<p>${esc(desk.role)} · ${mode()}</p><p>${models[cap.provider]} · ${cap.sources.length} enabled sources</p>` +
            option("Refresh access", 'data-act="retry"', "shield") +
            option("Change palette", 'data-act="light"', "spark") +
            option("Clear session", 'data-act="logout"', "lock"),
        );
      case "logout":
        return location.reload();
      case "light":
        return show(
          "Appearance",
          Object.entries(themes)
            .map(([k, v]) =>
              option(v, `data-palette="${k}"`, theme === k ? "check" : "sun"),
            )
            .join(""),
        );
      case "menu":
        return show(
          "Cortex",
          Object.keys(routes)
            .map((p, i) => option(p, `data-page="${p}"`, navIcons[i]))
            .join("") +
            (desk.admin
              ? option("Administration", 'data-go="admin"', "shield")
              : "") +
            option("Settings", 'data-act="profile"', "filter"),
        );
      case "scope":
        return show(
          "Choose sources",
          scopeList()
            .map((s, i) =>
              option(
                s.name,
                `data-choose="${i}"`,
                same(choice, s) ? "check" : s.skill ? "spark" : "layers",
              ),
            )
            .join("") + option("Add apps", 'data-go="store"', "plus"),
        );
      case "history":
        return show(
          "Conversation history",
          desk.history.map(chatLine).join("") ||
            quiet("Your saved questions will appear here."),
        );
      case "newProject":
        return newProject(d.file, d.chat);
      case "newAgent":
        return botEditor(-1);
      case "addChat":
        return show(
          "Add conversation",
          desk.history
            .filter((c) => !currentProject().chats.includes(c.id))
            .map((c) => option(chatTitle(c), `data-addchat="${c.id}"`, "chat"))
            .join("") ||
            option("Start a conversation", 'data-go="home"', "plus"),
        );
      case "instructions": {
        const notes = currentProject().notes;
        draft = notes.slice(0, 400);
        choice = scopeList().find((s) => !s.skill);
        go("home");
        if (notes.length > 400) flash("Using the first 400 characters");
        return;
      }
      default:
        return;
    }
  draw();
}

async function submit(f) {
  const data = Object.fromEntries(new FormData(f));
  if (f.id === "ask") {
    if (!choice) return go("store");
    const q = {
      term: term.trim(),
      question: draft.trim() || "Summarize the findings",
      language,
      sources: choice.sources,
      skill: choice.skill,
    };
    if (!/^[\p{L}\p{N}][\p{L}\p{N} -]{0,79}$/u.test(q.term))
      return flash("Search using letters, numbers, spaces or hyphens");
    return answer(await api("/conversations", q), q, screen === "chat");
  }
  switch (f.dataset.form) {
    case "login":
      token = data.access.trim();
      await refresh();
      return route();
    case "request":
      return changed("/requests", data, "Request submitted");
    case "project": {
      const { name, notes, file, chat } = data;
      const p = await api("/projects", {
        name,
        notes,
        files: file ? [file] : [],
        chats: chat ? [chat] : [],
      });
      await refresh();
      projectView = file ? "Knowledge" : "Conversations";
      return go("project/" + p.id);
    }
    case "notes":
      return changed(
        "/projects",
        { ...projectPayload(currentProject()), notes: data.notes },
        "Instructions saved",
      );
    case "agent": {
      const { id, name, term, question, language, cadence, review } = data;
      const { sources, skill } = scopeList()[review];
      agentView = "My agents";
      await changed(
        "/agents",
        {
          id: id || null,
          name,
          cadence,
          active: cadence !== "Manual",
          query: { sources, skill, term: term.trim(), question, language },
        },
        "Agent saved",
      );
      return go("agents");
    }
  }
}
async function run(fn) {
  if (busy) return;
  busy = true;
  document.body.setAttribute("aria-busy", "true");
  try {
    await fn();
  } catch (e) {
    failure(e);
  } finally {
    busy = false;
    document.body.removeAttribute("aria-busy");
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (
    b &&
    b.dataset.act === "close" &&
    modal.querySelector("[data-form=login]")
  )
    return;
  if (!b || !Object.keys(b.dataset).length) return;
  e.preventDefault();
  run(() => click(b.dataset));
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  run(() => submit(e.target));
});
document.addEventListener("input", (e) => {
  const t = e.target;
  if (t.id === "discoveryQuery") return IrisFlows.filter(t.id, t.value);
  if (t.id === "term") term = t.value;
  if (t.matches("#ask textarea")) draft = t.value;
  if (t.type === "search") {
    if (t.dataset.find) {
      findTerm = t.value;
      const id = ++searchSeq;
      api("/knowledge?q=" + encodeURIComponent(findTerm))
        .then((list) => {
          if (id === searchSeq && $("#assetList")) {
            assets = list;
            $("#assetList").innerHTML = assetList();
          }
        })
        .catch(failure);
    } else {
      query = t.value;
      $("#items").innerHTML = screen === "store" ? storeItems() : rows();
    }
  }
});
document.addEventListener("change", (e) => {
  if (["discoverySource", "discoveryOwner"].includes(e.target.id))
    return IrisFlows.filter(e.target.id, e.target.value);
  if (e.target.id === "assetType") {
    recordType = e.target.value;
    $("#assetList").innerHTML = assetList();
  }
});
document.addEventListener("keydown", (e) => {
  if (modal.open || !desk || e.isComposing) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    return run(() => click({ discover: "All" }));
  }
  if (e.key === "Enter" && e.target.id === "discoveryQuery") {
    e.preventDefault();
    return $(".found .itemLine")?.click();
  }
  if (
    e.key === "/" &&
    !modal.open &&
    !e.target.matches("input,textarea,select")
  ) {
    e.preventDefault();
    $("input[type=search],#ask textarea")?.focus();
  }
  if (
    e.key === "Enter" &&
    !e.shiftKey &&
    !e.isComposing &&
    e.target.matches("#ask textarea")
  ) {
    e.preventDefault();
    $("#ask").requestSubmit();
  }
});
window.addEventListener("popstate", () => {
  if (!desk) return;
  if (location.hash === "#discover")
    return run(async () => {
      await refresh();
      route();
    });
  route();
});
modal.addEventListener("close", () => {
  if (!modal.open) modal.replaceChildren();
});
modal.addEventListener("cancel", (e) => {
  if (modal.querySelector("[data-form=login]")) e.preventDefault();
});
run(async () => {
  await refresh();
  route();
});
