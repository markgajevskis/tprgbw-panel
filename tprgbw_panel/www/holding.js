// Holding a tile opens the settings of its mode. The admin area can switch that off.

import { closePopup } from "./gag.js";
import { on, send } from "./link.js";
import { editable, settingsControls } from "./settings.js";
import { onPress, onRelease } from "./stage.js";

const HOLD = 600;     // milliseconds; whoever only wants the mode lets go sooner
const STAY = 30_000;  // without a touch, the next visitor finds the tiles again
const sheet = document.getElementById("sheet");
const hint = document.getElementById("hold-hint");
const show = settingsControls(sheet.querySelector(".controls"));

let modes = [];
let settings = null;   // of every mode, null while holding is switched off
let mode;              // the one in the sheet
let finger, waiting;   // what holds a tile now, undefined for a mouse
let opened = false;    // whether this press has opened the sheet
let leaving;

function close() {
  clearTimeout(leaving);
  sheet.hidden = true;
}

function stay() {
  clearTimeout(leaving);
  leaving = setTimeout(close, STAY);
}

function open(tile) {
  if (!tile.classList.contains("active")) tile.click();  // a mouse would only click when it lets go
  closePopup();
  sheet.querySelector("h2").textContent = mode.title;
  show(mode, settings[mode.id]);
  sheet.hidden = false;
  opened = true;
  stay();
}

const fingers = event => Array.from(event.changedTouches ?? [{}], touch => touch.identifier);

onPress(window, event => {
  clearTimeout(waiting);
  opened = false;
  const tile = event.target.closest(".tile"), held = modes.find(m => m.id === tile?.dataset.mode);
  if (!settings || !held || !editable(held)) return;
  [finger] = fingers(event);
  waiting = setTimeout(() => { mode = held; open(tile); }, HOLD);
});
onRelease(window, event => { if (fingers(event).includes(finger)) clearTimeout(waiting); });

// A tap elsewhere closes the sheet, and still does what it is for. Only the click of a mouse that lets go of the
// tile it has just held means nothing.
addEventListener("click", event => {
  if (opened && event.isTrusted) event.stopPropagation();
  else if (!sheet.contains(event.target)) close();
}, true);
onPress(sheet, stay);
onRelease(sheet, stay);

sheet.querySelector(".main").onclick = close;
sheet.querySelector(".reset").onclick = () => send("settings_reset", { mode: mode.id });

on("session", message => { modes = message.modes; });
on("link", connected => { if (!connected) close(); });
on("state", message => {
  settings = message.settings;
  hint.hidden = !settings;
  if (!settings) close();
  else if (!sheet.hidden) show(mode, settings[mode.id]);
});
