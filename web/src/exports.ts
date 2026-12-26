import { product as p } from "./product";
import type { View } from "./types";
export function saveFile(
  bits: BlobPart,
  type: string,
  extension: string,
  v: View,
) {
  const url = URL.createObjectURL(new Blob([bits], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download =
    [
      p.name.toLowerCase().replaceAll(" ", "-"),
      v.data.group,
      v.data.rows[0].date,
      v.data.rows.at(-1)!.date,
    ].join("-") +
    "." +
    extension;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export function downloadCsv(v: View) {
  const { data: d, query: q } = v;
  const items = d.rows.map((r) => ({
    group: d.group,
    horizon: d.horizon,
    level: d.level,
    ...(q.amount == null ? {} : { amount: q.amount, carry: q.carry }),
    ...r,
  }));
  const keys = [...new Set(items.flatMap((r) => Object.keys(r)))];
  const cell = (val: unknown) => {
    let s =
      typeof val === "object" && val !== null
        ? JSON.stringify(val)
        : String(val ?? "");
    if (typeof val === "string" && /^[=+@\-\t\r]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"';
  };
  const lines = items.map((r) =>
    keys.map((k) => cell((r as Record<string, unknown>)[k])).join(","),
  );
  saveFile(
    [keys.join(","), ...lines].join("\r\n") + "\r\n",
    "text/csv;charset=utf-8",
    "csv",
    v,
  );
}
