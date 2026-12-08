// Experiment design diagram (one slide): text only vs text + linked figure, per atomic rule.
// node build_design.js  (needs pptxgenjs; writes experiment-design.pptx next to this file)
const path = require("path");
const pptxgen = require(process.env.PPTXGENJS || "pptxgenjs");

const FONT = "Arial";
const C = {
  ink: "1F2328", mute: "6B7280", line: "C9CDD3", panel: "F6F7F9",
  fig: "D6336C", figBg: "FCE8EF", text: "3366CC", textBg: "E8EFFB", model: "7A7F87", dflt: "B5B9BF",
  agent: "5B4BB7", agentBg: "EEEBFA", ifc: "1E9E8A", ifcBg: "DDF2EE", gt: "E08A1E", gtBg: "FBEEDC",
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "FigureACC figure ablation: experiment design";
pres.theme = { headFontFace: FONT, bodyFontFace: FONT };
const s = pres.addSlide();

const T = (text, o) => s.addText(text, { fontFace: FONT, color: C.ink, margin: 0, isTextBox: true, valign: "top", ...o });
const box = (x, y, w, h, fill, line, o = {}) =>
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: line, width: 1.25, ...(o.dash ? { dashType: "dash" } : {}) }, rectRadius: 0.07 });
const arrow = (x1, y1, x2, y2, color = C.mute, o = {}) =>
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001, flipV: y2 < y1,
    line: { color, width: 1.5, endArrowType: "triangle", ...(o.dash ? { dashType: "dash" } : {}) } });
const dot = (x, y, color, d = 0.12) => s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color }, line: { color, width: 0 } });
const head = (x, y, w, t, color) => T(t, { x, y, w, h: 0.3, fontSize: 13, bold: true, color });

T("Experiment design: what does the linked figure add to an atomic rule?", { x: 0.45, y: 0.3, w: 12.4, h: 0.55, fontSize: 26, bold: true });
T("One atomic rule per run · two conditions differ only in the figure · same generic tools, same IFC, same expert ground truth", { x: 0.45, y: 0.85, w: 12.4, h: 0.35, fontSize: 14, color: C.mute });

// ------------------------------------------------------------ column 1: inputs
const y0 = 1.45;
head(0.45, y0, 3.2, "1  Input (per atomic rule)", C.ink);
box(0.45, y0 + 0.35, 3.2, 1.25, C.textBg, C.text);
T([{ text: "Clause text", options: { bold: true, color: C.text } }, { text: "  (Advisory removed)", options: { color: C.mute } },
   { text: "\n+ task sentence = the atomic rule\n  e.g. “located 12 in (305 mm) max\n  from the rear wall”", options: { breakLine: false } }],
  { x: 0.6, y: y0 + 0.45, w: 2.95, h: 1.1, fontSize: 11.5 });
box(0.45, y0 + 1.75, 3.2, 1.05, C.figBg, C.fig, { dash: true });
T([{ text: "Linked figure", options: { bold: true, color: C.fig } }, { text: "  (condition B only)", options: { color: C.mute } },
   { text: "\nfigure image + caption, linked to the\nclause by its caption number" }],
  { x: 0.6, y: y0 + 1.85, w: 2.95, h: 0.9, fontSize: 11.5 });

// conditions
const cy = y0 + 3.0;
box(0.45, cy, 1.55, 0.95, "FFFFFF", C.text);
T([{ text: "A  Text only", options: { bold: true, color: C.text } }, { text: "\ntext + task" }], { x: 0.55, y: cy + 0.12, w: 1.4, h: 0.75, fontSize: 11.5 });
box(2.1, cy, 1.55, 0.95, "FFFFFF", C.fig);
T([{ text: "B  Text + figure", options: { bold: true, color: C.fig } }, { text: "\ntext + task\n+ figure" }], { x: 2.2, y: cy + 0.12, w: 1.4, h: 0.8, fontSize: 11.5 });
T("Only difference between A and B", { x: 0.45, y: cy + 1.02, w: 3.2, h: 0.3, fontSize: 10.5, italic: true, color: C.mute, align: "center" });

// ------------------------------------------------------------ column 2: agent
const ax = 4.15, aw = 4.35;
head(ax, y0, aw, "2  Agent: vision LLM composes a rule graph", C.agent);
box(ax, y0 + 0.35, aw, 3.95, C.agentBg, C.agent);
T("4 models (OpenRouter): Gemini 3.8 Flash, GPT-6.2 Sol,\nClaude Sonnet 5.5, Qwen4 35B-A3B", { x: ax + 0.15, y: y0 + 0.45, w: aw - 0.3, h: 0.45, fontSize: 11, color: C.mute });
const stages = [["Select", "3F6FD0"], ["Filter", "8E5BD6"], ["Relate", "C2569B"], ["Measure", "E08A1E"], ["Construct", "B07D2B"], ["Check", "1E9E8A"]];
stages.forEach(([n, col], i) => {
  const bx = ax + 0.15 + (i % 3) * 1.37, by = y0 + 1.0 + Math.floor(i / 3) * 0.52;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: bx, y: by, w: 1.27, h: 0.4, fill: { color: "FFFFFF" }, line: { color: col, width: 1.5 }, rectRadius: 0.05 });
  T(n, { x: bx, y: by + 0.08, w: 1.27, h: 0.25, fontSize: 11.5, bold: true, color: col, align: "center" });
});
T([{ text: "Interactive: ", options: { bold: true } }, { text: "call a tool on the IFC, read the result, call the next (max 25 steps)" }],
  { x: ax + 0.15, y: y0 + 2.12, w: aw - 0.3, h: 0.45, fontSize: 11 });
T([{ text: "Generic tools: ", options: { bold: true } }, { text: "no clause wording in descriptions; the datum is an open argument, e.g. measure_offset(point = nearest_point | … | farthest_support)" }],
  { x: ax + 0.15, y: y0 + 2.6, w: aw - 0.3, h: 0.65, fontSize: 11 });
T([{ text: "Provenance per argument: ", options: { bold: true } }], { x: ax + 0.15, y: y0 + 3.35, w: aw - 0.3, h: 0.3, fontSize: 11 });
[["figure", C.fig], ["text", C.text], ["model data", C.model], ["default", C.dflt]].forEach(([n, col], i) => {
  dot(ax + 0.2 + i * 1.02, y0 + 3.75, col);
  T(n, { x: ax + 0.37 + i * 1.02, y: y0 + 3.7, w: 0.85, h: 0.25, fontSize: 11, color: col === C.dflt ? C.mute : col });
});

// ------------------------------------------------------------ column 3: execution + GT
const ex = 9.0, ew = 3.9;
head(ex, y0, ew, "3  Execute on an IFC sample", C.ifc);
box(ex, y0 + 0.35, ew, 1.45, C.ifcBg, C.ifc);
T([{ text: "Purpose-built IFC per clause", options: { bold: true } },
   { text: "\nPass and fail cases, plus datum traps: elements whose verdict flips when the rule is read without the figure (e.g. measured to bar ends instead of flange centres)" }],
  { x: ex + 0.15, y: y0 + 0.45, w: ew - 0.3, h: 1.45, fontSize: 11 });
box(ex, y0 + 2.05, ew, 1.05, C.gtBg, C.gt);
T([{ text: "Ground truth", options: { bold: true, color: C.gt } },
   { text: "\nexpert reference graph, datum confirmed with the domain expert before any run, executed on the same IFC" }],
  { x: ex + 0.15, y: y0 + 2.15, w: ew - 0.3, h: 0.9, fontSize: 11 });
T("compare verdicts\nper element", { x: ex + ew / 2 + 0.12, y: y0 + 3.6, w: 1.6, h: 0.55, fontSize: 11, italic: true, color: C.mute, align: "left" });

// arrows
arrow(ex + ew / 2, y0 + 3.15, ex + ew / 2, 5.9, C.gt);
arrow(3.7, y0 + 1.6, ax - 0.05, y0 + 1.6);
arrow(3.7, y0 + 2.3, ax - 0.05, y0 + 2.3, C.fig, { dash: true });
arrow(ax + aw + 0.05, y0 + 1.15, ex - 0.05, y0 + 1.15);
T("rule graph", { x: ax + aw + 0.02, y: y0 + 0.82, w: 0.5, h: 0.3, fontSize: 9.5, color: C.mute, align: "center" });

// ------------------------------------------------------------ bottom: metrics + design
const my = 5.95;
box(6.75, my, 6.15, 1.3, C.panel, C.line);
head(6.9, my + 0.1, 5.9, "4  Metrics (agent vs ground truth)", C.ink);
T([{ text: "Verdicts: ", options: { bold: true } }, { text: "element accuracy, violation P / R / F1, false compliance, false violation, trap correct, all correct\n" },
   { text: "Interpretation: ", options: { bold: true } }, { text: "key (datum) argument and threshold correct; argument source\n" },
   { text: "Graph: ", options: { bold: true } }, { text: "node / edge F1 against the reference graph" }],
  { x: 6.9, y: my + 0.42, w: 5.9, h: 0.85, fontSize: 10.5 });
box(0.45, my, 6.15, 1.3, C.panel, C.line);
head(0.6, my + 0.1, 5.9, "5  Design and test", C.ink);
T([{ text: "Per rule: ", options: { bold: true } }, { text: "4 models × 2 conditions × 6 runs = 48 runs (24 per condition)\n" },
   { text: "Test: ", options: { bold: true } }, { text: "Fisher exact, two-sided, B vs A, per model and pooled\n" },
   { text: "Fairness: ", options: { bold: true } }, { text: "A gets the same tools and full clause text; every result is reported, ceiling effects included" }],
  { x: 0.6, y: my + 0.42, w: 5.9, h: 0.85, fontSize: 10.5 });

pres.writeFile({ fileName: path.join(__dirname, "experiment-design.pptx") }).then((f) => console.log("wrote", f));
