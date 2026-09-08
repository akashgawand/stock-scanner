const fs = require("fs"),
  ts = require("typescript");
if (process.argv.includes("--remaining")) {
  remaining();
  process.exit(0);
}
const tag = (n) =>
  ts.isJsxElement(n)
    ? n.openingElement.tagName.getText()
    : ts.isJsxSelfClosingElement(n)
      ? n.tagName.getText()
      : "";
function nodes(n, p) {
  const out = [];
  function walk(x) {
    if (p(x)) out.push(x);
    ts.forEachChild(x, walk);
  }
  walk(n);
  return out;
}
function read(path) {
  const text = fs.readFileSync(path, "utf8");
  return {
    path,
    text,
    ast: ts.createSourceFile(
      path,
      text,
      ts.ScriptTarget.Latest,
      true,
      ts.ScriptKind.TSX,
    ),
  };
}
function apply(file, edits) {
  let text = file.text;
  for (const [start, end, value] of edits.sort((a, b) => b[0] - a[0]))
    text = text.slice(0, start) + value + text.slice(end);
  text = text.replace(
    /import \{[^}]*\} from "@\/components\/ui\/table";\s*/g,
    "",
  );
  text =
    '"use client";\nimport { EnterpriseDataTable, type EnterpriseColumn } from "@/components/enterprise-data-table";\n' +
    text.replace(/^"use client";\s*/, "");
  fs.writeFileSync(file.path, text);
}
function content(n) {
  return "<>" + n.children.map((c) => c.getFullText()).join("") + "</>";
}
function prop(n, name) {
  const attr = n.attributes.properties.find((p) => p.name?.getText() === name);
  return attr?.initializer?.getText().replace(/^\{([\s\S]*)\}$/, "$1");
}
function remaining() {
  // These migrations preserve the detail content while flattening rows for global sorting.
  const fs = require("fs"),
    ts = require("typescript");
  const tag = (n) =>
    ts.isJsxElement(n)
      ? n.openingElement.tagName.getText()
      : ts.isJsxSelfClosingElement(n)
        ? n.tagName.getText()
        : "";
  {
    const f = read("components/diagnostics-table.tsx");
    const fn = f.ast.statements.find(
      (n) => ts.isFunctionDeclaration(n) && n.name?.text === "DiagnosticsTable",
    );
    const groups = fn.body.statements
      .find(
        (n) =>
          ts.isVariableStatement(n) &&
          n.declarationList.declarations[0].name.getText() === "groups",
      )
      .getText();
    const empty = fn.body.statements.find(ts.isIfStatement).getText();
    apply(f, [
      [
        fn.body.getStart(),
        fn.body.end,
        `{
 const [codeFilter,setCodeFilter]=useState("ALL");
 ${groups}
 ${empty}
 const rows=diagnostics.map((entry,index)=>({...entry,id:String(index)}));
 return <div className="space-y-4">
 <div className="grid gap-3 sm:grid-cols-2">{groups.filter(g=>codeFilter==="ALL"||g.code===codeFilter).map(group=>{
 const info=diagnosticInfo(group.code);
 return <section key={group.code}><h3 className="font-semibold">{info.label}</h3><Badge variant={SEVERITY_VARIANT[info.severity]}>{pluralize(group.entries.length,"symbol")}</Badge><p className="text-sm text-muted-foreground">{info.guidance}</p></section>;
 })}</div>
 <EnterpriseDataTable rows={rows} getRowId={row=>row.id} label="Skipped symbols" searchPlaceholder="Search diagnostic columns" itemLabel="diagnostics"
 filterRow={row=>codeFilter==="ALL"||row.code===codeFilter}
 filters={<label>Reason<Select aria-label="Reason" value={codeFilter} onChange={e=>setCodeFilter(e.target.value)}><option value="ALL">All reasons ({diagnostics.length})</option>{groups.map(g=><option key={g.code} value={g.code}>{diagnosticInfo(g.code).label} ({g.entries.length})</option>)}</Select></label>}
 columns={[
 {id:"symbol",header:"Symbol",hideable:false,sortValue:row=>row.symbol,cell:row=><strong>{row.symbol}</strong>},
 {id:"instrumentKey",header:"Instrument key",sortValue:row=>row.instrumentKey,cell:row=>row.instrumentKey ?? "—"},
 {id:"code",header:"Reason",sortValue:row=>row.code,searchValue:row=>row.code+" "+diagnosticInfo(row.code).label,cell:row=>row.code},
 {id:"message",header:"Reported reason",sortValue:row=>row.message,cell:row=>row.message},
 {id:"latestDataDate",header:"Latest data date",sortValue:row=>row.latestDataDate,cell:row=>formatSessionDate(row.latestDataDate)},
 ]} emptyTitle="Nothing matches these filters" emptyDescription="Clear the filters to restore skipped symbols." />
 </div>;
 }`,
      ],
    ]);
  }
  {
    const f = read("components/match-row-details.tsx");
    const table = nodes(f.ast, (n) => tag(n) === "table")[0];
    const rowfn = f.ast.statements.find(
      (n) => ts.isFunctionDeclaration(n) && n.name?.text === "LaneRow",
    );
    const cells = nodes(rowfn, (n) => tag(n) === "th" || tag(n) === "td");
    const labels = [
      "Lane",
      "Distance (%)",
      "Basis (%)",
      "Upper band (%)",
      "Lower band (%)",
      "Position",
    ];
    const vals = [
      "lane.ema",
      "lane.distance",
      "lane.basis",
      "lane.upperBand",
      "lane.lowerBand",
      'lane.outside ? lane.direction : "Inside band"',
    ];
    const cols = cells.map(
      (c, i) =>
        `{id:"lane${i}",header:${JSON.stringify(labels[i])},sortValue:(lane)=>${vals[i]},cell:(lane)=>(${content(c)})}`,
    );
    apply(f, [
      [
        table.getStart(),
        table.end,
        `<EnterpriseDataTable rows={fastLanes} columns={[${cols.join(",")}]} getRowId={lane=>String(lane.ema)} label={"Fast EMA lanes for " + symbol} searchPlaceholder="Search lane values" />`,
      ],
      [rowfn.getStart(), rowfn.end, ""],
    ]);
  }
  {
    const f = read("components/swing-factor-table.tsx");
    const table = nodes(f.ast, (n) => tag(n) === "TableScrollArea")[0];
    const rowfn = f.ast.statements.find(
      (n) => ts.isFunctionDeclaration(n) && n.name?.text === "PillarGroup",
    );
    const row = nodes(rowfn, (n) => tag(n) === "TableRow")[1];
    const cells = row.children.filter((n) => tag(n) === "TableCell");
    const vals = [
      "factor.label",
      "factor.value",
      "factor.available ? factor.points : null",
      "VERDICT_BADGE[factor.verdict].label",
      "factor.note",
    ];
    const labels = ["Factor", "Value", "Points", "Reading", "What it means"];
    const cols = cells.map(
      (c, i) =>
        `{id:"factor${i}",header:${JSON.stringify(labels[i])},sortValue:factor=>${vals[i]},${i === 1 ? "searchValue:factor=>factor.display," : ""}cell:factor=>(${content(c)})}`,
    );
    cols.unshift(
      '{id:"pillar",header:"Pillar",sortValue:factor=>factor.pillarLabel,cell:factor=><div><strong>{factor.pillarLabel}</strong><p className="text-xs text-muted-foreground">{factor.pillarDescription}</p><p>{factor.pillarPoints}</p></div>}',
    );
    apply(f, [
      [
        table.getStart(),
        table.end,
        `<EnterpriseDataTable rows={report.pillars.flatMap(pillar=>pillar.factors.map(factor=>({...factor,pillarLabel:pillar.label,pillarDescription:pillar.description,pillarPoints:pillar.available ? pillar.points.toFixed(1) + " / " + pillar.maxPoints : "—"})))} columns={[${cols.join(",")}]} getRowId={factor=>factor.pillar+"-"+factor.key} label="Factor evidence" searchPlaceholder="Search factor evidence" />`,
      ],
      [rowfn.getStart(), rowfn.end, ""],
    ]);
  }
}
{
  const f = read("components/matches-table.tsx");
  const fn = f.ast.statements.find(
    (n) => ts.isFunctionDeclaration(n) && n.name?.text === "MatchesTable",
  );
  const row = nodes(fn, (n) => tag(n) === "TableBody").flatMap((n) =>
    nodes(n, (x) => tag(x) === "TableRow"),
  )[0];
  const cells = row.children.filter((n) => tag(n) === "TableCell");
  const heads = nodes(fn, (n) => tag(n) === "TableHeader")[0];
  const hs = nodes(
    heads,
    (n) => tag(n) === "TableHead" || tag(n) === "SortableHeader",
  );
  const values = [
    null,
    "row.symbol",
    "row.setup.date",
    "row.setup.bearish",
    "row.setup.fastCount",
    'outsideLanesOf(row.setup).map(l => `EMA ${l.ema}`).join(", ")',
    "row.setup.laneMix",
    "row.setup.stockReturn",
    "row.setup.niftyReturn",
    "row.setup.alpha",
    "row.latestDataDate",
  ];
  const ids = [
    "inspect",
    "symbol",
    "setupDate",
    "bearish",
    "fastCount",
    "outsideLanes",
    "direction",
    "stockReturn",
    "niftyReturn",
    "alpha",
    "latestDataDate",
  ];
  const columns = cells.map((cell, i) => {
    const header =
      tag(hs[i]) === "SortableHeader" ? prop(hs[i], "label") : content(hs[i]);
    const body = content(cell);
    return `{ id: "${ids[i]}", header: ${header}, label: ${
      i === 0
        ? '"Inspect"'
        : i === 1
          ? '"Symbol"'
          : tag(hs[i]) === "SortableHeader"
            ? prop(hs[i], "label")
            : JSON.stringify(
                hs[i].children
                  .map((c) => c.getText())
                  .join(" ")
                  .trim(),
              )
    }, ${values[i] ? `sortValue: (row: MatchRow) => ${values[i]},` : ""} ${i === 1 ? 'hideable: false, searchValue: (row: MatchRow) => row.symbol + " " + row.instrumentKey,' : ""} cell: (row: MatchRow) => { ${body.includes("outside.") ? "const outside = outsideLanesOf(row.setup);" : ""} return (${body}); } }`;
  });
  const drawer = nodes(fn, (n) => tag(n) === "SideDrawer")[0].getText();
  const empty = fn.body.statements.find((n) => ts.isIfStatement(n));
  const body = `{
 const [filters, setFilters] = useState<MatchFilters>(DEFAULT_MATCH_FILTERS);
 const [selectedMatch, setSelectedMatch] = useState<MatchRow | null>(null);
 const allRows = useMemo(() => toMatchRows(scan.matches), [scan.matches]);
 const deferredFilters = useDeferredValue(filters);
 const rows = useMemo(() => prepareMatchRows(scan.matches, deferredFilters, DEFAULT_MATCH_SORT), [scan.matches, deferredFilters]);
 const availableDates = useMemo(() => setupDatesOf(allRows), [allRows]);
 const comparisonBars = scan.settings.comparisonBars;
 const filtersActive = hasActiveFilters(filters);
 const columns: EnterpriseColumn<MatchRow>[] = [${columns.join(",\n")}];
 ${empty.getText()}
 return <section className="space-y-4" aria-label="Scan matches">
 <MatchFilterControls filters={filters} onChange={setFilters} availableDates={availableDates} comparisonBars={comparisonBars}/>
 {filtersActive && <Button variant="ghost" onClick={() => setFilters(DEFAULT_MATCH_FILTERS)}>Clear filters</Button>}
 <EnterpriseDataTable rows={rows} columns={columns} getRowId={(row) => row.key} label="Scan matches" searchPlaceholder="Search match columns" itemLabel="matches" initialSort={{columnId:"alpha",direction:"desc"}}
 onExport={(prepared) => downloadCsv(matchesCsvFilename(scan), buildMatchesCsv(prepared, comparisonBars))}
 emptyTitle="No matches fit these filters" emptyDescription="Widen the filters or clear them to see all matches from this scan." />
 ${drawer}
 </section>;
 }`;
  const obsolete = f.ast.statements.find(
    (n) => ts.isFunctionDeclaration(n) && n.name?.text === "SortableHeader",
  );
  apply(f, [
    [fn.body.getStart(), fn.body.end, body],
    [obsolete.getStart(), obsolete.end, ""],
  ]);
}
{
  const f = read("components/relative-strength-breakout-table.tsx");
  const fn = f.ast.statements.find(
    (n) =>
      ts.isFunctionDeclaration(n) &&
      n.name?.text === "RelativeStrengthBreakoutTable",
  );
  const branch = nodes(
    fn,
    (n) =>
      ts.isJsxExpression(n) && n.getText().startsWith("{visible.length === 0"),
  )[0];
  const declarations = fn.body.statements.filter(ts.isVariableStatement);
  const remove = declarations.filter((n) =>
    ["[query, setQuery]", "visible"].includes(
      n.declarationList.declarations[0].name.getText(),
    ),
  );
  const search = nodes(
    fn,
    (n) => tag(n) === "Label" && n.getText().includes("Find symbol"),
  )[0];
  const fields = [
    ["symbol", "Symbol"],
    ["date", "Signal date"],
    ["rank", "Rank"],
    ["eligibleCount", "Eligible universe"],
    ["relativeStrengthPct", "Relative strength (pp)"],
    ["volumeRatio", "Volume ratio"],
    ["averageDailyTurnover", "Average daily turnover"],
    ["breakoutLevel", "Breakout level"],
    ["maximumEntry", "Maximum entry"],
    ["initialStop", "Initial stop"],
  ];
  const cols = fields.map(
    ([id, label]) =>
      `{id:"${id}",header:"${label}",sortValue:(row)=>row.${id},${id === "symbol" ? 'hideable:false,searchValue:(row)=>row.symbol + " " + row.instrumentKey,' : ""}cell:(row)=>${id === "date" ? "formatSessionDate(row.date)" : id === "symbol" ? "row.symbol" : ["rank", "eligibleCount"].includes(id) ? `row.${id}` : ["relativeStrengthPct", "volumeRatio"].includes(id) ? `formatNumber(row.${id})` : `money(row.${id})`}}`,
  );
  for (const [id, label] of [
    ["entry", "Paper entry"],
    ["target", "2R target"],
    ["activeStop", "Next-session stop"],
  ])
    cols.push(
      `{id:"${id}",header:"${label}",sortValue:(row)=>row.replay.${id},cell:(row)=>row.replay.${id} == null ? "Pending" : money(row.replay.${id})}`,
    );
  cols.push(
    '{id:"status",header:"Paper status",sortValue:(row)=>statuses[row.replay.status],cell:(row)=>statuses[row.replay.status]}',
  );
  cols.push(
    '{id:"plan",header:"Entry, exits and sizing",hideable:false,cellClassName:"min-w-80",cell:(row)=><TradePlan setup={row} capital={numeric(capital)} openRisk={numeric(openRisk)} cost={numeric(cost)}/>}',
  );
  apply(f, [
    [
      branch.getStart(),
      branch.end,
      `<EnterpriseDataTable rows={rows} columns={[${cols.join(",")}]} getRowId={(row)=>row.instrumentKey + "-" + row.date} label="Ranked relative-strength candidates" searchPlaceholder="Find symbol" emptyTitle="No qualifying signals in this scan" />`,
    ],
    ...remove.map((n) => [n.getStart(), n.end, ""]),
    [search.getStart(), search.end, ""],
  ]);
}
{
  const f = read("app/watchlists/watchlists-client.tsx");
  const scroll = nodes(f.ast, (n) => tag(n) === "TableScrollArea")[0];
  const wrapper = scroll.parent; // div also containing pagination
  const cols = [
    ["symbol", "Symbol"],
    ["name", "Name"],
    ["instrumentKey", "Instrument key"],
  ].map(
    ([id, h]) =>
      `{id:"${id}",header:"${h}",sortValue:(row)=>row.${id},cell:(row)=>row.${id}}`,
  );
  const button = nodes(scroll, (n) => tag(n) === "Button")[0]
    .getText()
    .replaceAll("instrument.", "row.");
  cols.push(
    `{id:"remove",header:"Remove",hideable:false,cell:(row)=>(${button})}`,
  );
  const remove = nodes(
    f.ast,
    (n) =>
      ts.isVariableStatement(n) &&
      [
        "[instrumentPage, setInstrumentPage]",
        "currentInstrumentPage",
        "visibleInstruments",
        "instrumentPageCount",
      ].includes(n.declarationList.declarations[0].name.getText()),
  );
  const resets = nodes(
    f.ast,
    (n) =>
      ts.isExpressionStatement(n) &&
      n.getText().startsWith("setInstrumentPage("),
  );
  apply(f, [
    [
      wrapper.getStart(),
      wrapper.end,
      `<EnterpriseDataTable key={detail.id} rows={instruments} columns={[${cols.join(",")}]} getRowId={(row)=>row.instrumentKey} label="Instruments in this watchlist" searchPlaceholder="Search watchlist instruments" itemLabel="instruments" />`,
    ],
    ...remove.map((n) => [n.getStart(), n.end, ""]),
    ...resets.map((n) => [n.getStart(), n.end, ""]),
  ]);
}
