// Somebody taps one mode after the other. A cat asks for a break, and covers everything until it is over.

import { closePopup } from "./gag.js";
import { on } from "./link.js";

const STAY = 4400;  // milliseconds, as long as the animations in style.css
const box = document.getElementById("relax");
let leaving;

const COLOURS = { o: "#f28931", y: "#fab93e", p: "#eb5d9d", w: "#dfeed5", d: "#031202" };
// The cat's parts: a name for style.css, the place of the first square, and one letter for the colour of every square.
const PARTS = [
  ["breath", 16, 2, [
    ".....ooooooooo.....",
    "...oo.........oo...",
    "..o.............o..",
    "oo...............oo"]],
  ["body", 2, 3, [
    "...................ooooooooo...........",
    ".................oooyoooyoooyo.........",
    "...............ooooyoooyoooyoooo.......",
    "...............ooooyoooyoooyoooyo......",
    "..............ooooooyoooyoooyoooyo.....",
    "..............oooooooooooooooooooo.....",
    "..............ooooooooooooooooooooo....",
    "..............ooooooooooooooooooooo....",
    "..............ooooooooooooooooooooo....",
    "..............ooooooooooooooooooooo....",
    "..............ooooooooooooooooooooo....",
    "..oooooooooooooooooooooooooooooooooo...",
    ".wwwwooooowwwwooooooooooooooooooooo....",
    ".wwwwwoooowwwwwoooooooooooooooooo......"]],
  ["tail left", 34, 4, [
    ".yy......", ".yyy.....", "..ooo....", "...oo....", "...ooo...", "....oo...", "....oo...", "....oo...", "....oo...",
    "...ooo...", "ooooo....", "ooooo....", "oooo....."]],
  ["tail up", 34, 4, [
    "....yy...", "....yy...", "....oo...", "....oo...", "....oo...", "....oo...", "....oo...", "....oo...", "....oo...",
    "...ooo...", "ooooo....", "ooooo....", "oooo....."]],
  ["tail right", 34, 4, [
    "......yy.", ".....yyy.", "....ooo..", "....oo...", "...ooo...", "...oo....", "...oo....", "...oo....", "...oo....",
    "...oo....", "ooooo....", "ooooo....", "oooo....."]],
  ["head", 1, 0, [
    ".o...........o..",
    ".oo.........oo..",
    ".opo.......opod.",
    ".oppooooooooppod".slice(0, 16),
    ".ooooooooooooood",
    "oooooyoyoyooooo".padEnd(16, "d"),
    "oooooyoyoyooooo".padEnd(16, "d"),
    "ooooooooooooooo".padEnd(16, "d"),
    "ooooooooooooooo".padEnd(16, "d"),
    "ooooooooooooooo".padEnd(16, "d"),
    "oooooowpwoooooo".padEnd(16, "d"),
    "oooowwwdwwwoooo".padEnd(16, "d"),
    ".ooowwdwdwwooo.".padEnd(16, "d"),
    "..ooowwwwwooo..".padEnd(15, "d"),
    "...ddddddddd...."]],
  ["eyes open", 4, 7, ["wd.....wd", "dd.....dd", "dd.....dd"]],
  ["eyes half", 4, 8, ["dd.....dd", "dd.....dd"]],
  ["eyes closed", 3, 8, ["d..d...d..d", ".dd.....dd."]],
];

function part([name, left, top, rows]) {
  const squares = rows.flatMap((row, y) => [...row.matchAll(/([a-z])\1*/g)].map(run =>
    `<rect x="${left + run.index}" y="${top + y}" width="${run[0].length}" height="1" fill="${COLOURS[run[1]]}"/>`));
  return `<g class="${name}">${squares.join("")}</g>`;
}

box.querySelector("svg").innerHTML = PARTS.map(part).join("");

on("relax", () => {
  closePopup();
  box.hidden = false;
  clearTimeout(leaving);
  leaving = setTimeout(() => { box.hidden = true; }, STAY);
});
