import { PDFDocument, StandardFonts, rgb } from "pdf-lib";
import { product as p } from "./product";
import type { View } from "./types";
import { saveFile } from "./exports";
import { human, pct } from "./types";
const safe = (s: string) =>
  s
    .replace(/[−–—]/g, "-")
    .replaceAll("→", " to ")
    .replaceAll("≥", ">=")
    .replace(/[\u2000-\u200b\u202f]/g, " ")
    .replace(/[^\x20-\xff€]/g, "");
export async function downloadReport(v: View) {
  const doc = await PDFDocument.create(),
    page = doc.addPage([612, 792]);
  const regular = await doc.embedFont(StandardFonts.Helvetica),
    bold = await doc.embedFont(StandardFonts.HelveticaBold);
  const { data: d, row: r, meta: m } = v,
    rows = d.rows,
    s = d.summary;
  const ink = rgb(0.07, 0.12, 0.2),
    soft = rgb(0.29, 0.35, 0.42),
    white = rgb(1, 1, 1),
    pale = rgb(0.94, 0.96, 0.98),
    tint = rgb(...p.color);
  doc.setTitle(p.name + " | " + p.title);
  doc.setAuthor(p.name);
  const rect = (x: number, y: number, w: number, h: number, color = ink) =>
    page.drawRectangle({ x, y: 792 - y - h, width: w, height: h, color });
  function text(
    str: string,
    x: number,
    y: number,
    size = 10,
    heavy = false,
    color = ink,
    max = 537,
  ) {
    const font = heavy ? bold : regular,
      txt = safe(str);
    page.drawText(txt, {
      x,
      y: 792 - y,
      size: Math.min(
        size,
        (size * max) / Math.max(1, font.widthOfTextAtSize(txt, size)),
      ),
      font,
      color,
    });
  }
  function wrap(str: string, y: number, limit: number) {
    let line = "",
      i = 0;
    for (const w of safe(str).split(/\s+/)) {
      if (regular.widthOfTextAtSize(line + " " + w, 10) > 532) {
        text(line, 38, y + i * 14, 10, false, soft);
        line = "";
        if (++i >= limit) return;
      }
      line += (line ? " " : "") + w;
    }
    text(line, 38, y + i * 14, 10, false, soft);
  }
  rect(0, 0, 612, 112);
  rect(0, 0, 612, 5, tint);
  text(p.name.toUpperCase() + "   /   ANALYSIS BRIEF", 38, 31, 10, true, white);
  text(p.title, 38, 64, 24, true, white);
  text(
    human(rows[0].date) +
      "  to  " +
      human(rows.at(-1)!.date) +
      "     /     " +
      (m.groups.find((g) => g.id === d.group)?.label || d.group) +
      "     /     " +
      s.n +
      " scored observations",
    38,
    89,
    11,
    false,
    white,
  );
  text(
    p.levelName +
      "   " +
      p.levelText(d.level) +
      "     /     " +
      d.horizon +
      " " +
      p.stepName +
      (d.horizon === 1 ? "" : "s") +
      (v.query.amount
        ? "     /     " +
          v.query.amount +
          " " +
          d.group +
          "     /     " +
          v.query.carry +
          "% carry"
        : ""),
    38,
    139,
    11,
    true,
  );
  p.kpis(v).forEach((k, i) => {
    const x = 38 + i * 135;
    rect(x, 156, 128, 72, pale);
    text(k.label, x + 9, 173, 9, false, soft, 111);
    text(k.value, x + 9, 196, 15, true, ink, 111);
    text(k.note, x + 9, 216, 8, false, soft, 111);
  });
  text(p.seriesName, 38, 259, 15, true);
  text("Observed", 379, 258, 9, true, ink);
  rect(361, 252, 12, 2, ink);
  text("Forecast", 487, 258, 9, true, soft);
  rect(469, 252, 12, 2, tint);
  const values = rows.flatMap((a) => [a.actual, a.forecast]),
    lo = Math.min(...values),
    hi = Math.max(...values);
  const x = (i: number) => 92 + (i / Math.max(rows.length - 1, 1)) * 477,
    y = (a: number) => 792 - 389 + ((a - lo) / (hi - lo || 1)) * 106;
  for (const t of [lo, (lo + hi) / 2, hi]) {
    rect(90, 792 - y(t), 480, 0.7, pale);
    text(p.value(t), 38, 795 - y(t), 8, false, soft, 48);
  }
  for (const [key, color] of [
    ["actual", ink],
    ["forecast", tint],
  ] as const)
    rows.forEach((a, i) => {
      if (i)
        page.drawLine({
          start: { x: x(i - 1), y: y(rows[i - 1][key]) },
          end: { x: x(i), y: y(a[key]) },
          color,
          thickness: 1.2,
        });
      else page.drawCircle({ x: x(i), y: y(a[key]), size: 2, color });
    });
  text(p.dateText(rows[0].date), 91, 408, 9, false, soft);
  text(p.dateText(rows.at(-1)!.date), 501, 408, 9, false, soft, 68);
  text("Selected observation   /   " + p.dateText(r.date), 38, 443, 15, true);
  const info = [
    ["Observed", p.value(r.actual)],
    ["Forecast", p.value(r.forecast)],
    ["Baseline", p.value(r.baseline)],
    ["80% interval", p.value(r.lower) + " - " + p.value(r.upper)],
    ...p.extra(v),
  ].slice(0, 8);
  info.forEach(([k, t], i) => {
    const x = 38 + (i % 2) * 272,
      y = 468 + Math.floor(i / 2) * 23;
    text(k, x, y, 9, false, soft, 116);
    text(t, x + 121, y, 10, true, ink, 134);
    rect(x, y + 6, 257, 0.7, pale);
  });
  text("Forecast quality", 38, 572, 14, true);
  wrap(
    "Mean absolute error was " +
      p.value(s.mae) +
      " against " +
      p.value(s.baseline_mae) +
      " for " +
      p.baseName +
      ". The central 80% interval covered " +
      pct(s.coverage) +
      " of observed values in this selection.",
    592,
    3,
  );
  text("Interpretation", 38, 645, 14, true);
  wrap(p.sideNote + " " + p.methods[0][1], 665, 4);
  rect(38, 726, 536, 1, pale);
  text("Source  /  " + m.source, 38, 746, 9, true, ink, 456);
  text(m.source_url, 38, 761, 8, false, soft, 482);
  text("1 / 1", 547, 746, 9, false, soft);
  saveFile(new Uint8Array(await doc.save()), "application/pdf", "pdf", v);
}
