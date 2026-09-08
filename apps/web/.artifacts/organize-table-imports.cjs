const fs = require("fs"),
  ts = require("typescript"),
  path = require("path");
const files = [
  ...[
    "breakout",
    "ema-pullback",
    "ema-crossover",
    "golden-cross",
    "weekly-trendline",
    "rally",
    "swing-confluence",
    "matches",
    "relative-strength-breakout",
    "diagnostics",
    "swing-factor",
  ].map((n) => `components/${n}-table.tsx`),
  "components/match-row-details.tsx",
  "app/watchlists/watchlists-client.tsx",
].map((f) => path.resolve(f));
const options = {
  jsx: ts.JsxEmit.Preserve,
  target: ts.ScriptTarget.ESNext,
  module: ts.ModuleKind.ESNext,
};
const host = {
  getScriptFileNames: () => files,
  getScriptVersion: () => "0",
  getScriptSnapshot: (f) =>
    ts.sys.fileExists(f)
      ? ts.ScriptSnapshot.fromString(ts.sys.readFile(f))
      : undefined,
  getCurrentDirectory: () => process.cwd(),
  getCompilationSettings: () => options,
  getDefaultLibFileName: ts.getDefaultLibFilePath,
  fileExists: ts.sys.fileExists,
  readFile: ts.sys.readFile,
  readDirectory: ts.sys.readDirectory,
};
const service = ts.createLanguageService(host);
for (const file of files) {
  const changes = service.organizeImports(
    { type: "file", fileName: file },
    {},
    {},
  );
  for (const change of changes) {
    let text = fs.readFileSync(change.fileName, "utf8");
    for (const e of change.textChanges.sort(
      (a, b) => b.span.start - a.span.start,
    )) {
      text =
        text.slice(0, e.span.start) +
        e.newText +
        text.slice(e.span.start + e.span.length);
    }
    fs.writeFileSync(change.fileName, text);
  }
}
