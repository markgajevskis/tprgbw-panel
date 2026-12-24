// Draws the captcha tiles: electronic parts, chips, gates and circuits, on a 168x143 canvas.

const PAINT = {
  black: "#101010", brown: "#7b3f10", red: "#e0131b", orange: "#ff7f00", yellow: "#ffe100", green: "#0f9d2f",
  blue: "#1450f0", violet: "#a32be0", grey: "#8b8b8b", white: "#ffffff", gold: "#c79a1b", silver: "#c4c8cc",
};
const LINE = "#dfeed5", GREEN = "#75b54b", DARK = "#031202", METAL = "#b9bec4";

const escape = text => String(text).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
const rect = (x, y, w, h, fill, more = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}" ${more}/>`;
const path = (d, more = "") => `<path d="${d}" fill="none" stroke="${LINE}" stroke-width="3" ${more}/>`;
const dot = (x, y, r = 4, fill = LINE) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}"/>`;
const text = (x, y, size, content, fill = LINE, more = "") =>
  `<text x="${x}" y="${y}" font-size="${size}" fill="${fill}" text-anchor="middle" font-weight="700" ${more}>${escape(content)}</text>`;

/** Several lines, centred around y. The first one is larger. */
function label(x, y, lines, sizes, fill) {
  const height = lines.reduce((sum, _, i) => sum + sizes[i] * 1.2, 0);
  let top = y - height / 2;
  return lines.map((line, i) => {
    top += sizes[i] * 1.2;
    return text(x, top - sizes[i] * 0.3, sizes[i], line, fill);
  }).join("");
}

function resistor({ bands, flipped }) {
  const band = (colour, x, y, height) => rect(x, y, 11, height, PAINT[colour])
    + (["gold", "silver"].includes(colour) ? rect(x + 3, y, 3, height, "#ffffff", 'opacity=".55"') : "");
  const [first, second, third, last] = bands;
  return `<g ${flipped ? 'transform="rotate(180 84 71)"' : ""}>
    ${rect(0, 68, 168, 6, METAL)}
    <path fill="#ecd9ae" d="M32 42h22q8 0 10 7h40q2-7 10-7h22q9 0 9 9v40q0 9-9 9h-22q-8 0-10-7H64q-2 7-10 7H32q-9 0-9-9V51q0-9 9-9z"/>
    ${band(first, 34, 42, 58)}${band(second, 66, 49, 44)}${band(third, 85, 49, 44)}${band(last, 123, 42, 58)}
  </g>`;
}

function smd({ code }) {
  return rect(6, 24, 156, 95, "#1d4a1c") + rect(12, 38, 42, 67, PAINT.gold) + rect(114, 38, 42, 67, PAINT.gold)
    + rect(26, 42, 116, 59, METAL) + rect(42, 42, 84, 59, "#16181c") + text(84, 82, 29, code, "#ffffff");
}

const CAPS = {
  box: lines => rect(54, 100, 4, 40, METAL) + rect(110, 100, 4, 40, METAL) + rect(24, 12, 120, 96, "#fab93e")
    + label(84, 60, lines, [30, 17, 17], DARK),
  disc: lines => path("M66 96 54 140M102 96l12 44", `style="stroke:${METAL}"`) + dot(84, 58, 52, "#999fcd")
    + label(84, 58, lines, [24, 16, 16], DARK),
  can: lines => rect(60, 104, 4, 36, METAL) + rect(104, 104, 4, 30, METAL) + rect(28, 8, 112, 100, "#2f4fa8", 'rx="7"')
    + rect(114, 8, 18, 100, "#c7cde8") + [30, 58, 86].map(y => rect(118, y, 10, 4, DARK)).join("")
    + label(71, 58, lines, [17, 17], "#ffffff"),
  drop: lines => rect(58, 100, 4, 40, METAL) + rect(106, 100, 4, 34, METAL)
    + '<path fill="#f28931" d="M84 6c26 12 44 34 44 58 0 26-20 44-44 44s-44-18-44-44C40 40 58 18 84 6z"/>'
    + label(84, 70, lines, [19, 19], DARK) + text(48, 124, 22, "+"),
};
const cap = ({ style, lines }) => CAPS[style](lines);

function chip({ name, package: type }) {
  const pins = [];
  const [w, h] = type === "dip" ? [128, 66] : [104, 104], [x, y] = [84 - w / 2, 71 - h / 2];
  const along = (count, length) => Array.from({ length: count }, (_, i) => (i + 0.5) * length / count - 4);
  const reach = { dip: 14, qfp: 12, qfn: 3 }[type];
  if (reach) {
    for (const at of along(type === "dip" ? 7 : 8, w)) pins.push(rect(x + at, y - reach, 8, h + 2 * reach, METAL));
    if (type !== "dip") for (const at of along(8, h)) pins.push(rect(x - reach, y + at, w + 2 * reach, 8, METAL));
  } else {
    pins.push(rect(x - 6, y - 6, w + 12, h + 12, "#1d4a1c"));
  }
  const words = name.replace(/^STM32/, "STM32 ").split(" ");
  const size = Math.min(22, (w - 10) / (0.6 * Math.max(...words.map(word => word.length))));
  return pins.join("") + rect(x, y, w, h, "#25292b", `stroke="${METAL}" stroke-width="1.5"`)
    + dot(x + 11, type === "dip" ? y + h - 11 : y + 11, 4, METAL) + label(84, 73, words, words.map(() => size), "#ffffff");
}

const GATES = {
  AND: ["M52 34H82A37 37 0 0 1 82 108H52Z", 119], NAND: ["M52 34H82A37 37 0 0 1 82 108H52Z", 119, "not"],
  OR: ["M48 34H64Q102 36 122 71 102 106 64 108H48Q66 71 48 34Z", 122],
  NOR: ["M48 34H64Q102 36 122 71 102 106 64 108H48Q66 71 48 34Z", 122, "not"],
  XOR: ["M48 34H64Q102 36 122 71 102 106 64 108H48Q66 71 48 34ZM36 34Q54 71 36 108", 122],
};

function gate({ gate: type, inputs }) {
  const [shape, end, not] = GATES[type], out = end + (not ? 14 : 0), start = type.endsWith("OR") ? 54 : 52;
  return path(`M26 53H${start}M26 89H${start}M${out} 71H150`) + path(shape, `style="stroke:${GREEN};stroke-width:5"`)
    + (not ? `<circle cx="${end + 7}" cy="71" r="6.5" fill="${DARK}" stroke="${GREEN}" stroke-width="4"/>` : "")
    + text(14, 61, 24, inputs[0]) + text(14, 97, 24, inputs[1]) + text(158, 79, 22, "?", GREEN);
}

const ip = ({ address }) => path("M54 20H114V74H54ZM68 74V62H76V54H92V62H100V74", `style="stroke:${GREEN};stroke-width:4"`)
  + [66, 75, 84, 93, 102].map(x => rect(x - 2, 24, 4, 12, PAINT.gold)).join("") + text(84, 116, 17.5, address);

function led({ battery, led: anode, resistor: hasResistor, gap, short }) {
  const [plus, minus] = battery === "top" ? [62, 80] : [80, 62];
  const [upper, lower] = plus < minus ? [plus, minus] : [minus, plus];
  const arrow = anode === "top" ? "M113 55H151L132 83ZM113 86H151" : "M113 87H151L132 59ZM113 56H151";
  return path(`M32 ${upper}V22H132V${anode === "top" ? 55 : 56}M132 ${anode === "top" ? 86 : 87}V122H${gap ? 98 : 32}M${gap ? 66 : 32} 122H32V${lower}`)
    + path(`M12 ${plus}H52`) + path(`M22 ${minus}H42`, 'style="stroke-width:7"') + text(12, plus < minus ? 54 : 101, 20, "+")
    + (hasResistor ? rect(52, 13, 42, 18, DARK, `stroke="${LINE}" stroke-width="3"`) : "")
    + (gap ? dot(66, 122) + dot(98, 122) : "")
    + (short ? path("M106 22V122") + dot(106, 22) + dot(106, 122) : "")
    + path(arrow, `style="stroke:${GREEN};fill:${DARK}"`)
    + path("M152 66l10-8M154 78l10-8", `style="stroke:${PAINT.yellow}"`);
}

const DRAWINGS = { resistor, smd, cap, chip, gate, ip, led };

/** The drawing for one tile, as SVG text. */
export const draw = tile => `<svg viewBox="0 0 168 143" aria-hidden="true">${DRAWINGS[tile.kind](tile)}</svg>`;
