// The 800x480 stage: scales it, switches between its screens, and keeps visitors on it.

import { on, send } from "./link.js";

const IDLE = 120_000;  // without a touch, the next visitor finds the start screen again
const NIGHT = { hour: 5, unused: 600_000, open: 7_200_000 };  // when the page starts afresh: nobody used it for a while
const stage = document.getElementById("stage");
const openers = {};
let idle, reported = -Infinity, touchedAt = 0, linked = false;

/** Call `handler` whenever this screen opens. It gets true if a reload or a break in the connection brings it back. */
export function onOpen(screen, handler) {
  openers[screen] = handler;
}

export const isOpen = screen => sessionStorage.screen === screen;

export function show(screen, again = false) {
  for (const section of stage.children) section.hidden = section.id !== screen;
  sessionStorage.screen = screen;
  openers[screen]?.(again);
}

export function element(tag, className, ...children) {
  const e = document.createElement(tag);
  e.className = className;
  e.append(...children);
  return e;
}

export function svg(tag, attributes, content = "") {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) e.setAttribute(name, value);
  e.textContent = content;
  return e;
}

// The kiosk's browser creates no pointer events for a finger on a button, so this page listens to touches and the mouse.
export function onPress(target, handler) {
  for (const type of ["touchstart", "mousedown"]) target.addEventListener(type, handler, true);
}

export function onRelease(target, handler) {
  for (const type of ["touchend", "touchcancel", "mouseup"]) target.addEventListener(type, handler, true);
}

/** Names differ at the end, so that is the part to keep. */
export const shorten = (name, length) => name.length > length ? `…${name.slice(1 - length).trimStart()}` : name;

function fit() {
  const scale = Math.min(innerWidth / 800, innerHeight / 480);
  const [x, y] = [(innerWidth - 800 * scale) / 2, (innerHeight - 480 * scale) / 2];
  stage.style.transform = scale === 1 && !x && !y ? "" : `translate(${x}px, ${y}px) scale(${scale})`;
}

/** Over days a browser gathers things it doesn't need any more, so the page reloads itself once a night. */
function startAfresh() {
  const now = performance.now();
  if (new Date().getHours() === NIGHT.hour && now > NIGHT.open && now - touchedAt > NIGHT.unused && isOpen("start") && linked) {
    location.reload();
  }
  setTimeout(startAfresh, 60_000);
}

function touched() {
  touchedAt = performance.now();
  clearTimeout(idle);
  idle = setTimeout(() => { if (!isOpen("start")) show("start"); }, IDLE);
  if (performance.now() - reported > 5000) {
    reported = performance.now();
    send("touch");
  }
}

// After a reload or a restart of the app, visitors come back to the screen they were on.
on("session", ({ unlocked }) => {
  const screen = sessionStorage.screen ?? "start";
  if (unlocked) show(screen === "captcha" ? "admin" : screen, true);
  else show(screen === "admin" ? "start" : screen, true);
});
on("locked", () => { if (isOpen("admin")) show("start"); });
on("link", connected => { linked = connected; });

// Nothing on this page may lead out of it.
for (const type of ["contextmenu", "dragstart"]) addEventListener(type, event => event.preventDefault());

const pressable = event => event.target.closest("button:enabled, .node, .channel, #lamp-list li");
const press = target => target.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));

/** Whether a finger on this may want to move the list around it. */
function scrolls(target) {
  const list = target.closest("#targets, #lamp-list, #mode-side");
  return list && list.scrollHeight > list.clientHeight;
}

// The kiosk's browser takes a touch for a click only if it is short, still and alone. People hold longer, slide a
// little and touch with two hands, so everything they can press acts as soon as a finger lands on it.
addEventListener("touchstart", event => {
  const target = pressable(event);
  if (target && !scrolls(target)) {
    event.preventDefault();
    press(target);
  } else if (event.touches.length > 1) {
    event.preventDefault();  // no zooming
  }
}, { passive: false, capture: true });

// Where people scroll, only a lifted finger counts. After half a second on one spot, that browser reports it as the
// right button of a mouse.
addEventListener("auxclick", event => {
  const target = pressable(event);
  if (target && scrolls(target)) press(target);
});

onPress(window, touched);
addEventListener("resize", fit);
fit();
touched();
startAfresh();
