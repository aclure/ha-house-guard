// The House Guard page in the left menu: reports, history and settings.
const LS = ["light", "switch"];
const ent = (domain, multiple = false) => ({ entity: { multiple, filter: { domain } } });
const num = (min, max, unit) => ({ number: { min, max, mode: "box", unit_of_measurement: unit } });
const clock = { time: { no_second: true } };
const HELP = "https://github.com/aclure/ha-house-guard#choose-an-ai";

const LEVELS = { high: "High", medium: "Medium", low: "Low", none: "No threat", unchecked: "Not checked" };
const DUTY = { night: "Night watch is on", away: "Away watch is on", vacation: "Vacation watch is on" };

const hasHouseSitter = (hass) => Object.values(hass.entities).some((entity) => entity.platform === "house_sitter");
const twice = (what) => (hass) => hasHouseSitter(hass)
  ? `House Sitter can do this too. Turn off ${what} on the House Sitter page, so you don't hear everything twice.` : "";

const sitterDoors = (hass) => hasHouseSitter(hass)
  ? "While House Sitter is on, it looks after the doors on its own list, and House Guard leaves those alone. When it is off, House Guard does them all." : "";

// The sensors of the same device: person detection if it has that, otherwise motion.
const cameraSensors = (hass, camera) => {
  const device = hass.entities[camera]?.device_id;
  if (!device) return [];
  const all = Object.values(hass.entities).filter((entity) => entity.device_id === device && !entity.hidden && entity.entity_id.startsWith("binary_sensor.")).map((entity) => entity.entity_id);
  const person = all.filter((id) => /person|human|people/.test(id));
  if (person.some((id) => hass.states[id]?.state !== "unavailable")) return person;
  return person.concat(all.filter((id) => ["motion", "occupancy"].includes(hass.states[id]?.attributes.device_class)));
};
// Every camera once, although many have several streams.
const findCameras = (hass, items) => {
  const used = new Set(items.map((item) => hass.entities[item.camera]?.device_id || item.camera));
  const poor = (id) => /low|medium|sub|insecure|package/.test(id);
  return Object.keys(hass.states).filter((id) => id.startsWith("camera.") && !hass.entities[id]?.hidden)
    .sort((a, b) => poor(a) - poor(b) || a.localeCompare(b))
    .filter((id) => { const key = hass.entities[id]?.device_id || id; return !used.has(key) && used.add(key); })
    .map((camera) => ({ camera, name: "", sensors: cameraSensors(hass, camera), when: "both", note: "" }));
};

const allCameras = (hass, items) => [...items.filter((item) => item.camera), ...findCameras(hass, items)];

const cameraName = (hass, item) => item.name || hass.states[item.camera]?.attributes.friendly_name || item.camera;

const SECTIONS = [
  {
    key: "night", icon: "mdi:weather-night", title: "Night watch",
    text: "Every night between these times, also when you are home.",
    form: [["start", "From", clock], ["stop", "Until", clock]],
  },
  {
    key: "away", icon: "mdi:home-export-outline", title: "Away watch",
    text: "Day or night, whenever none of these people are home.",
    form: [
      ["people", "People", ent("person", true)],
      ["all_cameras", "All cameras", { boolean: {} }, "Watch every camera in Home Assistant, also those that are not checked under Cameras below"],
      ["leave_out", "Check a camera to leave it out", (hass, panel) => ({ select: { multiple: true, mode: "list", options: allCameras(hass, panel._settings.cameras.items).map(({ camera, name }) => ({ value: camera, label: cameraName(hass, { camera, name }) })) } }), "Only for the away watch. The night watch uses the cameras checked below", (away) => away.all_cameras],
      ["vacation", "Also on while this is on (optional)", ent(["switch", "input_boolean"]), (hass) => hasHouseSitter(hass) ? "For example the House Sitter switch, or your own vacation switch" : "For example your own vacation switch"],
    ],
    note(hass, conf, panel) {
      if (!conf.all_cameras) return "";
      const out = new Set(conf.leave_out || []);
      const blind = allCameras(hass, panel._settings.cameras.items).filter((item) => !out.has(item.camera) && !item.sensors?.length)
        .map((item) => cameraName(hass, item));
      return blind.length ? `No motion or person sensor was found for ${blind.join(", ")}. Check ${blind.length > 1 ? "them" : "it"} under Cameras and choose a sensor, or it can't be watched.` : "";
    },
  },
  {
    key: "cameras", icon: "mdi:cctv", title: "Cameras",
    text: "Check the cameras to watch. When a sensor of one goes off, the AI looks at its picture, and you are alerted when it looks serious. In the hint, tell the AI what is always there, such as: the pickup truck is ours, and the bright spot on the right is glare.",
    hint: [["note", "Hint for the AI (optional)", { text: { multiline: true } }]],
    more: [
      ["name", "Name in alerts and reports (optional)", { text: {} }, "Such as Driveway. Leave empty to use the camera's own name"],
      ["sensors", "Its person, vehicle or motion sensors", ent("binary_sensor", true), "Person detection gives far fewer false alarms than motion"],
      ["when", "Watch", { select: { mode: "dropdown", options: [{ value: "both", label: "At night and when nobody is home" }, { value: "away", label: "Only when nobody is home (indoor cameras)" }] } }],
    ],
    form: [["cooldown", "Pause between checks of the same camera", num(0, 60, "min")]],
    note: twice("Cameras"),
    extra(panel, item) {
      const said = el("div", { className: "said" });
      const button = el("button", { className: "try", textContent: "Test this camera", onclick: async () => {
        button.disabled = true;
        said.textContent = "Taking a picture. A home AI can need a minute.";
        try {
          const seen = await panel._hass.callWS({ type: "house_guard/look", item: clean(copy(item)) });
          said.replaceChildren(...(seen.image ? [el("img", { src: `data:image/jpeg;base64,${seen.image}`, alt: "" })] : []),
            chip(seen.level), ` ${seen.summary}`);
        } catch (err) { said.textContent = err.message || "That did not work."; }
        button.disabled = false;
      } });
      return [button, said];
    },
  },
  {
    key: "ai", store: "cameras", icon: "mdi:creation", title: "AI that checks the pictures",
    text: "It can run at home or online. Without one, you are told about all movement.",
    form: [
      ["ai_task", "Main AI", ent("ai_task")],
      ["ai_backup", "Backup AI (optional)", ent("ai_task"), "Used when the main one does not answer"],
    ],
    note(hass, conf) {
      const used = [conf.ai_task, conf.ai_backup].filter(Boolean);
      if (!used.length) return Object.keys(hass.states).some((id) => id.startsWith("ai_task.")) ? "No AI is chosen." : "You have no AI yet. Add one below, then come back and choose it.";
      return used.map((id) => `${hass.states[id]?.attributes.friendly_name || id}: ` + (hass.entities[id]?.platform === "ollama"
        ? "pictures go to your own Ollama server." : "pictures are sent to an online service, unless you run this AI yourself.")).join(" ");
    },
    links: [
      ["Add a local AI (Ollama)", "/config/integrations/dashboard/add?domain=ollama"],
      ["Add Claude (online)", "/config/integrations/dashboard/add?domain=anthropic"],
      ["How to set it up", HELP],
    ],
  },
  {
    key: "doors", icon: "mdi:lock", title: "Doors",
    text: "Checks the doors at the start of a watch and again on every round, and locks what is unlocked. You hear about a door that won't lock.",
    add: "Add a door", main: "lock", fresh: { sensor: null },
    item: [
      ["lock", "Lock", ent("lock")],
      ["sensor", "Door sensor (optional)", ent("binary_sensor"), "The lock is left alone while this shows the door open"],
    ],
    form: [
      ["recheck", "A round every", num(10, 480, "min")],
      ["delay", "When nobody is home, lock a door left unlocked for", num(1, 60, "min")],
    ],
    note: sitterDoors,
  },
  {
    key: "alerts", always: true, icon: "mdi:bell", title: "Alerts",
    text: "Medium and high threats are sent with the picture. High also sounds on a silenced phone, if the phone allows it.",
    form: [
      ["notify", "Send to", (hass) => ({ select: { multiple: true, mode: "list", options: Object.keys(hass.services.notify || {}).filter((name) => !["send_message", "persistent_notification"].includes(name)).sort() } }), "Phones are listed after you install the Home Assistant app on them and sign in"],
      ["quiet", "Stay quiet after someone comes or goes", num(0, 60, "min"), "So you don't get alerts about yourself. High threats are always sent"],
      ["lights", "Turn on when the threat is high (optional)", ent(LS, true)],
    ],
  },
  {
    key: "reports", icon: "mdi:clipboard-text-clock", title: "Reports",
    text: "At the end of every watch, a report of what was seen, the doors and what needs a look.",
    form: [
      ["ai_task", "AI that writes the summary (optional)", ent("ai_task"), "Leave empty to use the AI that checks the pictures. This one only gets text, so a small text model is fine"],
      ["tell", "Send the headline to the phones above", { boolean: {} }],
      ["shortest", "No report for a watch shorter than", num(0, 720, "min")],
      ["keep", "Delete pictures and events after", num(1, 365, "days"), "Reports stay until you delete them, without their pictures"],
    ],
    links: [["How to set up an AI", HELP]],
  },
];

const CSS = `
:host{display:block;min-height:100vh;background:var(--primary-background-color);color:var(--primary-text-color)}
.bar{position:sticky;top:0;z-index:4;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,#fff)}
.bar>div{display:flex;align-items:center;gap:8px;height:56px;padding:0 12px;font-size:20px}
.tabs{display:flex;justify-content:center;gap:4px}
.tabs button{border:0;border-radius:0;color:inherit;padding:10px 18px;border-bottom:3px solid transparent;opacity:.75}
.tabs button[aria-selected=true]{border-color:currentColor;opacity:1}
main{max-width:760px;margin:0 auto;padding:16px 16px 96px;display:grid;grid-template-columns:minmax(0,1fr);gap:16px}
section{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:12px;padding:16px}
.top{display:flex;align-items:center;gap:12px}
.top ha-icon{color:var(--primary-color)}
.top h2{flex:1;margin:0;font-size:18px;font-weight:500}
p{margin:6px 0 14px;color:var(--secondary-text-color);line-height:1.45}
p:empty{display:none}
.item{border:1px solid var(--divider-color);border-radius:8px;padding:12px;margin-bottom:12px}
button{font:inherit;cursor:pointer;border-radius:18px;padding:8px 16px;border:1px solid var(--divider-color);background:none;color:var(--primary-color)}
button.main{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:transparent}
button.red{color:var(--error-color)}
.item button{margin:10px 8px 0 0}
.filters{display:flex;flex-wrap:wrap;gap:8px}
.filters button[aria-pressed=true]{background:var(--primary-color);color:var(--text-primary-color,#fff)}
.links{display:flex;flex-wrap:wrap;gap:10px 18px;margin-top:12px}
a{color:var(--primary-color)}
.said{color:var(--secondary-text-color);line-height:1.45;margin-top:8px}
.said:empty{display:none}
.said img{display:block;max-width:100%;max-height:300px;border-radius:8px;margin-bottom:8px}
button:disabled{opacity:.5;cursor:default}
.add{margin-bottom:14px}
.cams{margin-bottom:16px}
.cam{border-top:1px solid var(--divider-color);padding:4px 0}
.cam:first-child{border-top:0}
.cam label{display:flex;align-items:center;gap:12px;padding:8px 0;cursor:pointer}
.cam input{width:18px;height:18px;margin:0;flex:none;accent-color:var(--primary-color)}
.cam small{color:var(--secondary-text-color)}
.cam>div{padding:0 0 12px 30px}
.cam summary{color:var(--primary-color);padding:8px 0}
.cam details button{margin-top:10px}
.cam p{margin:8px 0 0}
.off{opacity:.55}
ul{list-style:none;margin:8px 0 0;padding:0}
ul.log{max-height:260px;overflow:auto}
li{display:flex;gap:12px;padding:5px 0;line-height:1.4}
li time,li b{flex:0 0 118px;font-weight:400;color:var(--secondary-text-color)}
h3{margin:18px 0 0;font-size:14px;font-weight:500}
details>summary{cursor:pointer;list-style:none;display:grid;gap:4px}
details>summary::-webkit-details-marker{display:none}
summary small{color:var(--secondary-text-color);font-size:13px}
summary b{font-size:16px;font-weight:500;line-height:1.4}
.words{color:var(--primary-text-color);margin:14px 0}
.facts{display:flex;flex-wrap:wrap;gap:8px 28px;margin:0 0 4px}
.facts div{display:grid}
.facts b{font-size:22px;font-weight:500}
.facts span{color:var(--secondary-text-color);font-size:13px}
.event{display:grid;grid-template-columns:132px minmax(0,1fr);gap:12px;padding:10px 0;border-top:1px solid var(--divider-color)}
h3+.event{border-top:0}
section>.event:first-child{border-top:0}
.event>button{padding:0;border:0;border-radius:6px;overflow:hidden;height:76px;background:var(--divider-color)}
.event img{width:132px;height:76px;object-fit:cover;display:block}
.event p{margin:4px 0 0;color:var(--primary-text-color)}
.event small{color:var(--secondary-text-color)}
.event.bare{grid-template-columns:minmax(0,1fr)}
.chip{display:inline-block;border-radius:10px;padding:1px 9px;font-size:12px;margin-right:6px;border:1px solid var(--divider-color);color:var(--primary-text-color)}
.chip.high{background:var(--error-color,#db4437);color:#fff;border-color:transparent}
.chip.medium,.chip.unchecked{background:var(--warning-color,#ffa600);color:#000;border-color:transparent}
.more{justify-self:center}
.big{position:fixed;inset:0;z-index:9;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,.88);border:0;border-radius:0;padding:12px}
.big img{max-width:100%;max-height:100%}
.save{position:fixed;left:0;right:0;bottom:0;z-index:5;display:flex;justify-content:center;align-items:center;gap:12px;padding:12px;background:var(--card-background-color);border-top:1px solid var(--divider-color)}
.save[hidden]{display:none}
.err{color:var(--error-color)}
@media(max-width:480px){.event{grid-template-columns:96px minmax(0,1fr)}.event img{width:96px}li time,li b{flex-basis:92px}}
`;

// Home Assistant loads its form parts only when needed, so ask for them.
async function loadForm() {
  if (customElements.get("ha-form") && customElements.get("ha-selector")) return;
  if (!window.loadCardHelpers) {
    await customElements.whenDefined("partial-panel-resolver");
    const resolver = document.createElement("partial-panel-resolver");
    const routes = resolver._getRoutes ? resolver._getRoutes([{ component_name: "lovelace", url_path: "x" }]) : resolver.getRoutes([{ component_name: "lovelace", url_path: "x" }]);
    await routes?.routes?.x?.load?.();
  }
  const helpers = await window.loadCardHelpers();
  const card = await helpers.createCardElement({ type: "button" });
  await customElements.whenDefined(card.localName);
  await card.constructor.getConfigElement();
  await customElements.whenDefined("ha-form");
}

const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
};
const copy = (value) => JSON.parse(JSON.stringify(value));
// An emptied box means "use the default".
const clean = (value) => {
  if (Array.isArray(value)) return value.map(clean);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).filter(([, v]) => v !== null && v !== "").map(([k, v]) => [k, clean(v)]));
};
// What set off the camera, without repeating the camera's own name.
const trigger = ({ sensor, camera }) => {
  if (!sensor) return "";
  const short = sensor.toLowerCase().startsWith(camera.toLowerCase()) ? sensor.slice(camera.length).trim() : sensor;
  return short ? ` · ${short}` : "";
};
const chip = (level) => el("span", { className: `chip ${level}`, textContent: LEVELS[level] || level });

class HouseGuardPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._forms = [];
    this._notes = [];
    this._tab = "reports";
    this._level = "";
  }

  set hass(hass) {
    this._hass = hass;
    this._renew();
    for (const form of this._forms) form.hass = hass;
    if (this._menu) this._menu.hass = hass;
    this._start();
  }

  // After an update an open page is still the old one. Load the new one, but never lose unsaved changes.
  _renew() {
    const url = this._hass.panels?.["house-guard"]?.config?._panel_custom?.module_url;
    if (!url || import.meta.url.endsWith(url) || this._bar?.hidden === false) return;
    // Once for each version, so it can't go round in circles.
    if (sessionStorage.getItem("house-guard-page") === url) return;
    sessionStorage.setItem("house-guard-page", url);
    location.reload();
  }

  set narrow(value) {
    this._narrow = value;
    if (this._menu) this._menu.narrow = value;
  }

  connectedCallback() {
    this._start();
  }

  disconnectedCallback() {
    this._unsub?.then((stop) => stop()).catch(() => {});
    this._unsub = undefined;
  }

  _start() {
    if (this._unsub || !this._hass || !this.isConnected) return;
    this._unsub = this._hass.connection.subscribeMessage((data) => this._update(data), { type: "house_guard/subscribe" });
    this._unsub.catch((err) => {
      this.shadowRoot.replaceChildren(el("style", { textContent: CSS }), el("main", {}, el("p", { className: "err", textContent: err.message || "House Guard is not running." })));
    });
  }

  async _update(data) {
    const before = this._data;
    this._data = data;
    if (!this._settings) {
      this._settings = copy(data.settings);
      // Nothing to watch yet: start at the settings.
      if (!data.settings.cameras.items.length && !data.settings.doors.items.length) this._tab = "settings";
      this._frame();
      await loadForm().catch((err) => console.error("House Guard: form parts did not load", err));
      this._open(this._tab);
    } else if (this._tab === "reports" && before.report !== data.report) {
      this._reports();
    }
    this._status();
  }

  _frame() {
    this._menu = Object.assign(document.createElement("ha-menu-button"), { hass: this._hass, narrow: this._narrow });
    this._tabs = el("div", { className: "tabs" }, ...[["reports", "Reports"], ["history", "History"], ["settings", "Settings"]].map(([key, text]) => {
      const tab = el("button", { textContent: text, onclick: () => this._open(key) });
      tab.setAttribute("role", "tab");
      tab.dataset.key = key;
      return tab;
    }));
    this._tabs.setAttribute("role", "tablist");
    this._main = el("main");
    this._error = el("span", { className: "err" });
    this._saveButton = el("button", { className: "main", textContent: "Save", onclick: () => this._save() });
    this._bar = el("div", { className: "save", hidden: true }, this._error,
      el("button", { textContent: "Undo changes", onclick: () => this._undo() }), this._saveButton);
    this.shadowRoot.replaceChildren(el("style", { textContent: CSS }),
      el("div", { className: "bar" }, el("div", {}, this._menu, el("span", { textContent: "House Guard" })), this._tabs), this._main, this._bar);
  }

  _open(tab) {
    this._tab = tab;
    for (const button of this._tabs.children) button.setAttribute("aria-selected", button.dataset.key === tab);
    this._power = this._state = this._lists = undefined;
    ({ reports: () => this._reports(), history: () => this._history(), settings: () => this._build() })[tab]();
    this._status();
  }

  // ---- small helpers ------------------------------------------------------

  _at(when, style) {
    return new Date(typeof when === "number" ? when * 1000 : when).toLocaleString(this._hass.locale?.language, style);
  }

  _top(icon, title, control) {
    const picture = document.createElement("ha-icon");
    picture.icon = icon;
    return el("div", { className: "top" }, picture, el("h2", { textContent: title }), ...(control ? [control] : []));
  }

  _toggle(checked, changed, label) {
    const toggle = document.createElement("ha-switch");
    toggle.checked = checked;
    toggle.setAttribute("aria-label", label);
    toggle.addEventListener("change", () => changed(toggle.checked));
    return toggle;
  }

  _statusCard() {
    this._power = this._toggle(false, (on) => this._setActive(on), "House Guard");
    this._state = el("p");
    this._lists = el("div");
    return el("section", {}, this._top("mdi:shield-home", "House Guard", this._power), this._state, this._lists);
  }

  _status() {
    if (!this._power) return;
    const { active, duty, log, settings } = this._data;
    this._power.checked = active;
    this._state.textContent = !active ? "Off. Nothing is watched." : duty ? `${DUTY[duty]}.`
      : "Standing by. " + [settings.night.enabled ? `The night watch starts at ${this._at(`2000-01-01T${settings.night.start}`, { timeStyle: "short" })}` : "",
        settings.away.enabled && settings.away.people.length ? "the away watch starts when everyone has left" : ""].filter(Boolean).join(", and ") + ".";
    this._lists.replaceChildren(...(log.length ? [el("h3", { textContent: "Recent activity" }), el("ul", { className: "log" }, ...log.map((row) =>
      el("li", {}, el("time", { textContent: this._at(row.time, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) }), el("span", { textContent: row.text }))))] : []));
  }

  _event(event, style) {
    const words = el("div", {}, chip(event.level), el("small", { textContent: `${this._at(event.ts, style)} · ${event.camera}${trigger(event)}${event.alerted ? " · alert sent" : ""}` }), el("p", { textContent: event.summary }));
    if (!event.thumb) return el("div", { className: "event bare" }, words);
    const row = el("div", { className: "event" });
    const picture = el("button", { ariaLabel: "Show the picture", onclick: () => this._show(event.full) },
      // The picture may have been deleted since.
      el("img", { src: event.thumb, loading: "lazy", alt: "", onerror: () => { picture.remove(); row.className = "event bare"; } }));
    row.append(picture, words);
    return row;
  }

  _show(src) {
    const big = el("button", { className: "big", ariaLabel: "Close", onclick: () => big.remove() }, el("img", { src, alt: "" }));
    big.addEventListener("keydown", (event) => { if (event.key === "Escape") big.remove(); });
    this.shadowRoot.append(big);
    big.focus();
  }

  // Shows rows a page at a time.
  async _pages(list, more, size, load, draw) {
    more.disabled = true;
    try {
      const rows = await load();
      if (!list.isConnected && list.parentNode !== this._main) return [];
      list.append(...rows.map(draw));
      more.hidden = rows.length < size;
      return rows;
    } finally {
      more.disabled = false;
    }
  }

  // ---- reports ------------------------------------------------------------

  async _reports() {
    const list = el("div", { style: "display:contents" });
    let last;
    const load = () => this._hass.callWS({ type: "house_guard/reports", ...(last ? { before: last } : {}) });
    const more = el("button", { className: "more", textContent: "Show more", hidden: true, onclick: () => next() });
    const next = async () => {
      const rows = await this._pages(list, more, 10, load, (report) => this._report(report, !last && !list.children.length));
      last = rows.at(-1)?.id ?? last;
      return rows;
    };
    const said = el("span", { className: "said" });
    const write = el("button", { textContent: "Report on the last 12 hours", onclick: async () => {
      write.disabled = true;
      said.textContent = " Writing it. A home AI can need a minute.";
      try {
        await this._hass.callWS({ type: "house_guard/write_report" });
        said.textContent = "";
      } catch (err) { said.textContent = ` ${err.message || "That did not work."}`; }
      write.disabled = false;
    } });
    this._main.replaceChildren(this._statusCard(), el("div", {}, write, said), list, more);
    this._status();
    if (!(await next()).length && !list.children.length) list.append(el("section", {}, el("p", { textContent: "No reports yet. The first one is written at the end of the next watch." })));
    else list.querySelector("details")?.setAttribute("open", "");
  }

  _rows(rows) {
    return el("ul", {}, ...rows.map(([name, text]) => el("li", {}, el("b", { textContent: name }), el("span", { textContent: text }))));
  }

  _totals({ events }) {
    const cameras = {};
    for (const { camera } of events) cameras[camera] = (cameras[camera] || 0) + 1;
    return [
      ["By rating", Object.entries(LEVELS).map(([level, text]) => `${text} ${events.filter((event) => event.level === level).length}`).join(" · ")],
      ["By camera", Object.entries(cameras).sort((a, b) => b[1] - a[1]).map(([camera, count]) => `${camera} ${count}`).join(" · ")],
    ];
  }

  _statusRows({ status, unlocked, offline, failed }) {
    return [
      ...(status.locks ? [["Doors", unlocked.length ? `Not locked: ${unlocked.join(", ")}` : "All locked"]] : []),
      ...(status.cameras ? [["Cameras", offline.length ? `Offline: ${offline.join(", ")}` : "All online"]] : []),
      ...(status.home ? [["At home", status.home.join(", ") || "Nobody"]] : []),
      ...status.ai.map(({ name, answered }, index) => [index ? "Backup AI" : "Main AI", `${name}: ${answered == null ? "not used since the last restart" : answered ? "answered the last time it was asked" : "did not answer the last time it was asked"}`]),
      ...(status.ai.length ? [["AI checks", failed ? `${failed} failed` : "None failed"]] : []),
    ];
  }

  _report(report) {
    const day = { weekday: "short", month: "short", day: "numeric" };
    const time = { hour: "numeric", minute: "2-digit" };
    const sameDay = this._at(report.start, day) === this._at(report.end, day);
    const style = report.end - report.start > 72000 ? { ...day, ...time } : time;
    const card = el("section");
    const checks = report.doors.filter((door) => door.kind === "round");
    const wrong = Object.values(report.false_alarms).reduce((sum, count) => sum + count, 0);
    const fact = (value, text) => el("div", {}, el("b", { textContent: value }), el("span", { textContent: text }));
    const doors = report.doors.filter((door) => door.kind === "change" || !door.text.endsWith("all doors locked"));
    const body = el("div", {},
      el("p", { className: "words", textContent: report.summary }),
      el("div", { className: "facts" }, fact(report.events.length, "events"), fact(report.alerts, "alerts sent"),
        // A report from an older guard does not know these.
        ...(report.moved ? [] : [fact(wrong, "false alarms"), fact(checks.length, "door checks")])),
      ...(report.advice.length ? [el("h3", { textContent: "Needs a look" }), el("ul", {}, ...report.advice.map((text) => el("li", { textContent: text })))] : []),
      ...(report.events.length ? [el("h3", { textContent: "Totals" }), this._rows(this._totals(report))] : []),
      ...(report.events.length ? [el("h3", { textContent: "What was seen" }), ...report.events.map((event) => this._event(event, style))] : []),
      ...(report.doors.length ? [el("h3", { textContent: "Doors" }), doors.length
        ? el("ul", {}, ...doors.map((door) => el("li", {}, el("time", { textContent: this._at(door.ts, style) }), el("span", { textContent: door.text }))))
        : el("p", { textContent: "All doors were locked at every check." })] : []),
      ...(wrong ? [el("h3", { textContent: "False alarms" }), el("p", { textContent: Object.entries(report.false_alarms).map(([camera, count]) => `${camera} ${count}`).join(", ") })] : []),
      // Reports from before version 1.1.0 did not keep this.
      ...(report.status ? [el("h3", { textContent: "Status when this was written" }), this._rows(this._statusRows(report))] : []),
      el("p", { textContent: `Written ${this._at(report.written, { dateStyle: "medium", timeStyle: "short" })}${report.moved ? ` by ${report.moved}.` : report.by_ai ? ", with the summary by AI." : ". No AI answered, so the summary is a simple count."}` }),
      el("button", { className: "red", textContent: "Delete this report", onclick: async (event) => {
        if (event.target.textContent !== "Delete it for good?") { event.target.textContent = "Delete it for good?"; return; }
        await this._hass.callWS({ type: "house_guard/delete_report", report: report.id });
        card.remove();
      } }));
    card.append(el("details", {}, el("summary", {},
      el("small", { textContent: `${report.title} · ${this._at(report.start, { ...day, ...time })} to ${this._at(report.end, sameDay ? time : { ...day, ...time })}` }),
      el("b", { textContent: report.headline })), body));
    return card;
  }

  // ---- history ------------------------------------------------------------

  async _history() {
    const list = el("section");
    let last;
    const load = () => this._hass.callWS({ type: "house_guard/events", ...(last ? { before: last } : {}), ...(this._level ? { level: this._level } : {}) });
    const more = el("button", { className: "more", textContent: "Show more", hidden: true, onclick: () => next() });
    const next = async () => {
      const rows = await this._pages(list, more, 24, load, (event) => this._event(event, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }));
      last = rows.at(-1)?.id ?? last;
    };
    const filters = el("div", { className: "filters" }, ...[["", "All"], ...Object.entries(LEVELS)].map(([level, text]) => {
      const button = el("button", { textContent: text, onclick: () => { this._level = level; this._history(); } });
      button.setAttribute("aria-pressed", level === this._level);
      return button;
    }));
    this._main.replaceChildren(filters, list, more);
    await next();
    if (!list.children.length) list.append(el("p", { textContent: "Nothing here yet. Pictures from the cameras show up during a watch." }));
  }

  // ---- settings -----------------------------------------------------------

  _build() {
    this._forms = [];
    this._notes = [];
    this._main.replaceChildren(this._statusCard(), ...SECTIONS.map((section) => this._section(section)));
  }

  _section(section) {
    const conf = this._settings[section.store || section.key];
    const plain = section.store || section.always;
    const body = el("div", { className: conf.enabled || plain ? "" : "off" });
    const toggle = plain ? null : this._toggle(conf.enabled, (on) => {
      conf.enabled = on;
      body.className = on ? "" : "off";
      this._changed();
    }, section.title);
    if (section.more) body.append(this._cameras(section, conf));
    if (section.item) {
      const list = el("div");
      const draw = () => list.replaceChildren(...conf.items.map((item, index) => el("div", { className: "item" },
        this._form(section.item, item),
        el("button", { className: "red", textContent: "Remove", onclick: () => { conf.items.splice(index, 1); draw(); this._changed(); } }))));
      draw();
      body.append(list, el("button", { className: "add", textContent: section.add, onclick: () => { conf.items.push(copy(section.fresh)); draw(); this._changed(); } }));
    }
    if (section.form) body.append(this._form(section.form, conf));
    if (section.note) {
      const note = el("p");
      const write = () => { note.textContent = section.note(this._hass, conf, this); };
      write();
      this._notes.push(write);
      body.append(note);
    }
    if (section.links) body.append(el("div", { className: "links" }, ...section.links.map(([text, href]) =>
      el("a", { textContent: text, href, target: href.startsWith("http") ? "_blank" : "_top", rel: "noopener" }))));
    return el("section", {}, this._top(section.icon, section.title, toggle), el("p", { textContent: section.text }), body);
  }

  // Every camera with a checkbox. A checked one shows its hint and settings.
  _cameras(section, conf) {
    const row = (item) => {
      const saved = conf.items.includes(item);
      const box = el("input", { type: "checkbox", checked: saved && item.enabled !== false });
      const when = el("small");
      const warning = el("p");
      const open = el("div");
      const draw = () => {
        open.hidden = !box.checked;
        if (!box.checked || open.children.length) return;
        // The other settings are only made when someone opens them.
        const more = el("details", { ontoggle: () => {
          if (more.open && more.children.length === 1) more.append(this._form(section.more, item), ...section.extra(this, item));
        } }, el("summary", { textContent: "Name, sensors and test" }));
        open.append(this._form(section.hint, item), warning, more);
      };
      const write = () => {
        when.textContent = !box.checked ? "" : item.when === "away" ? "Only when nobody is home" : "At night and when nobody is home";
        warning.textContent = item.sensors?.length ? "" : "No motion or person sensor was found. Choose one below, or this camera can't be watched.";
      };
      box.addEventListener("change", () => {
        item.enabled = box.checked;
        if (box.checked && !conf.items.includes(item)) conf.items.push(item);
        // What was saved before keeps its hint, for when it is checked again.
        if (!box.checked && !saved) conf.items.splice(conf.items.indexOf(item), 1);
        draw();
        this._changed();
      });
      draw();
      write();
      this._notes.push(write);
      return el("div", { className: "cam" }, el("label", {}, box, el("span", { textContent: cameraName(this._hass, item) }), when), open);
    };
    const all = allCameras(this._hass, conf.items).sort((a, b) => cameraName(this._hass, a).localeCompare(cameraName(this._hass, b)));
    return el("div", { className: "cams" }, ...(all.length ? all.map(row) : [el("p", { textContent: "Home Assistant has no cameras yet." })]));
  }

  _form(fields, target) {
    const form = document.createElement("ha-form");
    form.hass = this._hass;
    const schema = () => fields.filter((field) => !field[4] || field[4](target))
      .map(([name, , selector]) => ({ name, selector: typeof selector === "function" ? selector(this._hass, this) : selector }));
    form.schema = schema();
    form.computeLabel = (field) => fields.find(([name]) => name === field.name)[1];
    form.computeHelper = (field) => {
      const help = fields.find(([name]) => name === field.name)[3];
      return typeof help === "function" ? help(this._hass) : help;
    };
    form.data = Object.fromEntries(fields.map(([name]) => [name, target[name] ?? undefined]));
    form.addEventListener("value-changed", (event) => {
      event.stopPropagation();
      form.data = event.detail.value;
      for (const [name] of fields) target[name] = event.detail.value[name] ?? null;
      if (fields.some((field) => field[4])) form.schema = schema();
      this._changed();
    });
    this._forms.push(form);
    return form;
  }

  _changed() {
    this._bar.hidden = false;
    this._error.textContent = "";
    for (const write of this._notes) write();
  }

  _undo() {
    this._settings = copy(this._data.settings);
    this._bar.hidden = true;
    this._error.textContent = "";
    if (this._tab === "settings") this._open("settings");
  }

  async _save() {
    for (const section of SECTIONS) {
      if (section.item && this._settings[section.key].items.some((item) => !item[section.main])) {
        this._error.textContent = `${section.title}: fill in the ${section.main} or remove the empty box.`;
        return;
      }
    }
    this._saveButton.disabled = true;
    try {
      await this._hass.callWS({ type: "house_guard/save", settings: clean(this._settings) });
      this._undo();
    } catch (err) {
      this._error.textContent = err.message || "Could not save.";
    } finally {
      this._saveButton.disabled = false;
    }
  }

  async _setActive(on) {
    const id = Object.values(this._hass.entities).find((entity) => entity.platform === "house_guard" && entity.entity_id.startsWith("switch."))?.entity_id;
    try {
      await this._hass.callService("switch", on ? "turn_on" : "turn_off", { entity_id: id });
    } catch (err) {
      this._status();
    }
  }
}

if (!customElements.get("house-guard-panel")) customElements.define("house-guard-panel", HouseGuardPanel);
