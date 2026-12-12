const $ = (s) => document.querySelector(s),
  root = $("#root"),
  modal = $("#modal");
const paths = {
  store: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 17h7M17 14v7",
  layers: "M12 3l10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
  home: "M3 21V9l9-7 9 7v12h-6v-8H9v8z",
  chat: "M4 4h16q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 1-2M8 9h9M8 13h6",
  plus: "M5 12h14M12 5v14",
  x: "M6 6l12 12M18 6L6 18",
  right: "M9 5l7 7-7 7",
  left: "M15 5l-7 7 7 7",
  arrow: "M3 12h17m-7-7 7 7-7 7",
  send: "M12 20V4m-7 7 7-7 7 7",
  search: "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0M15 15l6 6",
  filter:
    "M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  sort: "M6 3v18m-4-4 4 4 4-4M14 6h8M14 12h6M14 18h4",
  check: "M4 12l5 5L20 6",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  shield: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6",
  spark: "M10 3Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 3ZM19 2v6M16 5h6",
  message: "M4 3h16v14H9l-5 4zM8 8h8m-8 4h5",
  truck:
    "M2 5h12v12H8M4 17H2V5M14 9h4l4 5v3h-2M14 17h2M8 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  chart: "M3 4v16h18M7 15l5-6 3 3 6-8M16 4h5v5",
  headset: "M4 14v-3a8 8 0 1 1 16 0v5q0 5-7 5M4 11h3v6H4ZM20 11h-3v6h3Z",
  box: "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10M8 5l9 5",
  note: "M5 3h14v18H5zM9 8h6M9 12h6M9 16h3",
  calendar: "M4 5h16v16H4zM4 10h16M8 3v4M16 3v4M9 16l2 2 5-5",
  bolt: "M14 2L4 14h7l-1 8 10-13h-7Z",
  panel: "M3 4h18v16H3zM10 4v16",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2q-2 1-2 3M12 17v.2",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  plug: "M8 3v5M16 3v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v4",
  menu: "M4 6h16M4 12h16M4 18h16",
  down: "M5 9l7 7 7-7",
  history: "M3 12a9 9 0 1 0 2-6L3 9m0-6v6h6m3-2v6l4 2",
};
const ico = (key, size = 19) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[key]}"/></svg>`;
const logos = {
  cloud:
    '<path fill="#09a0e4" d="M14 9a10 10 0 0 1 16-1 9 9 0 0 1 14 4c15-5 22 20 5 22q-3 8-13 5-9 10-18 1C1 44-5 21 7 17q1-6 7-8"/><text x="30" y="26" text-anchor="middle" font-family="Arial" font-style="italic" font-weight="bold" fill="white" font-size="10">salesforce</text>',
  mail: '<rect x="15" y="1" width="38" height="39" rx="4" fill="#1364be"/><path fill="#29bcf5" d="M16 10h37v28H16z"/><path fill="#1688de" d="M16 21h37v20H16z"/><path fill="#075ea6" d="M11 19l24 12 23-12v24H11z"/><path fill="#109aec" d="M11 19l44 24H11Z"/><rect y="10" width="30" height="30" rx="3" fill="#014caa"/><circle cx="15" cy="25" r="8" stroke="white" fill="none" stroke-width="4"/>',
  jira: '<path fill="#2684ff" d="M26 2h27v27Q40 29 40 15 26 15 26 2"/><path fill="#1764da" d="M15 13h27v27Q29 40 29 26 15 26 15 13"/><path fill="#084ec0" d="M4 24h27v23Q18 47 18 36 4 36 4 24"/>',
  bi: '<rect x="29" y="1" width="20" height="46" rx="3" fill="#f9ce26"/><rect x="18" y="12" width="20" height="35" rx="3" fill="#efb306"/><rect x="6" y="23" width="20" height="24" rx="3" fill="#d69300"/>',
  wiki: '<path fill="#1769df" d="M6 37Q13 18 25 23l23 10-6 12-21-9-5 8Z"/><path fill="#2795ff" d="M54 10Q47 30 35 25L12 15l6-12 21 9 5-8Z"/>',
  data: '<path fill="none" stroke="#ff402b" stroke-width="4" d="M4 13L30 2l25 11-25 12L4 13v10l26 12 25-12v10L30 45 4 33"/>',
  dyn: '<path fill="#3435ae" d="M13 1l34 14v18L13 47V32l22-9-22-8Z"/><path fill="#5785ff" d="M13 32l22-9 12-8v18L13 47Z"/>',
};
function logo(i) {
  const k = apps[i][3];
  return `<span class="logo l${i % 14}">${logos[k] ? `<svg viewBox="0 0 60 48" width="100%" height="100%">${logos[k]}</svg>` : ico(k, 24)}</span>`;
}
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const skill = (i) => !!apps[i][5],
  kind = (i) => (skill(i) ? "Skill" : "Connector");
const brand = () =>
  `<button class="brand" data-page="default" aria-label="Cortex workspace"><svg class="flowerLogo" xmlns="http://www.w3.org/2000/svg" viewBox="-100 -100 200 200" aria-hidden="true"><defs><linearGradient id="cortexIris" x1="0" y1="0" x2=".6" y2="1"><stop stop-color="#623af6"/><stop offset=".5" stop-color="#a687ff"/><stop offset="1" stop-color="#ff9abd"/></linearGradient></defs><ellipse transform="rotate(0)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(10)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(20)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(30)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(40)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(50)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(60)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(70)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(80)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(90)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(100)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(110)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(120)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(130)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(140)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(150)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(160)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(170)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(180)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(190)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(200)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(210)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(220)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(230)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(240)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(250)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(260)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(270)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(280)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(290)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(300)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(310)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(320)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(330)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(340)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/><ellipse transform="rotate(350)" cy="-32" rx="28" ry="62" stroke="url(#cortexIris)" stroke-width="3.5" fill="none"/></svg><b>Cortex</b></button>`;

const search = (text = "Search apps and skills") =>
  `<label class="search">${ico("search")}<input aria-label="Search" type="search" placeholder="${text}" value="${esc(query)}"><kbd>/</kbd></label>`;
const controls = () =>
  `<div class="controls">${(page === "My apps" ? ["All", "Connectors", "Skills"] : ["All", "Connectors", "Skills", "Installed"]).map((f) => `<button data-filter="${f}" class="${f === filter ? "on" : ""}">${f}${f === "Installed" ? `<sup>${mine.size}</sup>` : ""}</button>`).join("")}<div class="spacer"></div><button class="sort" data-act="sort" title="Change sorting">${ico("sort", 16)}<span>${sort ? "A–Z" : "Featured"}</span></button></div>`;

const empty = () =>
  `<div class="empty">${ico("search", 28)}<h3>No matching apps</h3><button class="primary" data-act="reset">Reset filters</button></div>`;

function bloom() {
  return `<svg class="bloom" viewBox="-100 -100 200 200" aria-hidden="true"><defs><linearGradient id="petal" x1="0" y1="0" x2=".6" y2="1"><stop stop-color="#6d40fa"/><stop offset=".5" stop-color="#b799ff"/><stop offset="1" stop-color="#ffa4b9"/></linearGradient></defs>${Array.from({ length: 36 }, (_, i) => `<ellipse transform="rotate(${i * 10})" cy="-32" rx="28" ry="62" stroke="url(#petal)" stroke-width="2.8" fill="none"/>`).join("")}</svg>`;
}

function tiles(ids) {
  return (
    ids
      .map(
        (i) =>
          `<button data-app="${i}"><span>${logo(i)}${mine.has(i) ? `<b>${ico("check", 12)}</b>` : ""}</span>${apps[i][0]}</button>`,
      )
      .join("") || empty()
  );
}

const themes = {
  violet: "Violet & white",
  lilac: "Lilac",
  azure: "Azure",
  iris: "Original Iris",
};
let theme = "violet";
function applyTheme() {
  const value = new URL(location.href).searchParams.get("theme");
  theme = Object.hasOwn(themes, value) ? value : "violet";
  document.body.classList.toggle("daylight", theme !== "azure");
  document.body.dataset.theme = theme;
}
applyTheme();
window.addEventListener("popstate", applyTheme);
function sky() {
  let glow = "";
  for (let n = 0; n < 27; n++) {
    const s = n / 26;
    const y = 278 + s * 734;
    const d = `M-80 ${550 + 490 * s} C160 ${683 + 250 * s} 350 ${890 + 50 * s} 730 ${780 + 68 * s} S1320 ${y + 320 - 510 * s} 1650 ${y}`;
    const tint = [
      "#6af6ff",
      "#bfd4ff",
      "#b887ff",
      "#ffffff",
      "#469bff",
      "#fb9dff",
    ][n % 6];
    glow += `<path d="${d}" stroke="${tint}" stroke-width="${n % 6 === 0 ? 4 : 1}" opacity="${n % 5 === 0 ? 0.64 : 0.29}"/>`;
    if (n % 4 === 0)
      glow += `<path d="${d}" stroke="${tint}" stroke-width="14" opacity=".38" filter="url(#fog)"/>`;
  }
  return `<div class="atmos" aria-hidden="true"><svg viewBox="0 0 1600 950" preserveAspectRatio="none"><defs><filter id="fog" x="-30%" y="-60%" width="160%" height="220%"><feGaussianBlur stdDeviation="10"/></filter></defs><g fill="none">${glow}</g></svg></div>`;
}
Object.assign(paths, {
  sun: "M17 12a5 5 0 1 0-10 0 5 5 0 1 0 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  moon: "M20.5 14.2A9 9 0 0 1 9.8 3.5 9 9 0 0 0 20.5 14.2Z",
  folder:
    "M2 6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2z",
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  db: "M3 6a9 4 0 1 1 18 0 9 4 0 1 1-18 0v12a9 4 0 0 0 18 0V6M3 12a9 4 0 0 0 18 0",
  agent: "M12 3a9 9 0 1 1-9 9 9 9 0 0 1 9-9ZM9 9v5m6-5v5",
  run: "M6 4v16l13-8z",
  people:
    "M15 21v-2q0-5-7-5t-7 5v2M12 7a4 4 0 1 0-8 0 4 4 0 0 0 8 0M16 4q6 3 0 7m2 4q5 2 4 6",
  route:
    "M8 6h8m-4 0v12h4M8 6a3 3 0 1 0-6 0 3 3 0 1 0 6 0M22 6a3 3 0 1 0-6 0 3 3 0 1 0 6 0M22 18a3 3 0 1 0-6 0 3 3 0 1 0 6 0",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  doc: "M5 2h9l5 5v15H5zM13 2v6h6M9 12h6M9 16h4",
});
const titles = {
  discover: "Discover",
  projects: "Projects",
  project: "Projects",
  knowledge: "Knowledge",
  agents: "Agents",
  admin: "Administration",
};
const routes = {
  Workspace: "home",
  Projects: "projects",
  Knowledge: "knowledge",
  Agents: "agents",
  "App store": "store",
  "My apps": "library",
};
const navIcons = ["chat", "folder", "book", "spark", "store", "layers"];
function topbar() {
  const choices = Object.keys(routes)
    .map(
      (p, i) =>
        `<button class="${page === p ? "on" : ""}" data-page="${p}" title="${p}">${ico(navIcons[i], 17)}<span>${p}</span></button>`,
    )
    .join("");
  return ` ${sky()}<header>${brand()}<nav>${choices}</nav><div class="spacer"></div><button class="goDiscover ${screen==="discover"?"active":""}" data-discover="All" title="Discover (⌘ K / Ctrl K)" aria-label="Discover">${ico("search",20)}</button><button class="skySwitch" data-act="light" title="Change palette" aria-label="Change palette"><span class="paint ${theme}"></span></button>${desk.admin ? `<button class="goAdmin ${screen === "admin" ? "active" : ""}" title="Administration" aria-label="Administration" data-go="admin">${ico("shield", 21)}</button>` : ""}${identity()}<button class="goMenu" aria-label="Open navigation" data-act="menu">${ico("menu")}</button></header>`;
}

const stamp = (icon, tint = 0) =>
  `<span class="stamp tint${tint % 4}">${ico(icon, 20)}</span>`;
const face = (p, n) => `<span class="face tint${n % 4}">${p}</span>`;
const arrow = () => ico("right", 16);
const primary = (t, attr, icon = "plus") =>
  `<button class="primary" ${attr}>${ico(icon, 17)} ${t}</button>`;
const segment = (options, sel, action) =>
  `<div class="segment">${options.map((x) => `<button class="${sel === x ? "active" : ""}" data-${action}="${esc(x)}">${esc(x)}</button>`).join("")}</div>`;

function landscape(n, id) {
  const [sky, haze, far, mid, near] =
    theme === "violet"
      ? [
          ["#c8a5ff", "#f5f0ff", "#c6abff", "#a681f2", "#7646df"],
          ["#bdabff", "#efeaff", "#b7a3ed", "#9181ea", "#6443c6"],
          ["#c9adfb", "#fbf7ff", "#d9c1fc", "#bc97f4", "#8652dc"],
        ][n % 3]
      : [
          ["#97bafd", "#f1d9fe", "#af9bf8", "#9186ef", "#7455d3"],
          ["#90cdfd", "#dcf8ff", "#6fcce8", "#56a7e5", "#427bd7"],
          ["#edbaff", "#ffe4df", "#f7b9ca", "#e898cd", "#ad7ee3"],
        ][n % 3];
  const peaks = [
    [
      "M0 85 Q50 62 118 78 T270 65 T430 90",
      "M0 98 C80 15 200 152 300 87 S421 44 454 53",
      "M0 66 C125 67 211 169 427 75",
    ],
    [
      "M0 65 Q49 39 107 68 T209 69 T298 62 T425 68",
      "M0 104 C105 100 163 23 303 82 Q363 114 425 66",
      "M0 75 C155 141 303 103 424 57",
    ],
    [
      "M0 53 Q94 28 159 70 T300 62 T425 38",
      "M0 63 Q105 61 162 94 C221 124 281 34 424 69",
      "M0 115 C151 48 190 140 426 74",
    ],
  ][n % 3];
  const sx = [280, 147, 242][n % 3],
    sy = [52, 59, 44][n % 3];
  return `<svg class="scenery" aria-hidden="true" viewBox="0 0 420 142" preserveAspectRatio="xMidYMid slice"><defs>
 <linearGradient id="sky${id}" x2=".25" y2="1"><stop stop-color="${sky}"/><stop offset=".7" stop-color="${haze}"/></linearGradient>
 <radialGradient id="glow${id}"><stop stop-color="#fff" stop-opacity=".9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>
 <rect width="420" height="142" fill="url(#sky${id})"/><circle cx="${sx}" cy="${sy}" r="97" fill="url(#glow${id})"/><circle cx="${sx}" cy="${sy}" r="25" fill="#fffffff5"/>
 ${[48, 76, 105].map((r) => `<circle cx="${sx}" cy="${sy}" r="${r}" stroke="white" stroke-opacity=".47" fill="none"/>`).join("")}
 ${peaks.map((d, i) => `<path d="${d}V160H0Z" fill="${[far, mid, near][i]}" fill-opacity=".83"/><path d="${d}" stroke="white" stroke-opacity=".68" fill="none"/>`).join("")}
 ${Array.from({ length: 14 }, (_, i) => `<path d="${peaks[2]}" transform="translate(0,${i * 3})" stroke="white" stroke-opacity=".22" fill="none"/>`).join("")}</svg>`;
}
const titlebar = (h, tag, action) =>
  `<div class="pageTitle"><div><h1>${esc(h)}</h1><p>${esc(tag)}</p></div>${action}</div>`;

function avatarArt(job) {
  return `<svg class="agentLogo" aria-hidden="true" viewBox="-60 -60 120 120">${Array.from({ length: 30 }, (_, i) => `<ellipse transform="rotate(${i * 12})" cy="-${[17, 20, 13][job]}" rx="${[23, 14, 37][job]}" ry="${[36, 34, 38][job]}" stroke="hsl(${[230, 186, 278][job] + i * 2} 85% 67%)" stroke-width="1.75" fill="none"/>`).join("")}</svg>`;
}

Object.assign(paths, {
  pin: "M15 3l6 6-5 2-3 4v4l-8-8h4l4-3zM9 15l-6 6",
  copy: "M8 8h12v13H8zM4 17V3h12",
  back: "M21 12H4m7-7-7 7 7 7",
  dots: "M5 12h.1M12 12h.1M19 12h.1",
  trend: "M3 17l7-7 4 4 7-8M15 6h6v6",
  bookmark: "M6 3h12v18l-6-4-6 4z",
});

function art(n) {
  const colors =
    theme === "violet"
      ? [
          ["#f5eeff", "#c7adff", "#7441de"],
          ["#e6deff", "#c7b1f7", "#6631c9"],
          ["#eee5ff", "#b6a1fc", "#664eda"],
        ][n]
      : [
          ["#efe7ff", "#b599fa", "#6c3eea"],
          ["#fde7ee", "#ffacb6", "#ff7068"],
          ["#dcf4ff", "#7fd7f4", "#4881ed"],
        ][n];
  let lines = "";
  for (let k = 0; k < 28; k++) {
    const x = k / 27;
    if (n === 1) {
      lines += `<ellipse cx="${100 + x * 122}" cy="${40 + 16 * Math.cos(x * 5)}" rx="102" ry="51" transform="rotate(${x * 68 - 27} ${100 + x * 122} 42)" stroke="${colors[2]}" stroke-width="1" stroke-opacity=".52" fill="none"/>`;
      continue;
    }
    if (n === 2) {
      lines += `<path d="M-15 ${52 + 46 * x} C60 ${-44 + 111 * x} 104 ${116 - 77 * x} 158 ${48 + 29 * x} S241 ${-38 + 104 * x} 318 ${15 + 36 * x}" stroke="${colors[2]}" stroke-opacity=".58" stroke-width=".95" fill="none"/>`;
      continue;
    }
    lines += `<path stroke="${colors[2]}" opacity="${0.34 + x * 0.3}" stroke-width=".82" fill="none" d="M-10 ${76 - 40 * x} C 65 ${-80 + 170 * x}, 100 ${138 - 74 * x}, 160 ${40 + 35 * x} S 247 ${65 - 150 * x},330 ${2 + 85 * x}"/>`;
  }
  return `<svg class="art" aria-hidden="true" viewBox="0 0 300 90" preserveAspectRatio="none" style="background:linear-gradient(120deg,${colors[0]},${colors[1]})">${lines}</svg>`;
}

function show(title, html) {
  modal.innerHTML = `<section class="box"><div class="heading"><h3>${title}</h3><button data-act="close" aria-label="Close">${ico("x")}</button></div>${html}</section>`;
  if (!modal.open) modal.showModal();
}
function flash(msg) {
  $("#toast").textContent = msg;
  $("#toast").classList.add("visible");
  clearTimeout(tip);
  tip = setTimeout(() => $("#toast").classList.remove("visible"), 1700);
}
