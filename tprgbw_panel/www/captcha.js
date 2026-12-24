// The captcha in front of the admin area.

import { on, send } from "./link.js";
import { draw } from "./parts.js";
import { element, isOpen, onOpen, show } from "./stage.js";

const [puzzle, target, note, hint, verdict] =
  ["puzzle", "target", "puzzle-note", "hint", "verdict"].map(id => document.getElementById(id));
let hiding;

function say(kind, title, more = "", seconds = 1.8) {
  clearTimeout(hiding);
  verdict.className = kind;
  verdict.replaceChildren(element("b", "", title), more && element("small", "", more));
  verdict.hidden = false;
  hiding = setTimeout(() => { verdict.hidden = true; }, seconds * 1000);
}

const picked = () => [...puzzle.children].flatMap((tile, i) => tile.getAttribute("aria-pressed") === "true" ? [i] : []);
const remember = () => { sessionStorage.picked = JSON.stringify(picked()); };

onOpen("captcha", again => {
  verdict.hidden = true;
  send(again ? "captcha_again" : "captcha_new");
});

on("captcha", message => {
  target.textContent = message.puzzle.title;
  note.textContent = message.puzzle.note;
  hint.hidden = !message.hint;
  hint.textContent = message.hint ?? "";
  const before = message.again ? JSON.parse(sessionStorage.picked ?? "[]") : [];
  puzzle.replaceChildren(...message.puzzle.tiles.map((tile, i) => {
    const button = element("button", "");
    button.innerHTML = draw(tile);
    button.setAttribute("aria-label", `Tile ${i + 1}`);
    button.setAttribute("aria-pressed", before.includes(i));
    button.onclick = () => {
      button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true");
      remember();
    };
    return button;
  }));
  remember();
  if (message.wrong) say("wrong", `Model citizens know their ${message.wrong}`);
  else verdict.hidden = true;
});

on("unlocked", ({ objection }) => {
  if (objection) say("right", "Objection sustained", "Citizen verified.", 2.5);
  else say("right", "Citizen verified");
  setTimeout(() => { if (isOpen("captcha")) show("admin"); }, objection ? 2200 : 1300);
});

document.getElementById("verify").onclick = () => send("captcha_answer", { tiles: picked() });
document.getElementById("new-puzzle").onclick = () => send("captcha_new");
document.getElementById("captcha-back").onclick = () => show("start");
