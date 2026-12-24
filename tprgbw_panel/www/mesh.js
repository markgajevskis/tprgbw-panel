// Draws how the lamps reach the panel: the Zigbee stick and the cable in the middle, everything else on an ellipse around.

import { shorten, svg } from "./stage.js";

const WIDTH = 570, HEIGHT = 382, BOX = 20, APART = 52;  // half the size of a box in the middle, and of the space between both
const [links, nodes] = document.querySelectorAll("#mesh > g");
const [title, text, key] = ["title", "text", "key"].map(name => document.getElementById(`mesh-${name}`));
const isWire = link => link.a === "cable";
const other = (link, id) => link.a === id ? link.b : link.a;
const count = (number, what) => number ? `${number} ${what}${number > 1 ? "s" : ""}` : "";
const listed = things => [things.slice(0, -1).join(", "), things.at(-1)].filter(Boolean).join(" and ");

let shown = "";
let chosen = null;

function place(all) {
  const middle = all.filter(node => ["stick", "cable"].includes(node.kind)), around = all.filter(node => !middle.includes(node));
  const letters = around.length > 10 ? 8 : 13;  // that fit beside a dot
  const [rx, ry] = [WIDTH / 2 - 24 - letters * 7.3, HEIGHT / 2 - 38];
  const reach = Math.min(32, Math.PI * ry / around.length);  // of a finger, not beyond the middle between two lamps
  const places = new Map(middle.map((node, i) =>
    [node.id, { x: WIDTH / 2, y: HEIGHT / 2 + (2 * i + 1 - middle.length) * APART, box: true, reach: 32, label: node.name, dx: 0, dy: 34, anchor: "middle" }]));
  around.forEach((node, i) => {
    const angle = (i / around.length) * 2 * Math.PI - Math.PI / 2, [cos, sin] = [Math.cos(angle), Math.sin(angle)];
    const beside = Math.abs(cos) > 0.45;
    places.set(node.id, {
      x: WIDTH / 2 + rx * cos, y: HEIGHT / 2 + ry * sin, reach, label: shorten(node.name, letters),
      dx: beside ? Math.sign(cos) * 19 : 0, dy: beside ? 4 : Math.sign(sin) * 24 + 4,
      anchor: beside ? (cos > 0 ? "start" : "end") : "middle",
    });
  });
  return places;
}

/** A straight line, or the flattest bow that keeps away from the boxes in the middle if they have nothing to do with it. */
function path(a, b, places) {
  const boxes = [...places.values()].filter(place => place.box && place !== a && place !== b);
  const [dx, dy] = [b.x - a.x, b.y - a.y], length = Math.hypot(dx, dy);
  const bow = side => [(a.x + b.x) / 2 - dy / length * side, (a.y + b.y) / 2 + dx / length * side];
  const isFree = ([x, y]) => Array.from({ length: 41 }, (_, i) => i / 40).every(t => {
    const at = (from, over, to) => (1 - t) ** 2 * from + 2 * t * (1 - t) * over + t ** 2 * to;
    return boxes.every(box => Math.max(Math.abs(at(a.x, x, b.x) - box.x), Math.abs(at(a.y, y, b.y) - box.y)) > BOX + 8);
  });
  const [x, y] = [0, 50, -50, 100, -100, 150, -150, 200, -200].map(bow).find(isFree) ?? bow(0);
  return `M${a.x} ${a.y}Q${x} ${y} ${b.x} ${b.y}`;
}

/** The steps from the stick to a device, each as its later and its earlier end. */
const steps = ({ way }) => (way ?? []).slice(1).map((id, i) => `${id} ${way[i]}`);

/** What to draw, each with its class: everything the chosen one is connected with and the way to it, or the ways to all. */
function visibleLinks(mesh) {
  const all = new Set(mesh.nodes.flatMap(steps)), known = new Set(mesh.nodes.filter(node => node.stops).flatMap(steps));
  const node = mesh.nodes.find(node => node.id === chosen), isStick = node?.kind === "stick";
  const own = isStick ? known : new Set(node?.stops ? steps(node) : []);
  const isOn = (link, ways) => ways.has(`${link.a} ${link.b}`) || ways.has(`${link.b} ${link.a}`);
  return mesh.links.flatMap(link => {
    if (!node) return isWire(link) || isOn(link, known) ? [[link, ""]] : isOn(link, all) ? [[link, "guess"]] : [];
    const mine = link.a === chosen || link.b === chosen;
    return mine || !isStick && isOn(link, own) ? [[link, isOn(link, own) ? "way" : ""]] : [];
  });
}

export function drawMesh(mesh) {
  if (!mesh.nodes.some(node => node.id === chosen)) chosen = null;
  const now = JSON.stringify([mesh.nodes, mesh.links, chosen]);
  if (now === shown) return;  // don't replace a lamp under somebody's finger
  shown = now;
  const places = place(mesh.nodes), all = mesh.nodes.flatMap(steps);
  links.replaceChildren(...visibleLinks(mesh).map(([link, look]) => {
    // Every line begins at the end that is nearer to the lamp.
    const [from, to] = isWire(link) || all.includes(`${link.b} ${link.a}`) ? [link.b, link.a] : [link.a, link.b];
    return svg("path", {
      d: path(places.get(from), places.get(to), places), "data-ends": `${from} ${to}`,
      class: `link ${isWire(link) ? "wire" : "radio"} ${look}`,
      ...isWire(link) ? {} : { "stroke-width": 1 + link.lqi / 45 },
    });
  }));
  nodes.replaceChildren(...mesh.nodes.map(node => {
    const { x, y, reach, label, dx, dy, anchor, box } = places.get(node.id);
    const group = svg("g", { class: `node ${node.kind} ${node.online ? "" : "offline"} ${node.id === chosen ? "chosen" : ""}` });
    const size = box ? BOX : 13;
    group.append(
      node.kind === "lamp" ? svg("circle", { class: "dot", cx: x, cy: y, r: size })
        : svg("rect", { class: "dot", x: x - size, y: y - size, width: 2 * size, height: 2 * size }),
      svg("text", { x: x + dx, y: y + dy, "text-anchor": anchor }, label),
      svg("circle", { class: "hit", cx: x, cy: y, r: reach }));
    group.onclick = () => {
      chosen = chosen === node.id ? null : node.id;
      drawMesh(mesh);
    };
    return group;
  }));
  explain(mesh);
}

function explain(mesh) {
  const node = mesh.nodes.find(n => n.id === chosen);
  key.hidden = !mesh.nodes.some(n => n.kind === "cable");
  if (!node) {
    title.textContent = "Ways to the lamps";
    text.textContent = ["Lines show how the stick reaches each lamp. The thicker, the better.",
      mesh.nodes.some(({ way, stops }) => way && !stops) && "Faint ones are only likely.",
      "Tap a lamp to see everything it hears."].filter(Boolean).join(" ");
    return;
  }
  const own = mesh.links.filter(link => link.a === chosen || link.b === chosen), wired = own.some(isWire);
  title.textContent = node.name;
  if (node.kind === "cable") text.textContent = `${own.length || "No"} ${own.length === 1 ? "lamp answers" : "lamps answer"} on the cable.`;
  else if (!node.online) text.textContent = "Offline.";
  else if (own.every(isWire)) text.textContent = wired ? "Only on the cable." : "No known connections yet. A scan may help.";
  else text.textContent = [heard(mesh, own), reached(mesh, node), wired ? "Also on the cable." : ""].filter(Boolean).join(" ");
}

function heard(mesh, own) {
  const kinds = own.filter(link => !isWire(link)).map(link => mesh.nodes.find(node => node.id === other(link, chosen)).kind);
  const [sticks, lamps, others] = ["stick", "lamp", "other"].map(kind => kinds.filter(one => one === kind).length);
  return `Hears ${listed([sticks ? "the stick" : "", count(lamps, "lamp"), count(others, "other device")].filter(Boolean))}.`;
}

function reached(mesh, node) {
  if (node.kind === "stick") {
    const direct = mesh.nodes.filter(({ way, stops }) => stops && way.length === 2).length;
    return direct ? `Reaches ${direct} of them directly.` : "";
  }
  if (!node.stops) return "Nobody knows which way leads to it. A scan may help.";
  return `The stick reaches it ${node.stops.length ? `through ${listed(node.stops)}` : "directly"}.`;
}
