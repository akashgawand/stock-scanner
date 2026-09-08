const fs = require("fs");
const ts = require("typescript");
const files = [
  "breakout",
  "ema-pullback",
  "ema-crossover",
  "golden-cross",
  "weekly-trendline",
  "rally",
  "swing-confluence",
];
const tag = (n) =>
  ts.isJsxElement(n)
    ? n.openingElement.tagName.getText()
    : ts.isJsxSelfClosingElement(n)
      ? n.tagName.getText()
      : "";
const descendants = (n, predicate) => {
  const out = [];
  function visit(x) {
    if (predicate(x)) out.push(x);
    ts.forEachChild(x, visit);
  }
  visit(n);
  return out;
};
for (const name of files) {
  const path = `components/${name}-table.tsx`,
    source = fs.readFileSync(path, "utf8");
  const ast = ts.createSourceFile(
    path,
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const head = descendants(ast, (n) => tag(n) === "TableHeader")[0];
  const body = descendants(ast, (n) => tag(n) === "TableBody")[0];
  const heads = descendants(head, (n) => tag(n) === "TableHead");
  const row = descendants(body, (n) => tag(n) === "TableRow")[0];
  const cells = descendants(
    row,
    (n) => tag(n) === "TableCell" || tag(n) === "NumberCell",
  );
  const fn = ast.statements.find(
    (n) =>
      ts.isFunctionDeclaration(n) &&
      n.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword),
  );
  const statements = fn.body.statements;
  const removed = new Set([
    "[query, setQuery]",
    "[page, setPage]",
    "deferredQuery",
    "rows",
    "pageCount",
    "currentPage",
    "visibleRows",
  ]);
  const keep = statements.filter(
    (n) =>
      !ts.isReturnStatement(n) &&
      !(
        ts.isVariableStatement(n) &&
        removed.has(n.declarationList.declarations[0].name.getText())
      ),
  );
  const fields = cells.map((c) => c.getText().match(/row\.(\w+)/)?.[1]);
  const expr = (field) => `row.${field}`;
  const columns = heads.map((h, i) => {
    const cell = cells[i];
    let accessor = expr(fields[i]);
    if (fields[i] === "reasons") accessor = 'row.reasons.join("; ")';
    if (fields[i] === "fundamentals")
      accessor =
        'row.fundamentals?.checks.map(fundamentalCheckLabel).join("; ") ?? "Technical only"';
    const opening = ts.isJsxElement(cell) ? cell.openingElement : cell;
    const cls = opening.attributes.properties.find(
      (p) => p.name?.getText() === "className",
    );
    const headerText = h.children.map((n) => n.getText()).join(" ");
    const label =
      "[" +
      h.children
        .filter((n) => !ts.isJsxText(n) || n.getText().trim())
        .map((n) =>
          ts.isJsxExpression(n)
            ? `(${n.expression.getText()})`
            : JSON.stringify(n.getText().trim()),
        )
        .join(",") +
      '].join(" ").replace(/\\s+/g," ").trim()';
    const render =
      tag(cell) === "NumberCell"
        ? cell.getText()
        : `<>${cell.children.map((n) => n.getFullText()).join("")}</>`;
    let column = `{ id: ${JSON.stringify(fields[i])}, header: <>${headerText}</>, label: ${label}, sortValue: (row: Row) => ${accessor}, ${i === 0 ? 'hideable: false, searchValue: (row: Row) => row.symbol + " " + row.instrumentKey,' : ""} cell: (row: Row) => (${render}), ${cls ? "cellClassName: " + cls.initializer.getText().replace(/^\{([\s\S]*)\}$/, "$1") + "," : ""} }`;
    return name === "breakout" && i >= 9
      ? `...(confirmed ? [${column}] : [])`
      : column;
  });
  const before = keep
    .map((n) =>
      n
        .getText()
        .replace(
          "function exportRows()",
          "function exportRows(rows: readonly Row[])",
        ),
    )
    .join("\n");
  const recency =
    name === "weekly-trendline"
      ? `filterRow={(row) => recency === "all" || row.candlesAgo === Number(recency)} filters={<label>Breakout recency<Select aria-label="Breakout recency" value={recency} onChange={(e) => setRecency(e.target.value as BreakoutRecency)}><option value="0">Latest completed candle</option><option value="1">1 candle before latest</option><option value="2">2 candles before latest</option><option value="all">All returned breakouts</option></Select></label>}`
      : "";
  const fnStart = source.slice(0, fn.body.getStart());
  let tail = source
    .slice(fn.end)
    .replace(/<TableCell/g, "<span")
    .replace(/<\/TableCell>/g, "</span>");
  let output =
    fnStart +
    `{\n${before}\ntype Row = (typeof allRows)[number];\nconst columns: EnterpriseColumn<Row>[] = [${columns.join(",\n")}];\nreturn <EnterpriseDataTable rows={allRows} columns={columns} getRowId={(row) => row.instrumentKey + "-" + row.date} label={scan.strategyName + " matches"} searchPlaceholder="Find symbol" onExport={exportRows} itemLabel="signals" emptyTitle="No symbols match this search" emptyDescription="Clear the filters to see every signal in this run." ${recency} />;\n}` +
    tail;
  output = output.replace(
    'import { useDeferredValue, useMemo, useState } from "react";',
    'import { useMemo, useState } from "react";\nimport { EnterpriseDataTable, type EnterpriseColumn } from "@/components/enterprise-data-table";',
  );
  // Raw table components are now owned only by EnterpriseDataTable.
  output = output.replace(
    /import \{[^}]*\} from "@\/components\/ui\/table";\s*/g,
    "",
  );
  fs.writeFileSync(path, output);
  console.log("Migrated", path, columns.length, "columns");
}
