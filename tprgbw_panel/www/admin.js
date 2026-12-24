// The admin area behind the captcha: status, mesh, radio, cable, mode settings and manual control.

import { drawCable } from "./cable.js";
import { drawHistory } from "./history.js";
import { drawLamp } from "./lamp.js";
import { on, send } from "./link.js";
import { drawMesh } from "./mesh.js";
import { drawRadio } from "./radio.js";
import { ago, degrees, row, signal, wire } from "./rows.js";
import { editable, settingsControls } from "./settings.js";
import { colourToHue, hueToColour, setSlider, slider } from "./sliders.js";
import { element, onOpen } from "./stage.js";

const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("#admin nav [data-tab]")];
const showSettings = settingsControls(document.querySelector("#tab-modes .controls"));
const SWITCHES = ["holding", "calming"];  // what visitors may do, or get
const PARENTS = { lamp: "status", history: "radio" };  // tabs without a button of their own

let modes = [];           // titles and kinds, from the start screen's data
let running = null;       // the running mode
let data = null;          // the newest admin message
let chosenMode = "rainbow";
let target = "all";       // the lamp that is set by hand, or all of them

function openTab(name) {
  sessionStorage.tab = name;
  for (const tab of tabs) tab.setAttribute("aria-pressed", tab.dataset.tab === (PARENTS[name] ?? name));
  for (const view of document.querySelectorAll("#admin .tab")) view.hidden = view.id !== `tab-${name}`;
  if (name === "mesh") send("mesh_open");
  if (name === "modes") $("mode-side").scrollTop = 0;
  draw();
}

function draw() {
  if (!data || $("admin").hidden) return;
  ({ status: drawStatus, lamp: showLamp, mesh: showMesh, radio: () => drawRadio(data.radio, data.stick_free), history: () => drawHistory(data.radio),
     cable: () => drawCable(data.cable), modes: drawModes, manual: drawManual })[sessionStorage.tab]();
}

// --- status

const lampRow = lamp => row(lamp, 20, [...lamp.online
  ? [lamp.wired ? wire() : signal(lamp.lqi), ["seen", `${ago(lamp.seen)} ago`], ["warmth", degrees(lamp.temperature)]]
  : [["gone", `OFFLINE ${ago(lamp.seen)}`]], ["open", "›"]]);

function drawStatus() {
  const lamps = data.everyone, online = lamps.filter(lamp => lamp.online).length;
  const wired = lamps.filter(lamp => lamp.wired).length;
  $("connected").textContent = `${online} / ${lamps.length}`;
  $("connected").classList.toggle("missing", online < lamps.length);
  $("over").textContent = `${online - wired} over Zigbee${wired ? `\n${wired} by cable` : ""}`;
  $("address").textContent = data.ip ?? "unknown";
  $("hostname").textContent = data.hostname ?? "";
  const rows = Math.max(6, Math.ceil(lamps.length / 2));
  $("lamp-list").style.setProperty("--rows", rows);
  $("lamp-list").style.setProperty("--height", `${Math.max(26, Math.min(42, Math.floor(268 / rows)))}px`);
  // The rows stay and get new content, else a click is lost if it changes before the button of the mouse is up again.
  const list = $("lamp-list"), fresh = lamps.map(lampRow);
  while (list.children.length > fresh.length) list.lastChild.remove();
  while (list.children.length < fresh.length) list.append(element("li", ""));
  for (const [i, li] of [...list.children].entries()) {
    li.className = fresh[i].className;
    li.replaceChildren(...fresh[i].childNodes);
    li.onclick = () => { sessionStorage.lamp = lamps[i].id; openTab("lamp"); };
  }
}

function showLamp() {
  const lamp = data.everyone.find(lamp => lamp.id === sessionStorage.lamp);
  if (lamp) drawLamp(lamp, data.radio.since);
  else openTab("status");  // somebody has removed it
}

// --- mesh

function showMesh() {
  const wait = data.mesh.scan_wait;
  $("scan").disabled = wait > 0 || !data.stick_free;
  $("scan").textContent = wait > 0 ? `Scan (${wait} s)` : "Scan";
  drawMesh(data.mesh);
}

// --- settings of the modes

function drawModes() {
  const list = $("mode-list");
  if (list.children.length !== modes.length) {
    list.replaceChildren(...modes.map(mode => {
      const button = element("button", "", mode.title);
      button.dataset.mode = mode.id;
      button.onclick = () => { chosenMode = mode.id; draw(); };
      return button;
    }));
  }
  for (const button of list.children) button.setAttribute("aria-pressed", button.dataset.mode === chosenMode);
  const mode = modes.find(m => m.id === chosenMode);
  $("mode-title").textContent = mode.title;
  $("mode-text").hidden = editable(mode);
  showSettings(mode, data.modes[chosenMode]);
  $("start-mode").textContent = running === chosenMode ? "Running" : "Start";
  $("start-mode").disabled = running === chosenMode;
  $("reset-mode").hidden = !editable(mode);
  for (const name of SWITCHES) {
    $(`${name}-on`).setAttribute("aria-pressed", data[name]);
    $(`${name}-off`).setAttribute("aria-pressed", !data[name]);
  }
}

for (const name of SWITCHES) {
  $(`${name}-on`).onclick = () => send(name, { on: true });
  $(`${name}-off`).onclick = () => send(name, { on: false });
}
$("start-mode").onclick = () => send("mode", { id: chosenMode });
$("reset-mode").onclick = () => send("settings_reset", { mode: chosenMode });

// --- manual control

function drawManual() {
  const box = $("targets"), wanted = [["all", "All lamps", true], ...data.lamps.map(l => [l.ieee, l.name, l.online])];
  if (box.dataset.shown !== JSON.stringify(wanted)) {  // don't replace a button under somebody's finger
    box.dataset.shown = JSON.stringify(wanted);
    const columns = Math.min(5, Math.max(3, Math.ceil(wanted.length / 5)));
    box.style.setProperty("--columns", columns);
    box.classList.toggle("many", columns > 3);
    box.replaceChildren(...wanted.map(([id, name, online]) => {
      const button = element("button", online ? "" : "offline", element("span", "", name));
      button.dataset.lamp = id;
      button.onclick = () => { target = id; draw(); };
      return button;
    }));
  }
  // A value that somebody is setting right now for a lamp that has left must not go to all others.
  if (!wanted.some(([id]) => id === target) && !document.querySelector("#tab-manual [data-held]")) target = "all";
  for (const button of box.children) button.setAttribute("aria-pressed", button.dataset.lamp === target);
  const lamp = target === "all" ? data.lamps.find(l => l.online) : data.lamps.find(l => l.ieee === target);
  const look = lamp?.look ?? { level: 0, white: 0, colour: "#3CFF14" };
  setSlider($("manual-hue"), colourToHue(look.colour));
  setSlider($("manual-level"), look.level);
  setSlider($("manual-white"), look.white);
  const lit = look.level > 0 || look.white > 0;
  $("switch-on").setAttribute("aria-pressed", lit);
  $("switch-off").setAttribute("aria-pressed", !lit);
}

const control = fields => send("manual", { lamps: target, ...fields });
slider($("manual-hue"), value => control({ colour: hueToColour(value) }));
slider($("manual-level"), value => control({ level: value }));
slider($("manual-white"), value => control({ white: value }));
$("switch-on").onclick = () => control({ on: true });
$("switch-off").onclick = () => control({ on: false });

// ---

for (const tab of tabs) tab.onclick = () => openTab(tab.dataset.tab);
$("lock").onclick = () => send("lock");
$("scan").onclick = () => send("scan");
$("scan-noise").onclick = () => send("noise");
$("lamp-back").onclick = () => openTab("status");
$("open-history").onclick = () => openTab("history");
$("history-back").onclick = () => openTab("radio");
onOpen("admin", () => openTab(sessionStorage.tab ?? "status"));
on("session", message => { modes = message.modes; });
on("state", message => { running = message.mode; draw(); });
on("admin", message => { data = message; draw(); });
on("unlocked", () => { sessionStorage.tab = "status"; target = "all"; });
