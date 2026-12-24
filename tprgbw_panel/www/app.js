// The start screen: one tile per mode. Also loads all other parts of the page.

import { connect, on, send } from "./link.js";
import { element, onOpen, show } from "./stage.js";
import "./captcha.js";
import "./admin.js";
import "./gag.js";
import "./holding.js";
import "./relax.js";

const NOTES = {
  offline: ["Reconnecting", "Back in a moment."],
  starting: ["Home Assistant is starting", "Modes start as soon as it is ready."],
  update: ["Lamp update running, modes paused", "Your last tap starts afterwards."],
  no_lamps: ["No lamps found", "Modes start as soon as lamps appear."],
  manual: ["Manual control", "Tap a mode to take over."],
};

const tiles = document.getElementById("modes");
const note = document.getElementById("note");
const lamps = document.getElementById("lamps");

let modes = [];
let state = {};
let colours = [];
let online = true;
let tapped = null;  // a mode the app hasn't confirmed yet
let forgetting;

const shownMode = () => tapped ?? state.mode;

function buildTiles() {
  tiles.replaceChildren(...modes.map(mode => {
    const art = element("img", "art");
    art.src = `art/${mode.art}.svg`;
    art.alt = "";
    const tile = element("button", "tile", element("span", "title", mode.title), art, element("span", "squares"));
    tile.dataset.mode = mode.id;
    tile.onclick = () => choose(mode.id);
    return tile;
  }));
}

function choose(id) {
  if (!online) return;
  send("mode", { id });
  tapped = id;
  clearTimeout(forgetting);
  forgetting = setTimeout(() => { tapped = null; draw(); }, 2000);
  draw();
}

function drawSquares(tile, values) {
  const box = tile.querySelector(".squares");
  if (box.children.length !== values.length) box.replaceChildren(...values.map(() => document.createElement("i")));
  const columns = Math.max(10, Math.ceil(values.length / 2));  // two rows at most
  const size = `${(160 - 3 * (columns - 1)) / columns}px`;
  values.forEach((colour, i) => {
    const square = box.children[i];
    square.className = colour ? "" : "dark";
    square.style.cssText = `width: ${size}; height: ${size}; ${colour ? `background: ${colour}` : ""}`;
  });
}

function draw() {
  for (const [i, mode] of modes.entries()) {
    const tile = tiles.children[i], active = mode.id === shownMode();
    tile.classList.toggle("active", active);
    tile.setAttribute("aria-pressed", active);
    drawSquares(tile, active && colours.length ? colours : state.samples?.[mode.id] ?? []);
  }
  const text = NOTES[!online ? "offline" : state.status !== "ok" ? state.status : state.mode];
  note.hidden = !text;
  lamps.hidden = Boolean(text) || state.total === undefined;
  if (text) [note.querySelector("b").textContent, note.querySelector("small").textContent] = text;
  const missing = state.online !== state.total;
  lamps.classList.toggle("missing", missing);
  lamps.replaceChildren(element("b", "", missing ? `${state.online} / ${state.total}` : `${state.total}`),
    state.total === 1 ? " LAMP ONLINE" : " LAMPS ONLINE");
}

on("link", connected => { online = connected; draw(); });
on("session", message => { modes = message.modes; buildTiles(); draw(); });
on("state", message => {
  state = message;
  if (tapped === state.mode) tapped = null;
  draw();
});
on("colours", message => {
  colours = message.colours;
  draw();
  tiles.querySelector(".active")?.classList.toggle("beat");  // the picture hops along with the lamps
});

document.getElementById("admin-button").onclick = () => { if (online) show("captcha"); };
onOpen("start", draw);

connect();
