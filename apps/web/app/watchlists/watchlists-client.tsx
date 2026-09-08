"use client";
import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { useEffect, useState, type FormEvent } from "react";

import { ListPlus, Loader2, Plus, Trash2 } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { SymbolPicker } from "@/components/symbol-picker";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import {
  createPresetWatchlist,
  createWatchlist,
  deleteWatchlist,
  listWatchlists,
  updateWatchlistSymbols,
} from "@/lib/api/endpoints";
import type {
  InstrumentOut,
  SymbolResolution,
  WatchlistOut,
  WatchlistPreset,
} from "@/lib/api/types";
import { formatIst, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";
import { dedupeByInstrumentKey, parseSymbolBlob } from "@/lib/symbols";

export function WatchlistsClient() {
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const watchlists = useAsync((signal) => listWatchlists({ signal }), []);

  const [detail, setDetail] = useState<WatchlistOut | null>(null);
  /**
   * Unresolved entries always belong to one watchlist. Storing the owning id
   * alongside them means switching watchlists can never show another list's
   * pending confirmations.
   */
  const [pending, setPending] = useState<{
    watchlistId: number;
    entries: SymbolResolution[];
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [mutationError, setMutationError] = useState<string | null>(null);

  const all = watchlists.data?.watchlists ?? [];
  const active =
    all.find((entry) => entry.id === watchlistId) ?? all[0] ?? null;
  const activeId = active?.id ?? null;

  // Keep the detail pane in step with the selected watchlist.
  useEffect(() => {
    if (!active) {
      setDetail(null);
      setPending(null);
      return;
    }
    setDetail((previous) =>
      previous && previous.id === active.id ? previous : active,
    );
    setPending((previous) =>
      previous && previous.watchlistId === active.id ? previous : null,
    );
    // Reacts to selection changes and to a refreshed list, not to local edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, watchlists.data]);

  const unresolved = pending?.entries ?? [];

  function applyResult(result: WatchlistOut) {
    setDetail(result);
    setPending({ watchlistId: result.id, entries: result.unresolved });
    void watchlists.reload();
  }

  function dropPending(predicate: (entry: SymbolResolution) => boolean) {
    setPending((previous) =>
      previous
        ? { ...previous, entries: previous.entries.filter(predicate) }
        : previous,
    );
  }

  async function mutate(action: () => Promise<void>) {
    setBusy(true);
    setMutationError(null);
    try {
      await action();
    } catch (error) {
      setMutationError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  const instruments = detail?.instruments ?? [];

  async function handleAddInstruments(added: InstrumentOut[]) {
    if (!detail) return;
    const next = dedupeByInstrumentKey([...instruments, ...added]);
    if (next.length === instruments.length) return;

    await mutate(async () => {
      const result = await updateWatchlistSymbols(detail.id, {
        instrumentKeys: next.map((item) => item.instrumentKey),
        symbols: [],
      });
      applyResult(result);
      // Anything the user has now resolved by hand leaves the pending list.
      const addedSymbols = new Set(
        added.map((item) => item.symbol.toUpperCase()),
      );
      dropPending((entry) => !addedSymbols.has(entry.input.toUpperCase()));
    });
  }

  async function handleSubmitSymbols(symbols: string[]) {
    if (!detail) return;
    await mutate(async () => {
      const result = await updateWatchlistSymbols(detail.id, {
        instrumentKeys: instruments.map((item) => item.instrumentKey),
        symbols,
      });
      applyResult(result);
    });
  }

  async function handleRemoveInstrument(instrumentKey: string) {
    if (!detail) return;
    await mutate(async () => {
      const result = await updateWatchlistSymbols(detail.id, {
        instrumentKeys: instruments
          .filter((item) => item.instrumentKey !== instrumentKey)
          .map((item) => item.instrumentKey),
        symbols: [],
      });
      applyResult(result);
    });
  }

  async function handleDeleteWatchlist(id: number) {
    await mutate(async () => {
      await deleteWatchlist(id);
      if (watchlistId === id) setWatchlistId(null);
      setDetail(null);
      setPending(null);
      await watchlists.reload();
    });
  }

  async function handleCreate(name: string, symbols: string[]) {
    await mutate(async () => {
      const created = await createWatchlist({ name, symbols });
      setWatchlistId(created.id);
      applyResult(created);
    });
  }

  async function handleCreatePreset(preset: WatchlistPreset) {
    await mutate(async () => {
      const created = await createPresetWatchlist(preset);
      setWatchlistId(created.id);
      applyResult(created);
    });
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Universe manager"
        description="Build and maintain the exact NSE instrument sets used by syncs, manual scans and automation."
        actions={<CreateWatchlistDialog onCreate={handleCreate} busy={busy} />}
      />

      {mutationError ? (
        <ErrorState title="That change did not save" message={mutationError} />
      ) : null}

      <div className="grid items-start gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <Card className="lg:sticky lg:top-20">
          <CardHeader className="border-b border-border/70 p-4">
            <CardTitle>Saved universes</CardTitle>
            <CardDescription>
              {hydrated && all.length > 0
                ? `${pluralize(all.length, "universe")} saved.`
                : "Select one to edit its instruments."}
            </CardDescription>
          </CardHeader>
          <div className="border-b border-border/70 bg-muted/25 p-3">
            <p className="mb-2 text-xs font-medium text-muted-foreground">
              Quick create from index
            </p>
            <div className="grid grid-cols-2 gap-2">
              <PresetWatchlistButton
                preset="nifty500"
                label="Nifty 500"
                onCreate={handleCreatePreset}
                busy={busy}
              />
              <PresetWatchlistButton
                preset="nifty100"
                label="Nifty 100"
                onCreate={handleCreatePreset}
                busy={busy}
              />
              <PresetWatchlistButton
                preset="nse2000"
                label="NSE 2000"
                onCreate={handleCreatePreset}
                busy={busy}
              />
              <PresetWatchlistButton
                preset="nse5000"
                label="NSE 5000"
                onCreate={handleCreatePreset}
                busy={busy}
              />
            </div>
          </div>
          <CardContent className="p-2">
            {watchlists.loading ? (
              <SkeletonBlock
                className="p-2"
                lines={4}
                label="Loading watchlists"
              />
            ) : watchlists.error ? (
              <ErrorState
                message={watchlists.error}
                onRetry={() => void watchlists.reload()}
              />
            ) : all.length === 0 ? (
              <EmptyState
                className="m-2 min-h-32"
                title="No universes yet"
                description="Create a universe, then add the NSE instruments you want to scan."
                action={
                  <CreateWatchlistDialog onCreate={handleCreate} busy={busy} />
                }
              />
            ) : (
              <ul className="space-y-1">
                {all.map((entry) => {
                  const isActive = active?.id === entry.id;
                  return (
                    <li key={entry.id} className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => {
                          setWatchlistId(entry.id);
                        }}
                        aria-current={isActive ? "true" : undefined}
                        className={`min-h-11 flex-1 rounded-md border-l-2 px-3 py-1.5 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ${
                          isActive
                            ? "border-l-primary bg-secondary font-semibold text-secondary-foreground"
                            : "border-l-transparent hover:bg-muted"
                        }`}
                      >
                        <span className="block">{entry.name}</span>
                        <span className="block text-xs font-normal text-muted-foreground">
                          {pluralize(entry.instrumentCount, "instrument")}
                        </span>
                      </button>
                      <DeleteWatchlistDialog
                        watchlist={entry}
                        onConfirm={() => handleDeleteWatchlist(entry.id)}
                        busy={busy}
                      />
                    </li>
                  );
                })}
              </ul>
            )}
          </CardContent>
        </Card>

        <div className="min-w-0 space-y-4">
          {detail ? (
            <>
              <Card>
                <CardHeader className="border-b border-border/70 p-4 sm:p-5">
                  <CardTitle className="text-base">Add instruments</CardTitle>
                  <CardDescription>
                    Search the instrument master or paste several symbols
                    without leaving this universe.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-4 sm:p-5">
                  <SymbolPicker
                    selected={instruments}
                    unresolved={unresolved}
                    onAddInstruments={handleAddInstruments}
                    onSubmitSymbols={handleSubmitSymbols}
                    onDismissUnresolved={(input) =>
                      dropPending((entry) => entry.input !== input)
                    }
                    busy={busy}
                  />
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="border-b border-border/70 p-4 sm:p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <CardTitle>{detail.name}</CardTitle>
                    <span className="tabular text-xs font-medium text-muted-foreground">
                      {instruments.length} total
                    </span>
                  </div>
                  <CardDescription>
                    {pluralize(instruments.length, "instrument")} · created{" "}
                    {formatIst(detail.createdAt)} · updated{" "}
                    {formatIst(detail.updatedAt)}
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-0">
                  {instruments.length === 0 ? (
                    <EmptyState
                      className="m-4 min-h-36 sm:m-5"
                      title="This universe is empty"
                      description="Use the instrument controls directly above to add the first symbol."
                    />
                  ) : (
                    <EnterpriseDataTable
                      key={detail.id}
                      rows={instruments}
                      columns={[
                        {
                          id: "symbol",
                          header: "Symbol",
                          sortValue: (row) => row.symbol,
                          cell: (row) => row.symbol,
                        },
                        {
                          id: "name",
                          header: "Name",
                          sortValue: (row) => row.name,
                          cell: (row) => row.name,
                        },
                        {
                          id: "instrumentKey",
                          header: "Instrument key",
                          sortValue: (row) => row.instrumentKey,
                          cell: (row) => row.instrumentKey,
                        },
                        {
                          id: "remove",
                          header: "Remove",
                          hideable: false,
                          cell: (row) => (
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={busy}
                              onClick={() =>
                                void handleRemoveInstrument(row.instrumentKey)
                              }
                            >
                              <Trash2 aria-hidden="true" />
                              <span className="sr-only">
                                Remove {row.symbol} from {detail.name}
                              </span>
                            </Button>
                          ),
                        },
                      ]}
                      getRowId={(row) => row.instrumentKey}
                      label="Instruments in this watchlist"
                      searchPlaceholder="Search watchlist instruments"
                      itemLabel="instruments"
                    />
                  )}
                </CardContent>
              </Card>
            </>
          ) : watchlists.loading ? (
            <Card>
              <CardContent className="pt-6">
                <SkeletonBlock lines={6} label="Loading watchlist detail" />
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardContent className="pt-6">
                <EmptyState
                  icon={<ListPlus className="size-8" />}
                  title="No universe selected"
                  description="Create a universe or select one to manage its instruments."
                />
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function PresetWatchlistButton({
  preset,
  label,
  onCreate,
  busy,
}: {
  preset: WatchlistPreset;
  label: string;
  onCreate: (preset: WatchlistPreset) => Promise<void>;
  busy: boolean;
}) {
  return (
    <Button
      variant="outline"
      size="sm"
      className="w-full px-2"
      disabled={busy}
      onClick={() => void onCreate(preset)}
    >
      {busy ? (
        <Loader2 aria-hidden="true" className="animate-spin" />
      ) : (
        <ListPlus aria-hidden="true" />
      )}
      {label}
    </Button>
  );
}

function CreateWatchlistDialog({
  onCreate,
  busy,
}: {
  onCreate: (name: string, symbols: string[]) => Promise<void>;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [blob, setBlob] = useState("");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    await onCreate(trimmed, parseSymbolBlob(blob).symbols);
    setName("");
    setBlob("");
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus aria-hidden="true" />
          New universe
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={handleSubmit} className="space-y-4">
          <DialogHeader>
            <DialogTitle>Create a universe</DialogTitle>
            <DialogDescription>
              Name it, and optionally seed it with symbols. Symbols are resolved
              on the server; anything ambiguous is listed for you to confirm.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-1.5">
            <Label htmlFor="new-watchlist-name">Name</Label>
            <Input
              id="new-watchlist-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={120}
              required
              autoComplete="off"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="new-watchlist-symbols">Symbols (optional)</Label>
            <Textarea
              id="new-watchlist-symbols"
              value={blob}
              onChange={(event) => setBlob(event.target.value)}
              placeholder={"RELIANCE, TCS\nINFY"}
              spellCheck={false}
            />
          </div>

          <DialogFooter>
            <DialogClose asChild>
              <Button variant="outline" type="button">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" disabled={busy || name.trim() === ""}>
              {busy ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : null}
              Create universe
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DeleteWatchlistDialog({
  watchlist,
  onConfirm,
  busy,
}: {
  watchlist: WatchlistOut;
  onConfirm: () => Promise<void>;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon" disabled={busy}>
          <Trash2 aria-hidden="true" />
          <span className="sr-only">Delete watchlist {watchlist.name}</span>
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete “{watchlist.name}”?</DialogTitle>
          <DialogDescription>
            This removes the watchlist and its{" "}
            {pluralize(watchlist.instrumentCount, "instrument")}. Stored candles
            and past scans are not deleted. This cannot be undone.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={async () => {
              await onConfirm();
              setOpen(false);
            }}
          >
            Delete watchlist
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
