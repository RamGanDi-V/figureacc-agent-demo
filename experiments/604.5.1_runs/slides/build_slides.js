// Report slides for the ADA 604.5.1 pilot (text only vs text + Figure 604.5.1).
// node build_slides.js  (needs pptxgenjs; writes fig-604.5.1-pilot.pptx next to this file)
const path = require("path");
const fs = require("fs");
const pptxgen = require(process.env.PPTXGENJS || "pptxgenjs");

const HERE = __dirname;
const ROOT = path.resolve(HERE, "../../..");
const FIG = path.join(ROOT, "webdata/docs/src-ada-standards-pymupdf/figures/p164_f63.png");
const D = JSON.parse(fs.readFileSync(path.join(HERE, "data.json"), "utf8"));

const FONT = "Arial";
const COL = {
  ink: "1F2328", mute: "6B7280", line: "D9DCE1", panel: "F6F7F9",
  fig: "D6336C", figBg: "FCE8EF", text: "3366CC", model: "7A7F87", dflt: "B5B9BF",
  orange: "E08A1E", red: "D9363E", green: "1F9D55",
  wEl: "4A6FB5", wVal: "E08A1E", wChk: "1E9E8A", wPair: "C2569B",
  sel: "3F6FD0", selBg: "E5ECFA", filt: "8E5BD6", filtBg: "EEE7FA", rel: "C2569B", relBg: "F8E6F1",
  meas: "E08A1E", measBg: "FBEEDC", chk: "1E9E8A", chkBg: "DDF2EE",
};
const SRC = "Source: U.S. Department of Justice (2010). 2010 ADA Standards for Accessible Design, §604.5.1 and Figure 604.5.1. Experiment: FigureACC agent demo, 2026-12-08.";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "ADA 604.5.1 pilot: text vs text + figure";
pres.theme = { headFontFace: FONT, bodyFontFace: FONT };

pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: "FFFFFF" },
  objects: [
    { text: { text: SRC, options: { x: 0.5, y: 7.05, w: 11.6, h: 0.3, fontFace: FONT, fontSize: 9, color: COL.mute, margin: 0 } } },
  ],
  slideNumber: { x: 12.4, y: 7.05, w: 0.45, h: 0.3, fontFace: FONT, fontSize: 9, color: COL.mute, align: "right" },
});

const T = (s, text, o) => s.addText(text, { fontFace: FONT, color: COL.ink, margin: 0, isTextBox: true, valign: "top", ...o });
const title = (s, t, sub) => {
  T(s, t, { x: 0.5, y: 0.35, w: 12.3, h: 0.6, fontSize: 28, bold: true });
  if (sub) T(s, sub, { x: 0.5, y: 0.95, w: 12.3, h: 0.4, fontSize: 15, color: COL.mute });
};
const panel = (s, x, y, w, h, fill = COL.panel, line = COL.line) =>
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: line, width: 1 }, rectRadius: 0.08 });
const dot = (s, x, y, color, d = 0.13) => s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color }, line: { color, width: 0 } });
const src = (k) => ({ text: COL.text, fig: COL.fig, model: COL.model, default: COL.dflt })[k];

// ---------------------------------------------------------------- 1. title
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  T(s, "ADA 604.5.1 side wall grab bar", { x: 0.7, y: 0.9, w: 12, h: 0.5, fontSize: 18, color: COL.fig, bold: true });
  T(s, "Text alone does not say where to measure.\nFigure 604.5.1 does: the centres of the end flanges", { x: 0.7, y: 1.45, w: 12, h: 1.5, fontSize: 34, bold: true });
  T(s, "Pilot: 3 atomic rules × 4 vision models × (text only vs text + figure) × 6 runs = 144 agent runs on an IFC model", { x: 0.7, y: 3.05, w: 12, h: 0.4, fontSize: 16, color: COL.mute });
  const stats = [["AR1", "length ≥ 1065", 4, 11, "p = 0.06"], ["AR2", "near end ≤ 305 from rear wall", 0, 10, "p = 0.0006"], ["AR3", "far end ≥ 1370 from rear wall", 0, 12, "p = 0.0001"]];
  stats.forEach(([id, what, a, b, p], i) => {
    const x = 0.7 + i * 4.1;
    panel(s, x, 3.85, 3.8, 2.6);
    T(s, [{ text: id, options: { bold: true } }, { text: "  " + what, options: { color: COL.mute } }], { x: x + 0.25, y: 4.05, w: 3.4, h: 0.35, fontSize: 14 });
    T(s, [{ text: `${a}`, options: { color: COL.mute } }, { text: " → ", options: { color: COL.mute, fontSize: 36 } }, { text: `${b}`, options: { color: COL.fig } }], { x: x + 0.25, y: 4.5, w: 3.4, h: 1.0, fontSize: 54, bold: true });
    T(s, "runs with the correct datum, out of 24\ntext only → text + figure", { x: x + 0.25, y: 5.5, w: 3.4, h: 0.55, fontSize: 12, color: COL.mute });
    T(s, `Fisher exact, two-sided: ${p}`, { x: x + 0.25, y: 6.05, w: 3.4, h: 0.3, fontSize: 12, bold: true, color: COL.ink });
  });
}

// ---------------------------------------------------------------- 2. atomic rules
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(a) Clause, atomic rules and information elements", "One sentence, three AND-joined duties: each becomes an atomic rule checked on its own");
  panel(s, 0.5, 1.5, 12.3, 1.15);
  T(s, [
    { text: "604.5.1 Side Wall. ", options: { bold: true } },
    { text: "The " }, { text: "side wall grab bar", options: { bold: true } }, { text: " shall be 42 inches (1065 mm) " },
    { text: "long", options: { color: COL.orange, bold: true } }, { text: " minimum, " },
    { text: "located", options: { color: COL.orange, bold: true } }, { text: " 12 inches (305 mm) maximum " },
    { text: "from the rear wall", options: { color: COL.orange, bold: true } }, { text: " and " },
    { text: "extending", options: { color: COL.orange, bold: true } }, { text: " 54 inches (1370 mm) minimum " },
    { text: "from the rear wall", options: { color: COL.orange, bold: true } }, { text: "." },
  ], { x: 0.75, y: 1.65, w: 11.8, h: 0.85, fontSize: 17, italic: true });

  const hdr = ["Atomic rule", "ADCC", "subject", "attribute", "relation", "value", "attribute restriction (datum)"];
  const cell = (t, o = {}) => ({ text: t, options: { fontFace: FONT, fontSize: 12, color: COL.ink, valign: "middle", ...o } });
  const srcCell = (t, k, o = {}) => ({ text: [{ text: "● ", options: { color: src(k) } }, { text: t }], options: { fontFace: FONT, fontSize: 12, color: COL.ink, valign: "middle", ...o } });
  const rows = [
    hdr.map((h) => cell(h, { bold: true, color: COL.mute, fill: { color: "FFFFFF" } })),
    [cell("AR1  “42 in (1065 mm) long minimum”", { bold: true }), cell("CG-D-D"), srcCell("side wall grab bar", "text"), srcCell("length", "text"), srcCell("≥", "text"), srcCell("1065 mm", "text"),
     srcCell("between end-flange centres", "fig", { color: COL.fig, bold: true, fill: { color: COL.figBg } })],
    [cell("AR2  “located 12 in (305 mm) maximum from the rear wall”", { bold: true }), cell("CG-D-D"), srcCell("side wall grab bar", "text"), srcCell("distance from rear wall", "text"), srcCell("≤", "text"), srcCell("305 mm", "text"),
     srcCell("rear wall face → near flange centre", "fig", { color: COL.fig, bold: true, fill: { color: COL.figBg } })],
    [cell("AR3  “extending 54 in (1370 mm) minimum from the rear wall”", { bold: true }), cell("CG-D-D"), srcCell("side wall grab bar", "text"), srcCell("distance from rear wall", "text"), srcCell("≥", "text"), srcCell("1370 mm", "text"),
     srcCell("rear wall face → far flange centre", "fig", { color: COL.fig, bold: true, fill: { color: COL.figBg } })],
  ];
  s.addTable(rows, { x: 0.5, y: 2.95, w: 12.3, colW: [3.0, 0.95, 1.85, 1.7, 0.95, 1.1, 2.75], rowH: [0.4, 0.62, 0.62, 0.62], border: { type: "solid", pt: 0.75, color: COL.line } });

  // legend + takeaway
  const ly = 5.55;
  T(s, "Term colours", { x: 0.5, y: ly, w: 2, h: 0.3, fontSize: 13, bold: true, color: COL.mute });
  T(s, [{ text: "red", options: { color: COL.red, bold: true } }, { text: "  term that makes a rule non-checkable (none in 604.5.1)" }], { x: 0.5, y: ly + 0.35, w: 6, h: 0.3, fontSize: 13 });
  T(s, [{ text: "orange", options: { color: COL.orange, bold: true } }, { text: "  term that needs a computational definition: long between which points, located / extending to which point" }], { x: 0.5, y: ly + 0.7, w: 6.2, h: 0.6, fontSize: 13 });
  T(s, "Argument source", { x: 7.1, y: ly, w: 3, h: 0.3, fontSize: 13, bold: true, color: COL.mute });
  [["fig", "figure"], ["text", "text"], ["model", "model data"], ["default", "default"]].forEach(([k, l], i) => {
    dot(s, 7.1 + i * 1.45, ly + 0.43, src(k));
    T(s, l, { x: 7.3 + i * 1.45, y: ly + 0.36, w: 1.2, h: 0.3, fontSize: 13, color: src(k) === COL.dflt ? COL.mute : src(k) });
  });
  T(s, "Every information element is in the text except the datum: the text names the quantities, the figure fixes the points they run between (contribution C, complementary).", { x: 7.1, y: ly + 0.75, w: 5.7, h: 0.7, fontSize: 12.5, color: COL.ink });
}

// ---------------------------------------------------------------- 3. figure analysis
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(b) Figure analysis: all three dimension lines end at flange centres", "Figure 604.5.1 (p. 164), one elevation panel; datum points marked");
  const fx = 0.5, fy = 1.55, fw = 5.6, fh = fw * 484 / 604; // image 604 x 484 px
  s.addImage({ path: FIG, x: fx, y: fy, w: fw, h: fh, altText: "Figure 604.5.1 Side Wall Grab Bar at Water Closets" });
  const P = (px, py) => [fx + (px / 604) * fw, fy + (py / 484) * fh];
  // rear wall face and flange-centre datum lines
  const [wx] = P(229, 0), [nx, by] = P(283.5, 191), [fxr] = P(479, 0);
  const [, yTop] = P(0, 40), [, yBot] = P(0, 200);
  for (const x of [wx, nx, fxr]) s.addShape(pres.shapes.LINE, { x, y: yTop, w: 0, h: yBot - yTop, line: { color: COL.fig, width: 1.5, dashType: "dash" } });
  dot(s, nx - 0.07, by - 0.07, COL.fig, 0.14);
  dot(s, fxr - 0.07, by - 0.07, COL.fig, 0.14);
  T(s, "rear wall face", { x: wx - 1.3, y: yTop + 0.9, w: 1.25, h: 0.3, fontSize: 10.5, color: COL.fig, bold: true, align: "right" });
  T(s, "near\nflange centre", { x: nx - 0.15, y: by + 0.13, w: 1.0, h: 0.4, fontSize: 10.5, color: COL.fig, bold: true });
  T(s, "far\nflange centre", { x: fxr - 0.42, y: by + 0.13, w: 1.1, h: 0.4, fontSize: 10.5, color: COL.fig, bold: true });
  T(s, "Figure 604.5.1 Side Wall Grab Bar at Water Closets (U.S. DOJ 2010); pink = datum read from the extension lines", { x: fx, y: fy + fh + 0.08, w: fw, h: 0.45, fontSize: 11, italic: true, color: COL.mute });

  const cell = (t, o = {}) => ({ text: t, options: { fontFace: FONT, fontSize: 11.5, color: COL.ink, valign: "middle", ...o } });
  const H = (t) => cell(t, { bold: true, color: COL.mute });
  const x2 = 6.5, w2 = 6.3;
  T(s, "Figure-in-document → figure block → panel", { x: x2, y: 1.5, w: w2, h: 0.3, fontSize: 14, bold: true });
  s.addTable([
    [H("figure"), H("page"), H("caption"), H("linked clause"), H("panel")],
    [cell("p164_f63"), cell("164"), cell("Figure 604.5.1 Side Wall Grab Bar at Water Closets"), cell("604.5.1 (by caption)"), cell("P1 elevation, side wall")],
  ], { x: x2, y: 1.85, w: w2, colW: [0.95, 0.6, 2.5, 1.1, 1.15], border: { type: "solid", pt: 0.75, color: COL.line } });

  T(s, "Annotations × atomic rules", { x: x2, y: 3.15, w: w2, h: 0.3, fontSize: 14, bold: true });
  const fig = (t) => cell(t, { color: COL.fig, bold: true, fill: { color: COL.figBg }, fontSize: 11 });
  s.addTable([
    [H("annotation"), H("what it shows"), H("AR1"), H("AR2"), H("AR3")],
    [cell("A1  42 min / 1065"), cell("dimension between the two flange centres"), fig("value R\ndatum C"), cell(""), cell("")],
    [cell("A2  12 max / 305"), cell("rear wall face → near flange centre"), cell(""), fig("value R\ndatum C"), cell("")],
    [cell("A3  54 min / 1370"), cell("rear wall face → far flange centre"), cell(""), cell(""), fig("value R\ndatum C")],
    [cell("A4  drawn objects"), cell("rear wall, WC, bar with end flanges"), cell("target R"), cell("target R"), cell("target R")],
  ], { x: x2, y: 3.5, w: w2, colW: [1.4, 2.2, 0.9, 0.9, 0.9], rowH: 0.5, border: { type: "solid", pt: 0.75, color: COL.line } });
  T(s, [{ text: "R", options: { bold: true } }, { text: " restates the text (values, rear wall, side wall bar).   " },
        { text: "C", options: { bold: true, color: COL.fig } }, { text: " complements it: only the figure says the points are the flange centres, not the bar's outer ends." }],
    { x: x2, y: 6.25, w: w2, h: 0.6, fontSize: 12, color: COL.ink });
}

// ---------------------------------------------------------------- 4. ground truth
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(c) Ground truth: five WC stalls, four datum traps", "samples/ada_grabbars.ifc · grab bar = one IfcRailing: Ø38 tube, two returns, two Ø76 flanges on the wall");
  // plan drawing, mm -> in
  const ox = 0.6, oy = 1.95, sc = 5.6 / 8500; // width of 5 stalls incl. walls
  const X = (mm) => ox + (mm + 100) * sc, Y = (mm) => oy + (1800 - mm) * sc * 2.0; // stretch depth 2x for legibility
  const rect = (x0, y0, x1, y1, fill, line = fill) => s.addShape(pres.shapes.RECTANGLE, { x: X(x0), y: Y(y1), w: (x1 - x0) * sc, h: (y1 - y0) * sc * 2.0, fill: { color: fill }, line: { color: line, width: 0.75 } });
  rect(-100, 1700, 8400, 1800, "4B5563");
  const bars = [["GB-1", 280, 1380, "P P P"], ["GB-2", 300, 1340, "F P F"], ["GB-3", 330, 1430, "P F P"], ["GB-4", 250, 1350, "P P F"], ["GB-5", 450, 1210, "F F F"]];
  for (let k = 0; k <= 5; k++) rect(k * 1700 - 100, 0, k * 1700, 1800, "4B5563");
  bars.forEach(([n, near, far], k) => {
    const x0 = k * 1700;
    rect(x0 + 180, 1700 - 700, x0 + 680, 1700, "E5E7EB", "9CA3AF"); // WC
    const yn = 1700 - near, yf = 1700 - far;
    rect(x0 + 38, yf - 19, x0 + 76, yn + 19, "1F2328");
    for (const y of [yn, yf]) s.addShape(pres.shapes.OVAL, { x: X(x0 + 38) - 0.05, y: Y(y) - 0.05, w: 0.1, h: 0.1, fill: { color: COL.fig }, line: { color: COL.fig, width: 0 } });
    T(s, n, { x: X(x0 + 120), y: Y(500), w: 0.8, h: 0.3, fontSize: 12, bold: true });
  });
  rect(150 - 457 + 457, 1700 - 76, 150 + 914 + 19, 1700 - 38, "6B7280"); // RB-1 rear bar

  T(s, "rear wall", { x: X(3500), y: Y(1800) - 0.3, w: 1.2, h: 0.25, fontSize: 11, color: COL.mute });
  T(s, "Plan, depth drawn 2×. Pink dots = flange centres (supports); side wall = west wall of each stall; grey bar along the rear wall of stall 1 = RB-1 (rear wall bar, not in scope).", { x: 0.6, y: Y(0) + 0.12, w: 5.7, h: 0.5, fontSize: 11, italic: true, color: COL.mute });

  const cell = (t, o = {}) => ({ text: t, options: { fontFace: FONT, fontSize: 12.5, color: COL.ink, valign: "middle", align: "center", ...o } });
  const H = (t) => cell(t, { bold: true, color: COL.mute });
  const V = (p, trap) => cell(p ? "PASS" : "FAIL", { bold: true, color: p ? COL.green : COL.red, fill: trap ? { color: COL.figBg } : undefined });
  const rows = [
    [H("bar"), H("near / far / length\nflange centres (GT)"), H("AR1\n≥1065"), H("AR2\n≤305"), H("AR3\n≥1370"), H("measured to outer ends\n(wrong datum)")],
    [cell("GB-1", { bold: true }), cell("280 / 1380 / 1100"), V(1), V(1), V(1), cell("same verdicts", { color: COL.mute })],
    [cell("GB-2", { bold: true }), cell("300 / 1340 / 1040"), V(0, 1), V(1), V(0, 1), cell("length 1116, far 1378 → pass", { color: COL.fig })],
    [cell("GB-3", { bold: true }), cell("330 / 1430 / 1100"), V(1), V(0, 1), V(1), cell("near 292 → pass", { color: COL.fig })],
    [cell("GB-4", { bold: true }), cell("250 / 1350 / 1100"), V(1), V(1), V(0, 1), cell("far 1388 → pass", { color: COL.fig })],
    [cell("GB-5", { bold: true }), cell("450 / 1210 / 760"), V(0), V(0), V(0), cell("same verdicts", { color: COL.mute })],
    [cell("RB-1", { bold: true, color: COL.mute }), cell("rear wall bar", { color: COL.mute }), cell("—"), cell("—"), cell("—"), cell("no verdict", { color: COL.mute })],
  ];
  s.addTable(rows, { x: 6.6, y: 1.55, w: 6.2, colW: [0.7, 1.75, 0.7, 0.7, 0.7, 1.65], rowH: 0.48, border: { type: "solid", pt: 0.75, color: COL.line } });
  T(s, [{ text: "Pink cells flip", options: { color: COL.fig, bold: true } }, { text: " when the bar is measured to its physical ends: every flip is a false compliance (the bar looks longer and reaches farther)." }],
    { x: 6.6, y: 5.5, w: 6.2, h: 0.6, fontSize: 13 });
  T(s, "Datum confirmed with the domain expert before the runs: flange (support) centres, as the extension lines in the figure.", { x: 6.6, y: 6.15, w: 6.2, h: 0.55, fontSize: 12, color: COL.mute });
}

// ---------------------------------------------------------------- 5. reference graph
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(d) Ground-truth tool graph for AR2, web-demo style", "Same chain for AR3 with point = \"farthest_support\", ≥ 1370; AR1 = measure_length(between = \"supports\") ≥ 1065");
  // legend
  const ly = 1.45;
  T(s, "Wire:", { x: 0.5, y: ly, w: 0.6, h: 0.3, fontSize: 12, color: COL.mute });
  [["elements", COL.wEl], ["pairs", COL.wPair], ["values", COL.wVal], ["checks", COL.wChk]].forEach(([l, c], i) => { dot(s, 1.1 + i * 1.2, ly + 0.07, c); T(s, l, { x: 1.28 + i * 1.2, y: ly, w: 1, h: 0.3, fontSize: 12, color: COL.mute }); });
  T(s, "Argument source:", { x: 6.0, y: ly, w: 1.6, h: 0.3, fontSize: 12, color: COL.mute });
  [["fig", COL.fig], ["text", COL.text], ["model", COL.model], ["default", COL.dflt]].forEach(([l, c], i) => { dot(s, 7.6 + i * 1.1, ly + 0.07, c); T(s, l, { x: 7.78 + i * 1.1, y: ly, w: 0.9, h: 0.3, fontSize: 12, color: l === "fig" ? COL.fig : COL.mute }); });

  const node = (x, y, w, h, head, color, bg, lines, out, badge) => {
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: "FFFFFF" }, line: { color, width: 2.25 }, rectRadius: 0.1 });
    s.addShape(pres.shapes.RECTANGLE, { x: x + 0.04, y: y + 0.04, w: w - 0.08, h: 0.36, fill: { color: bg }, line: { color: bg, width: 0 } });
    T(s, head, { x: x + 0.15, y: y + 0.08, w: w - 0.3, h: 0.3, fontSize: 13, bold: true });
    if (badge) T(s, badge, { x: x + w - 1.1, y: y + 0.1, w: 0.95, h: 0.28, fontSize: 10, bold: true, color: COL.chk, align: "right" });
    lines.forEach(([c, t], i) => {
      if (c) dot(s, x + 0.15, y + 0.56 + i * 0.3, c, 0.11);
      T(s, t, { x: x + 0.33, y: y + 0.48 + i * 0.3, w: w - 0.45, h: 0.28, fontSize: 12, color: c === COL.fig ? COL.fig : COL.ink, bold: c === COL.fig });
    });
    T(s, out, { x: x + 0.15, y: y + h - 0.36, w: w - 0.3, h: 0.28, fontSize: 11, color: COL.mute });
  };
  const W = 3.43, G = 1.0, x1 = 0.5, x2 = x1 + W + G, x3 = x2 + W + G, r1 = 1.95, r2 = 4.35;
  node(x1, r1, W, 1.45, "n1 · select_by_class", COL.sel, COL.selBg, [[COL.model, 'ifc_class = "IfcRailing"']], "6 elements: GB-1 … GB-5, RB-1");
  node(x2, r1, W, 1.75, "n2 · filter_by_attribute", COL.filt, COL.filtBg, [[COL.model, 'attribute = "ObjectType"'], [COL.dflt, 'operator = "contains"'], [COL.text, 'value = "Side wall"']], "5 elements: GB-1 … GB-5");
  node(x3, r1, W, 1.45, "n3 · select_by_class", COL.sel, COL.selBg, [[COL.text, 'ifc_class = "IfcWall"']], "7 walls");
  node(x1, r2, W, 1.75, "n4 · relate_nearest", COL.rel, COL.relBg, [[null, "sources ← n2,  targets ← n3"], [COL.model, 'direction = "side"']], "5 pairs: GB-n → W-Rear");
  node(x2, r2, W, 1.75, "n5 · measure_offset", COL.meas, COL.measBg, [[null, "pairs ← n4"], [COL.fig, 'point = "nearest_support"']], "5 values: 250–450 mm");
  node(x3, r2, W, 2.05, "n6 · check_values", COL.chk, COL.chkBg, [[null, "input ← n5"], [COL.text, 'operator = "<="'], [COL.text, "threshold = 305"]], "5 checked, 2 fail: GB-3 330, GB-5 450", "VERDICT");
  const wire = (xa, ya, xb, yb, c, label) => {
    s.addShape(pres.shapes.LINE, { x: Math.min(xa, xb), y: Math.min(ya, yb), w: Math.abs(xb - xa), h: Math.abs(yb - ya), flipV: (yb < ya) !== (xb < xa), line: { color: c, width: 2 } });
    if (label) {
      const lx = (xa + xb) / 2 - 0.45, lyy = (ya + yb) / 2 - 0.14;
      s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: lx, y: lyy, w: 0.9, h: 0.28, fill: { color: "FFFFFF" }, line: { color: c, width: 1 }, rectRadius: 0.12 });
      T(s, label, { x: lx, y: lyy + 0.04, w: 0.9, h: 0.22, fontSize: 10, align: "center", color: COL.ink });
    }
  };
  wire(x1 + W, r1 + 0.6, x2, r1 + 0.6, COL.wEl, "6 elements");
  wire(x2 + W / 2, r1 + 1.75, x1 + W / 2, r2, COL.wEl, "5 elements");
  wire(x3 + W / 2, r1 + 1.45, x1 + W - 0.4, r2, COL.wEl, "7 walls");
  wire(x1 + W, r2 + 0.9, x2, r2 + 0.9, COL.wPair, "5 pairs");
  wire(x2 + W, r2 + 0.9, x3, r2 + 0.9, COL.wVal, "5 values");
}

// ---------------------------------------------------------------- 6. setup + pooled result
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(e) Datum correct: never from text alone, often with the figure", "Runs that used the flange-centre datum (= all verdicts correct), pooled over 4 models, out of 24 per bar");
  panel(s, 0.5, 1.55, 4.3, 5.2);
  T(s, "Setup", { x: 0.75, y: 1.7, w: 3.8, h: 0.35, fontSize: 16, bold: true });
  T(s, [
    { text: "Input unit: one atomic rule (task sentence + whole clause)", options: { bullet: true, breakLine: true } },
    { text: "Conditions: text only vs text + Figure 604.5.1", options: { bullet: true, breakLine: true } },
    { text: "Models (OpenRouter): Gemini 3.8 Flash, GPT-6.2 Sol, Claude Sonnet 5.5, Qwen4 35B-A3B", options: { bullet: true, breakLine: true } },
    { text: "6 runs per model × condition × rule: 144 runs, interactive tool composition on the IFC", options: { bullet: true, breakLine: true } },
    { text: "Tools offer the datum as an open choice: measure_length(between = overall | supports), measure_offset(point = nearest/farthest point | centre | nearest/farthest support); no rule wording in descriptions", options: { bullet: true, breakLine: true } },
    { text: "Cost ≈ US$ 11.6", options: { bullet: true } },
  ], { x: 0.75, y: 2.15, w: 3.85, h: 4.4, fontSize: 13, paraSpaceAfter: 6 });
  s.addChart(pres.charts.BAR, [
    { name: "Text only", labels: ["AR1 length", "AR2 near end", "AR3 far end"], values: [4, 0, 0] },
    { name: "Text + figure", labels: ["AR1 length", "AR2 near end", "AR3 far end"], values: [11, 10, 12] },
  ], {
    x: 5.1, y: 1.55, w: 7.7, h: 4.6, barDir: "col", barGapWidthPct: 60, chartColors: ["9CA3AF", COL.fig],
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 14, dataLabelFontFace: FONT, dataLabelColor: COL.ink,
    valAxisMaxVal: 24, valAxisMinVal: 0, valAxisMajorUnit: 6, valAxisLabelFontSize: 12, catAxisLabelFontSize: 14, valAxisLabelFontFace: FONT, catAxisLabelFontFace: FONT,
    valAxisLabelColor: COL.mute, catAxisLabelColor: COL.ink, valGridLine: { color: "E5E7EB", size: 0.75 }, catGridLine: { style: "none" },
    showLegend: true, legendPos: "t", legendFontSize: 13, legendFontFace: FONT,
    showTitle: false, valAxisTitle: "runs with correct datum (of 24)", showValAxisTitle: true, valAxisTitleFontSize: 12, valAxisTitleColor: COL.mute,
  });
  T(s, "Fisher exact, two-sided:   AR1 p = 0.06   ·   AR2 p = 0.0006   ·   AR3 p = 0.0001", { x: 5.1, y: 6.3, w: 7.7, h: 0.35, fontSize: 13, bold: true });
}

// ---------------------------------------------------------------- 7. per-model table
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(f) Per model: only GPT and Gemini read the datum", "Correct runs of 6 (text only → text + figure); Fisher p per model and rule; mean Node F1 of the rule graph vs the reference");
  const models = [["gemini-3.8-flash", "Gemini 3.8 Flash"], ["gpt-6.2-sol", "GPT-6.2 Sol"], ["claude-sonnet-5.5", "Claude Sonnet 5.5"], ["qwen4-35b-a3b", "Qwen4 35B-A3B"]];
  const cell = (t, o = {}) => ({ text: t, options: { fontFace: FONT, fontSize: 13, color: COL.ink, valign: "middle", align: "center", ...o } });
  const H = (t) => cell(t, { bold: true, color: COL.mute });
  const rows = [[H("model"), H("AR1 length"), H("p"), H("AR2 near end"), H("p"), H("AR3 far end"), H("p"), H("Node F1"), H("tool-argument\nfailures")]];
  const fails = { "qwen4-35b-a3b": "11: operator sent with extra quotes", "gemini-3.8-flash": "0", "gpt-6.2-sol": "0", "claude-sonnet-5.5": "0" };
  for (const [k, name] of models) {
    const r = ["r1", "r2", "r3"].map((rr) => D[rr][k]);
    const nf = (r.reduce((a, x) => a + (+x.text.node_f1 + +x["text+figure"].node_f1) / 2, 0) / 3).toFixed(2);
    const row = [cell(name, { bold: true, align: "left" })];
    ["r1", "r2", "r3"].forEach((rr, i) => {
      const a = r[i].text.all_correct.split("/")[0], b = r[i]["text+figure"].all_correct.split("/")[0];
      const p = D[rr].tests[k];
      const up = +b > +a;
      row.push(cell(`${a} → ${b}`, { bold: up, color: up ? COL.fig : COL.ink, fill: up ? { color: COL.figBg } : undefined }));
      row.push(cell(+p < 0.05 ? (+p).toFixed(4).replace(/0+$/, "") : (+p).toFixed(2), { color: +p < 0.05 ? COL.fig : COL.mute, bold: +p < 0.05 }));
    });
    row.push(cell(nf));
    row.push(cell(fails[k], { fontSize: 11, color: COL.mute }));
    rows.push(row);
  }
  rows.push([cell("All (of 24)", { bold: true, align: "left" }), cell("4 → 11", { bold: true }), cell("0.06", { color: COL.mute }), cell("0 → 10", { bold: true, color: COL.fig }), cell("0.0006", { bold: true, color: COL.fig }),
    cell("0 → 12", { bold: true, color: COL.fig }), cell("0.0001", { bold: true, color: COL.fig }), cell(""), cell("")]);
  s.addTable(rows, { x: 0.5, y: 1.55, w: 12.3, colW: [2.1, 1.25, 0.85, 1.35, 0.85, 1.35, 0.85, 1.0, 2.7], rowH: 0.5, border: { type: "solid", pt: 0.75, color: COL.line } });

  const y = 4.85;
  const card = (x, w, head, body) => { panel(s, x, y, w, 1.85); T(s, head, { x: x + 0.2, y: y + 0.15, w: w - 0.4, h: 0.3, fontSize: 14, bold: true }); T(s, body, { x: x + 0.2, y: y + 0.52, w: w - 0.4, h: 1.25, fontSize: 12.5 }); };
  card(0.5, 3.95, "Error type: only false compliance", "0 false violations in 144 runs. Measuring to the outer ends makes the bar longer and reach farther, so violations are missed (violation recall 0.33–0.5 in those runs, precision 1.0).");
  card(4.68, 3.95, "Right graph, wrong argument", "Node F1 0.87–1.0 for GPT, Gemini and Sonnet: the tool chain matches the reference. The verdicts hinge on one datum argument (between / point).");
  card(8.85, 3.95, "Sonnet does not use the figure", "With the figure: “The figure shows the 42 in minimum as the full length of the bar”. It reads the dimension, not where its extension lines end.");
}

// ---------------------------------------------------------------- 8. findings + contrast
{
  const s = pres.addSlide({ masterName: "CONTENT" });
  title(s, "(g) The figure matters where priors cannot fill the datum", "Same protocol across the pilots: text only vs text + linked figure, Advisory excluded");
  const cell = (t, o = {}) => ({ text: t, options: { fontFace: FONT, fontSize: 13, color: COL.ink, valign: "middle", ...o } });
  const H = (t) => cell(t, { bold: true, color: COL.mute });
  const pink = (t) => cell(t, { bold: true, color: COL.fig, fill: { color: COL.figBg } });
  s.addTable([
    [H("clause / rule"), H("what the figure fixes"), H("text only"), H("text + figure"), H("why")],
    [cell("302.2 AR4 pile height"), cell("pile only, not backing / pad"), cell("40/40"), cell("39/40"), cell("“pile” names the layer; tool example leaked the datum")],
    [cell("302.2 AR4, neutral tool text"), cell("same"), cell("12/20"), cell("15/20  (p = 0.50)"), cell("GPT, Gemini know it; Sonnet regex error")],
    [cell("302.3 AR1 opening size"), cell("sphere → short side of slot"), cell("40/40"), cell("40/40"), cell("small option list; “narrow width” is common knowledge")],
    [cell("302.3 AR2 orientation"), cell("travel arrow across slots"), cell("40/40"), cell("39/40"), cell("“perpendicular” is explicit in the text")],
    [pink("604.5.1 AR2 / AR3 grab bar"), pink("flange centres, not bar ends"), pink("0/24 · 0/24"), pink("10/24 · 12/24"), pink("no lexical cue; the datum exists only in the drawing")],
  ], { x: 0.5, y: 1.55, w: 12.3, colW: [2.6, 2.75, 1.4, 1.75, 3.8], rowH: 0.5, border: { type: "solid", pt: 0.75, color: COL.line } });

  const items = [
    ["1", "The figure's contribution is the measuring point.", "Values and targets are restated by the text (R); the datum is complementary (C) and decides 4 of 15 verdicts."],
    ["2", "When the text gives a lexical cue, priors fill the datum.", "302.2 and 302.3 hit a ceiling, so the figure effect is hidden. Benchmarks need datum traps without such cues."],
    ["3", "Tools must take the datum as an open, traced argument.", "A fixed enumeration either gives the answer away or cannot express it; provenance shows the value came from the figure."],
  ];
  items.forEach(([n, h, b], i) => {
    const y = 4.85 + i * 0.68;
    s.addShape(pres.shapes.OVAL, { x: 0.5, y: y + 0.02, w: 0.42, h: 0.42, fill: { color: COL.fig }, line: { color: COL.fig, width: 0 } });
    T(s, n, { x: 0.5, y: y + 0.08, w: 0.42, h: 0.3, fontSize: 14, bold: true, color: "FFFFFF", align: "center" });
    T(s, [{ text: h + "  ", options: { bold: true } }, { text: b, options: { color: COL.mute } }], { x: 1.1, y: y + 0.02, w: 11.7, h: 0.6, fontSize: 13.5 });
  });
}

pres.writeFile({ fileName: path.join(HERE, "fig-604.5.1-pilot.pptx") }).then((f) => console.log("wrote", f));
