// The surroundings of a customer as a picture. Every box says what it is, so no colour has to be learnt.
import { svg, words } from "./dom.js";

const COLUMNS = [
  ["Document"],
  ["Contract", "Opportunity", "Contact", "RiskSignal"],
  ["Customer"],
  ["Case", "Commitment"],
  ["Issue"],
  ["Release"],
];
const GROUP = {
  Customer: "self", Contract: "business", Opportunity: "business", RiskSignal: "worry", Commitment: "worry",
  Case: "product", Issue: "product", Release: "product", Contact: "other", Document: "other",
};
const NAMES = { RiskSignal: "risk", Commitment: "promise", Issue: "issue", Opportunity: "deal" };
const WIDTH = 186;
const HEIGHT = 44;
const GAP_X = 36;
const GAP_Y = 12;
const MARGIN = 13;
const ruler = document.createElement("canvas").getContext("2d");

function fitting(text) {
  ruler.font = `12.5px ${getComputedStyle(document.body).fontFamily}`;
  const fits = (part) => ruler.measureText(part).width <= WIDTH - 2 * MARGIN;
  if (fits(text)) return text;
  let end = text.length;
  while (end > 1 && !fits(`${text.slice(0, end)}…`)) end -= 1;
  return `${text.slice(0, end).trimEnd()}…`;
}

function place(nodes) {
  const columns = COLUMNS.map((labels) => labels.flatMap((label) => nodes.filter((node) => node.label === label)));
  const used = columns.filter((column) => column.length > 0);
  const height = Math.max(...used.map((column) => column.length)) * (HEIGHT + GAP_Y) - GAP_Y;
  const places = new Map();
  used.forEach((column, x) => {
    const top = (height - (column.length * (HEIGHT + GAP_Y) - GAP_Y)) / 2;
    column.forEach((node, y) => places.set(node.id, { x: x * (WIDTH + GAP_X), y: top + y * (HEIGHT + GAP_Y) }));
  });
  return { places, width: used.length * (WIDTH + GAP_X) - GAP_X, height };
}

function line(edge, places) {
  const [a, b] = [places.get(edge.source), places.get(edge.target)].sort((one, other) => one.x - other.x);
  const [x1, y1, x2, y2] = [a.x + WIDTH, a.y + HEIGHT / 2, b.x, b.y + HEIGHT / 2];
  const bend = (x2 - x1) / 2;
  const path = `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
  return svg("path", { d: path, class: "edge" }, svg("title", {}, words(edge.kind.toLowerCase())));
}

function box(node, { x, y }, open) {
  const inner = [
    svg("title", {}, `${node.label}: ${node.title}`),
    svg("rect", { width: WIDTH, height: HEIGHT, rx: 4, class: "box" }),
    svg("rect", { width: 4, height: HEIGHT, class: `mark ${GROUP[node.label]}` }),
    svg("text", { x: MARGIN, y: 17, class: "kind" }, NAMES[node.label] ?? node.label.toLowerCase()),
    svg("text", { x: MARGIN, y: 34 }, fitting(node.title)),
  ];
  const url = open[node.id];
  const content = url ? [svg("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, inner)] : inner;
  return svg("g", { transform: `translate(${x} ${y})` }, content);
}

export function picture({ nodes, edges }, links) {
  const { places, width, height } = place(nodes);
  return svg(
    "svg",
    { viewBox: `-2 -2 ${width + 4} ${height + 4}`, width: width + 4, height: height + 4, role: "img" },
    svg("title", {}, `${nodes.length} records around the customer and how they are connected`),
    edges.map((edge) => line(edge, places)),
    nodes.map((node) => box(node, places.get(node.id), links)),
  );
}
