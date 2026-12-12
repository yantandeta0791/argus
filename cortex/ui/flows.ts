// The Rust server embeds the compiled script. See docs/iris.md for the build command.
interface ReviewQuery {
  term: string;
  skill: string | null;
  sources: string[];
  question: string;
}
interface HistoryEntry {
  id: string;
  query: ReviewQuery;
  updated: string;
}
interface ToolEntry {
  id: string;
  name: string;
  owner: string;
  sources: string[];
  installed: boolean;
  ready: boolean;
  kind: string;
  instruction?: string;
  description: string;
  locked?: boolean;
  inference: boolean;
}
interface ReviewTurn {
  chat: string;
  trace: string;
  query: ReviewQuery;
  summary?: string;
  instruction?: string;
  evidence: { source: string; title: string; id: string }[];
  unavailable: string[];
  rating?: string;
}
interface ReviewTrace {
  id: string;
  updated: string;
  records: number;
  sources: number;
  missing: number;
  mode: string;
  agent: boolean;
  rating: string | null;
  elapsed_ms: number;
}
type FavoriteKind = "knowledge" | "chat" | "agent";
declare const desk: {
  knowledge: {
    name: string;
    kind: string;
    body: string;
    owner: string;
    source: string;
    domain: string;
  }[];
  featured: string[];
  favorites: { kind: FavoriteKind; key: string }[];
  projects: {
    name: string;
    id: string;
    pin: boolean;
    files: string[];
    chats: string[];
  }[];
  agents: { name: string; id: string; query: ReviewQuery; cadence: string }[];
  history: HistoryEntry[];
};
declare const cap: { provider: string },
  models: Record<string, string>,
  items: ToolEntry[],
  pins: Set<number>,
  assetIcon: Record<string, string>;
declare function esc(value: unknown): string;
declare function ico(name: string, size?: number): string;
declare function segment(
  options: string[],
  selected: string,
  action: string,
): string;
declare function titlebar(title: string, sub: string, action: string): string;
declare function chatTitle(c: HistoryEntry): string;
declare function date(s: string): string;
declare function stamp(icon: string, index?: number): string;
declare function art(i: number): string;
declare function quiet(value: string): string;
declare function arrow(): string;
declare function show(title: string, html: string): void;
declare function primary(label: string, attrs: string, icon?: string): string;
declare function sample(): string;

namespace IrisFlows {
  interface Entry {
    title: string;
    type: string;
    action: string;
    icon: string;
    detail: string;
    sources: string[];
    owner?: string;
    text?: string;
    pinned?: boolean;
    featured?: boolean;
  }
  const types = [
    "All",
    "Knowledge",
    "Workflows",
    "Apps",
    "Teams",
    "Projects",
    "Agents",
    "Chats",
  ];
  let category = "All",
    owner = "",
    source = "",
    query = "",
    shelfTab = "Featured";
  let index: Entry[] = [];
  function isPinned(kind: FavoriteKind, key: string) {
    return desk.favorites.some((f) => f.kind === kind && f.key === key);
  }
  export function star(kind: FavoriteKind, key: string) {
    const saved = isPinned(kind, key);
    return `<button type="button" class="secondary favorite" data-favorite="${kind}" data-key="${esc(key)}" data-saved="${!saved}" aria-pressed="${saved}">${ico("pin", 15)} ${saved ? "Unpin" : "Pin"}</button>`;
  }
  export function selectShelf(tab: string) {
    shelfTab = tab;
  }
  function entries(): Entry[] {
    const rows: Entry[] = [];
    desk.knowledge.forEach((a, i) =>
      rows.push({
        title: a.name,
        type: "Knowledge",
        action: `data-asset="${i}"`,
        icon: assetIcon[a.kind] || "book",
        detail: [...new Set([a.kind, a.owner, a.source])].join(" · "),
        owner: a.owner,
        sources: [a.source],
        text: a.domain + " " + a.body,
        pinned: isPinned("knowledge", a.name),
        featured: desk.featured.includes(a.name),
      }),
    );
    items.forEach((a, i) => {
      const skill = a.kind === "skill";
      rows.push({
        title: a.name,
        type: skill ? "Workflows" : "Apps",
        action: `data-${skill ? "workflow" : "app"}="${i}"`,
        icon: skill ? "spark" : "plug",
        owner: a.owner,
        sources: a.sources,
        text: a.instruction || a.description,
        pinned: pins.has(i),
        detail: skill
          ? `${a.owner} · ${a.sources.join(" + ")}`
          : `${a.owner} · ${a.locked ? "Access required" : a.installed ? "Installed" : "Available"}`,
      });
    });
    const teams = new Map<string, Set<string>>();
    for (const row of rows) {
      if (!row.owner) continue;
      const sources = teams.get(row.owner) ?? new Set<string>();
      for (const s of row.sources) sources.add(s);
      teams.set(row.owner, sources);
    }
    for (const [team, sources] of teams) {
      rows.push({
        title: team,
        type: "Teams",
        owner: team,
        action: `data-team="${esc(team)}"`,
        icon: "people",
        detail: "View published knowledge and tools",
        sources: [...sources],
      });
    }
    const byFile = new Map(desk.knowledge.map((a) => [a.name, a.source]));
    const byChat = new Map(desk.history.map((c) => [c.id, c.query.sources]));
    desk.projects.forEach((p) =>
      rows.push({
        title: p.name,
        type: "Projects",
        action: `data-go="project/${esc(p.id)}"`,
        icon: "folder",
        detail: `${p.files.length} files · ${p.chats.length} chats`,
        sources: [
          ...p.files.flatMap((f) => byFile.get(f) ?? []),
          ...p.chats.flatMap((c) => byChat.get(c) ?? []),
        ],
        pinned: p.pin,
      }),
    );
    desk.agents.forEach((a, i) =>
      rows.push({
        title: a.name,
        type: "Agents",
        action: `data-editbot="${i}"`,
        icon: "bolt",
        detail: a.cadence + " · " + a.query.term,
        sources: a.query.sources,
        text: a.query.skill || a.query.question,
        pinned: isPinned("agent", a.id),
      }),
    );
    desk.history.forEach((c) =>
      rows.push({
        title: chatTitle(c),
        type: "Chats",
        action: `data-thread="${esc(c.id)}"`,
        icon: "chat",
        detail: date(c.updated),
        sources: c.query.sources,
        text: c.query.question,
        pinned: isPinned("chat", c.id),
      }),
    );
    return rows;
  }
  export function shelf() {
    const rows = entries();
    const featured = rows
      .filter((r) => r.featured)
      .sort(
        (a, b) =>
          desk.featured.indexOf(a.title) - desk.featured.indexOf(b.title),
      );
    const tabs = [...(featured.length ? ["Featured"] : []), "Pinned", "Recent"];
    if (!tabs.includes(shelfTab))
      shelfTab = desk.history.length ? "Recent" : "Pinned";
    const list =
      shelfTab === "Pinned"
        ? rows.filter((r) => r.pinned)
        : shelfTab === "Recent"
          ? rows.filter((r) => r.type === "Chats").slice(0, 6)
          : featured;
    return `<div class="heading shelfHead">${segment(tabs, shelfTab, "shelf")}<button class="text" data-act="history">History ${ico("arrow", 16)}</button></div>${list.length ? `<div class="recent shelf">${list.map((r, i) => `<button ${r.action}>${art(i % 3)}<span class="recentcopy"><strong>${esc(r.title)}</strong><small>${ico(r.icon, 14)} ${esc(r.detail)}</small></span></button>`).join("")}</div>` : `<button class="frost blankShelf" data-discover="All">${ico("search", 17)} ${shelfTab === "Pinned" ? "Find work to pin" : "Explore your workspace"} ${arrow()}</button>`}`;
  }
  export function suggestions() {
    const skills = items
      .map((a, i) => ({ a, i }))
      .filter(({ a }) => a.kind === "skill" && a.ready);
    const priority = new Map([
      ["Sales", 0],
      ["Finance", 1],
      ["Marketing", 2],
    ]);
    const rank = (a: ToolEntry) => priority.get(a.owner) ?? priority.size;
    skills.sort((x, y) => rank(x.a) - rank(y.a));
    return `<div class="chips workflowChips">${skills
      .slice(0, 3)
      .map(
        ({ a, i }, j) =>
          `<button data-workflow="${i}">${ico(["spark", "trend", "chart"][j], 16)}${esc(a.name)}</button>`,
      )
      .join(
        "",
      )}<button data-discover="${skills.length ? "Workflows" : "All"}">${ico("grid", 16)}${skills.length ? "All workflows" : "Discover"}</button></div>`;
  }
  export function reset(tab: string, team = "") {
    index = [];
    category = tab;
    owner = team;
    source = query = "";
  }
  function matches(r: Entry, terms: string[]) {
    if (!terms[0]) return true;
    const text = [r.title, r.type, r.detail, r.text, ...r.sources]
      .join(" ")
      .toLowerCase();
    return terms.every((word) => text.includes(word));
  }
  function results() {
    const terms = query.toLowerCase().trim().split(/\s+/);
    const list = index.filter(
      (r) =>
        (category === "All" || category === r.type) &&
        (!owner ||
          (r.owner === owner &&
            (r.type !== "Teams" || category === "Teams"))) &&
        (!source || r.sources.includes(source)) &&
        matches(r, terms),
    );
    return `<div class="heading"><h3>${list.length} ${list.length === 1 ? "result" : "results"}</h3><button class="text" data-discover="All">Clear filters</button></div><div class="frost list">${
      list
        .slice(0, 100)
        .map(
          (r, i) =>
            `<button class="itemLine" ${r.action}>${stamp(r.icon, i)}<strong>${esc(r.title)}<small>${esc(r.detail)}</small></strong>${r.pinned ? ico("pin", 16) : ""}<small>${r.type}</small>${arrow()}</button>`,
        )
        .join("") ||
      quiet("No matches. Try another team, source or search term.")
    }${list.length > 100 ? quiet("Showing the first 100. Refine your search to see more.") : ""}</div>`;
  }
  function picker(label: string, values: string[], selected: string) {
    const options = [...new Set(values)].sort();
    return `<select aria-label="${label}" id="discovery${label}"><option value="">All ${label === "Owner" ? "teams" : "sources"}</option>${options.map((s) => `<option ${s === selected ? "selected" : ""} value="${esc(s)}">${esc(s)}</option>`).join("")}</select>`;
  }
  export function discover() {
    index = entries();
    const owners = index.flatMap((r) => (r.owner ? [r.owner] : []));
    const sources = index.flatMap((r) => r.sources);
    if (!owners.includes(owner)) owner = "";
    if (!sources.includes(source)) source = "";
    return `<main class="extra discover">${titlebar("Discover", "Find knowledge, tools and reviews in your workspace.", `<button class="previewPill" data-act="retry">${ico("shield", 16)} Refresh access</button>`)}
   <div class="frost findBar"><label>${ico("search")}<input type="search" id="discoveryQuery" placeholder="Search your workspace" aria-label="Search your workspace" maxlength="100" value="${esc(query)}"></label>${["Chats", "Agents", "Projects"].includes(category) ? "" : picker("Owner", owners, owner)}${picker("Source", sources, source)}</div>
   ${segment(types, category, "category")}<div class="found">${results()}</div>${sample()}</main>`;
  }
  export function filter(id: string, value: string) {
    if (id === "discoveryQuery") query = value;
    else if (id === "discoveryOwner") owner = value;
    else if (id === "discoverySource") source = value;
    else return;
    document.querySelector(".found")!.innerHTML = results();
  }
  export function select(tab: string) {
    category = tab;
    if (["Chats", "Agents", "Projects"].includes(tab)) owner = "";
  }

  export function workflow(i: number) {
    const a = items[i];
    const action = a.ready
      ? primary(
          a.installed ? "Prepare review" : "Install & prepare",
          `data-prepare="${i}"`,
          "arrow",
        )
      : primary("View required connectors", `data-app="${i}"`, "plug");
    show(
      esc(a.name),
      `<div class="assetView"><div class="flex">${stamp("spark")} ${esc(a.owner)} · Workflow</div><p>${esc(a.instruction)}</p><dl><dt>Sources</dt><dd>${esc(a.sources.join(" + "))}</dd><dt>Mode</dt><dd>${a.inference ? models[cap.provider] : "Evidence only"}</dd></dl><p>Review the search term before sending. Preparing a workflow does not run it.</p><div class="actions">${action}</div></div>`,
    );
  }
  export function actions(t: ReviewTurn, i: number) {
    const rating = (key: string, label: string) =>
      `<button aria-pressed="${t.rating === key}" data-rating="${key}" data-turn="${i}">${label}</button>`;
    return `<div class="tools turnActions">${star("chat", t.chat)}${t.evidence.length ? `<button data-brief="${i}">${ico("book", 16)} Draft brief</button>` : ""}<button data-automate="${i}">${ico("bolt", 16)} Create agent</button></div><div class="tools ratings"><small title="${esc(t.trace)}">Trace ${esc(t.trace.slice(0, 8))}</small>${rating("helpful", "Helpful")}${rating("needs_review", "Needs review")}</div>`;
  }
  export function brief(t: ReviewTurn) {
    const lines = [
      t.query.term + " · " + (t.query.skill || "Review"),
      t.instruction || t.query.question,
      "",
      t.summary || "Matching records",
      ...t.evidence.map((r, i) => `[${i + 1}] ${r.title}`),
      ...t.unavailable.map((s) => "Unavailable · " + s),
      "",
      "Sources",
      ...t.evidence.map((r, i) => `[${i + 1}] ${r.source} · ${r.id}`),
    ];
    show(
      "Draft brief",
      `<p>Local draft. Check the evidence before sharing. Closing this window discards edits.</p><textarea aria-label="Draft brief" id="draftBrief" rows="12">${esc(lines.join("\n"))}</textarea><div class="actions">${primary("Copy draft", 'data-act="copyBrief"', "copy")}</div>`,
    );
  }
  export function traceList(rows: ReviewTrace[]) {
    if (!rows.length) return quiet("No saved reviews yet.");
    return rows
      .map(
        (r, i) =>
          `<div class="itemLine traceRow">${stamp(r.agent ? "bolt" : "chat", i)}<strong>${r.agent ? "Agent" : "Chat"} · ${esc(r.id.slice(0, 8))} · ${models[r.mode]}<small>${date(r.updated)} · ${r.elapsed_ms} ms · ${r.records} records · ${r.sources} sources · ${r.missing} unavailable</small></strong><span class="traceRating">${r.rating === "needs_review" ? "Needs review" : r.rating === "helpful" ? "Helpful" : "Unrated"}</span></div>`,
      )
      .join("");
  }
}
