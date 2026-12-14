import { useEffect, useMemo, useRef, useState } from "react";
import {
  Api,
  Button,
  Data,
  Dialog,
  Empty,
  fmt,
  money,
  Notice,
  Select,
  stamp,
  Status,
  pretty,
} from "./ui";
const ranges = [
  { id: "today", name: "Today (UTC)" },
  { id: "300", name: "Last 5 minutes" },
  { id: "1800", name: "Last 30 minutes" },
  { id: "3600", name: "Last 1 hour" },
  { id: "21600", name: "Last 6 hours" },
  { id: "43200", name: "Last 12 hours" },
  { id: "86400", name: "Last 24 hours" },
  { id: "604800", name: "Last 7 days" },
  { id: "2592000", name: "Last 30 days" },
  { id: "custom", name: "Custom (UTC)" },
];
const filterNames = ["route", "backend", "category", "status", "kind"];
export function Traffic({
  api,
  tick,
  active,
  hash,
  navigate,
}: {
  api: Api;
  tick: number;
  active: boolean;
  hash: string;
  navigate: (hash: string) => void;
}) {
  const query = useMemo(
    () => new URLSearchParams(hash.split("?")[1] || ""),
    [hash],
  );
  const selected = query.get("request") || "";
  const [snapshot, setSnapshot] = useState<Data>();
  const [detail, setDetail] = useState<Data>();
  const [error, setError] = useState("");
  const [paused, setPaused] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [sort, setSort] = useState("newest");
  const [loading, setLoading] = useState(false);
  const refresh = useRef<() => void>(() => {});
  const update = (name: string, value: string) => {
    const next = new URLSearchParams(query);
    if (value) next.set(name, value);
    else next.delete(name);
    if (name !== "before" && name !== "request") {
      next.delete("before");
      next.delete("request");
    }
    navigate("#/traffic" + (next.size ? "?" + next : ""));
  };
  const range = query.get("range") || "today";
  const queryKey = query.toString();
  useEffect(() => {
    if (!active) return;
    let stopped = false,
      busy = false,
      pending = false;
    const controller = new AbortController();
    const load = async () => {
      if (stopped) return;
      if (busy) {
        pending = true;
        return;
      }
      busy = true;
      setLoading(true);
      try {
        const params = new URLSearchParams();
        for (const name of filterNames)
          if (query.get(name)) params.set(name, query.get(name)!);
        if (range === "custom") {
          const start = Date.parse((query.get("start") || "") + "Z") / 1000;
          const end = Date.parse((query.get("end") || "") + "Z") / 1000;
          if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start)
            throw Error("Choose a valid start and end time in UTC.");
          params.set("start", String(start));
          params.set("end", String(end));
        } else if (range !== "today")
          params.set("start", String(Date.now() / 1000 - Number(range)));
        const history = new URLSearchParams(params);
        if (query.get("before")) history.set("before", query.get("before")!);
        const [summary, requests, item] = await Promise.all([
          api("/api/summary?" + params, { signal: controller.signal }),
          api("/api/requests?" + history, { signal: controller.signal }),
          selected
            ? api("/api/requests/" + encodeURIComponent(selected), {
                signal: controller.signal,
              })
            : null,
        ]);
        if (!stopped) {
          setSnapshot({ summary, ...requests });
          setDetail(item || undefined);
          setError("");
        }
      } catch (e: any) {
        if (!stopped && e.name !== "AbortError") setError(e.message);
      } finally {
        busy = false;
        if (!stopped) {
          setLoading(false);
          if (pending) {
            pending = false;
            void load();
          }
        }
      }
    };
    refresh.current = () => {
      void load();
    };
    void load();
    return () => {
      stopped = true;
      controller.abort();
      refresh.current = () => {};
    };
  }, [api, queryKey, active]);
  useEffect(() => {
    if (active && !paused) refresh.current();
  }, [tick, paused, active]);
  const s = snapshot?.summary;
  const rows = [...(snapshot?.requests || [])].sort((a, b) =>
    sort === "cost"
      ? b.accounting_usd - a.accounting_usd
      : sort === "tokens"
        ? b.total_tokens - a.total_tokens
        : b.ts - a.ts,
  );
  const failures = s
    ? (s.counts.failed || 0) +
      (s.counts.interrupted || 0) +
      (s.counts.rejected || 0)
    : 0;
  const selectedFilters = filterNames.filter((name) => query.has(name)).length;
  return (
    <div className="traffic-page">
      <div className="page-intro">
        <div>
          <h1>Traffic</h1>
          <p>Requests, routing decisions, and spend.</p>
        </div>
        <div className="button-row">
          <span className="update-label">
            {s
              ? "Updated " + stamp(s.generated_at).slice(11) + " UTC"
              : "Loading activity"}
          </span>
          <Button aria-pressed={paused} onClick={() => setPaused(!paused)}>
            {paused ? "Resume live updates" : "Pause live updates"}
          </Button>
        </div>
      </div>
      {error && (
        <Notice error>
          {error}{" "}
          <Button onClick={() => refresh.current()}>Retry requests</Button>
        </Notice>
      )}
      {paused && (
        <Notice>Live presentation paused. Routing continues normally.</Notice>
      )}
      <div className="toolbar">
        <Select
          label="Time range"
          value={range}
          items={ranges}
          onChange={(v: string) => update("range", v)}
        />
        <Button
          aria-expanded={filtersOpen}
          aria-controls="traffic-filters"
          onClick={() => setFiltersOpen(!filtersOpen)}
        >
          Filters{selectedFilters ? " · " + selectedFilters : ""}
        </Button>
        <Button onClick={() => navigate("#/traffic")}>Reset filters</Button>
        <span className="toolbar-spacer" />
        <span className="subtle">All times UTC</span>
      </div>
      {range === "custom" && (
        <div className="field-grid compact">
          <label>
            From (UTC)
            <input
              type="datetime-local"
              value={query.get("start") || ""}
              onChange={(e) => update("start", e.target.value)}
            />
          </label>
          <label>
            Until (UTC)
            <input
              type="datetime-local"
              value={query.get("end") || ""}
              onChange={(e) => update("end", e.target.value)}
            />
          </label>
        </div>
      )}
      <div id="traffic-filters" hidden={!filtersOpen} className="filter-grid">
        {(["route", "backend", "category"] as const).map((name) => (
          <Select
            key={name}
            label={pretty(name)}
            value={query.get(name)}
            empty
            emptyLabel="All"
            items={
              s?.options[name === "category" ? "categories" : name + "s"] || []
            }
            onChange={(v: string) => update(name, v)}
          />
        ))}
        <Select
          label="Status"
          value={query.get("status")}
          empty
          emptyLabel="All"
          items={["running", "completed", "failed", "rejected", "interrupted"]}
          onChange={(v: string) => update("status", v)}
        />
        <Select
          label="Kind"
          value={query.get("kind")}
          empty
          emptyLabel="All"
          items={["completion", "preview", "model_test"]}
          onChange={(v: string) => update("kind", v)}
        />
      </div>
      {s ? (
        <>
          <div className="metrics" aria-label="Traffic summary">
            <Metric
              label="Requests"
              value={fmt(
                Object.values(s.counts).reduce(
                  (sum: number, n: any) => sum + n,
                  0,
                ),
              )}
              foot={fmt(s.counts.running || 0) + " currently active"}
            />
            <Metric
              label="Failed & rejected"
              value={fmt(failures)}
              foot="Includes interrupted requests"
              warning={failures > 0}
            />
            <Metric
              label="Total tokens"
              value={fmt(s.totals.total_tokens)}
              foot={
                fmt(s.totals.input_tokens) +
                " in / " +
                fmt(s.totals.output_tokens) +
                " out"
              }
            />
            <Metric
              label="Accounting cost"
              value={money(s.totals.accounting_usd + s.legacy.accounting_usd)}
              foot="Includes outstanding reservations"
            />
          </div>
          <div className="budget-strip">
            <span>
              Budget usage{" "}
              <span className="subtle">· UTC, independent of filters</span>
            </span>
            <span>
              Today <strong>{money(s.budgets.today.usd)}</strong> /{" "}
              {money(s.budgets.limits.daily_usd)}
            </span>
            <span>
              Month <strong>{money(s.budgets.month.usd)}</strong> /{" "}
              {money(s.budgets.limits.monthly_usd)}
            </span>
          </div>
          <section className="surface request-surface">
            <div className="section-title">
              <div>
                <h2>Request activity</h2>
                <span className="subtle">
                  {query.get("before") ? "Historical page" : "Latest requests"}
                  {loading ? " · updating" : ""}
                </span>
              </div>
              <Select
                label="Sort this page"
                value={sort}
                items={[
                  { id: "newest", name: "Newest first" },
                  { id: "cost", name: "Highest cost" },
                  { id: "tokens", name: "Most tokens" },
                ]}
                onChange={setSort}
              />
            </div>
            {rows.length ? (
              <div
                className="table-scroll"
                tabIndex={0}
                aria-label="Request activity table"
              >
                <table>
                  <thead>
                    <tr>
                      <th>Time / status</th>
                      <th>Routing</th>
                      <th>Model</th>
                      <th className="numeric">Duration</th>
                      <th className="numeric">Tokens</th>
                      <th className="numeric">Cost</th>
                      <th>
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const solver = r.calls
                        .filter((c: any) => c.category !== "classifier")
                        .at(-1);
                      const estimated = r.calls.some(
                        (c: any) => c.token_source !== "reported",
                      );
                      return (
                        <tr key={r.id}>
                          <td>
                            <time className="mono">
                              {stamp(r.ts).slice(11)}
                            </time>
                            <Status value={r.status} />
                          </td>
                          <td>
                            <strong>
                              {r.category || "Pending classification"}
                            </strong>
                            <small className="mono">
                              {r.route || r.alias || "—"}
                            </small>
                          </td>
                          <td className="model-cell">
                            <span className="mono">{solver?.model || "—"}</span>
                            <small>{solver?.effort || r.kind}</small>
                          </td>
                          <td className="numeric mono">
                            {fmt(r.duration_ms)} ms
                          </td>
                          <td className="numeric mono">
                            {estimated ? "~" : ""}
                            {fmt(r.total_tokens)}
                          </td>
                          <td className="numeric mono">
                            {money(r.accounting_usd)}
                          </td>
                          <td>
                            <Button
                              aria-label={"Inspect request " + r.id}
                              onClick={() => update("request", r.id)}
                            >
                              Inspect
                            </Button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="No requests in this range">
                Change the time range or reset the filters to see more activity.
              </Empty>
            )}
            <div className="pagination">
              <span>{rows.length} requests on this page</span>
              <div className="button-row">
                <Button
                  disabled={!query.get("before")}
                  onClick={() => update("before", "")}
                >
                  Newest requests
                </Button>
                <Button
                  disabled={!snapshot?.next_cursor}
                  onClick={() => update("before", snapshot!.next_cursor)}
                >
                  Older requests
                </Button>
              </div>
            </div>
          </section>
          <section aria-label="Traffic trends" className="trend-grid">
            <Trend
              title="Requests"
              rows={s.request_series}
              field="requests"
              s={s}
            />
            <Trend title="Tokens" rows={s.series} field="total_tokens" s={s} />
            <Trend
              title="Accounting cost"
              rows={s.series}
              field="accounting_usd"
              s={s}
              dollars
            />
          </section>
          <section className="surface">
            <div className="section-title">
              <h2>Usage by route</h2>
            </div>
            <div
              className="table-scroll"
              tabIndex={0}
              aria-label="Route usage table"
            >
              <table>
                <thead>
                  <tr>
                    <th>Route</th>
                    <th>Connection / model</th>
                    <th className="numeric">Calls</th>
                    <th className="numeric">Tokens</th>
                    <th className="numeric">Accounting cost</th>
                  </tr>
                </thead>
                <tbody>
                  {s.routes.map((r: any) => (
                    <tr key={r.route + r.backend + r.model}>
                      <td>{r.route}</td>
                      <td>
                        {r.backend}
                        <small className="mono">{r.model}</small>
                      </td>
                      <td className="numeric">{fmt(r.calls)}</td>
                      <td className="numeric">{fmt(r.total_tokens)}</td>
                      <td className="numeric">{money(r.accounting_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!s.routes.length && <Empty title="No route usage yet" />}
            </div>
            <details>
              <summary>Connection totals and accounting sources</summary>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Connection</th>
                      <th>Calls</th>
                      <th>Tokens</th>
                      <th>Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.backends.map((b: any) => (
                      <tr key={b.backend}>
                        <td>{b.backend}</td>
                        <td>{fmt(b.calls)}</td>
                        <td>{fmt(b.total_tokens)}</td>
                        <td>{money(b.accounting_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                Token sources:{" "}
                {s.token_sources
                  .map(
                    (x: any) =>
                      pretty(x.token_source || "unknown") +
                      " " +
                      fmt(x.total_tokens),
                  )
                  .join(" · ") || "None"}
              </p>
              <p>
                Cost sources:{" "}
                {s.cost_sources
                  .map(
                    (x: any) =>
                      pretty(x.cost_source || "unknown") +
                      " " +
                      money(x.accounting_usd),
                  )
                  .join(" · ") || "None"}
              </p>
              {s.legacy.calls > 0 && (
                <p>
                  Legacy calls: {s.legacy.calls} ·{" "}
                  {money(s.legacy.accounting_usd)}. Token details are
                  unavailable.
                </p>
              )}
            </details>
          </section>
        </>
      ) : (
        !error && (
          <div className="loading-state" role="status">
            Loading request activity…
          </div>
        )
      )}
      <p className="accounting-note">
        Telemetry contains no prompt or response text. Token estimates are
        approximate. Accounting includes reservations; subscription costs
        exclude plan fees and do not guarantee no overage.
      </p>
      {active && selected && (
        <Dialog
          title="Request details"
          panel
          onClose={() => update("request", "")}
        >
          {detail?.id === selected ? (
            <RequestDetail request={detail} />
          ) : error ? (
            <Notice error>{error}</Notice>
          ) : (
            <p role="status">Loading request…</p>
          )}
        </Dialog>
      )}
    </div>
  );
}
function Metric({ label, value, foot, warning }: any) {
  return (
    <div className={"metric" + (warning ? " metric-warning" : "")}>
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{foot}</small>
    </div>
  );
}
function Trend({ title, rows, field, s, dollars = false }: any) {
  const known = new Map(rows.map((r: any) => [r.ts, r]));
  const points: Data[] = [];
  for (
    let ts = Math.floor(s.start / s.bucket_seconds) * s.bucket_seconds;
    ts < s.end;
    ts += s.bucket_seconds
  )
    points.push((known.get(ts) as Data) || { ts, [field]: 0 });
  const peak = Math.max(...points.map((p) => p[field]), 0);
  const width = 600 / Math.max(points.length, 1);
  return (
    <article className="surface trend">
      <div className="section-title">
        <h2>{title}</h2>
        <span className="mono">{dollars ? money(peak) : fmt(peak)} peak</span>
      </div>
      <svg
        viewBox="0 0 600 120"
        role="img"
        aria-label={
          title + " over time; peak " + (dollars ? money(peak) : fmt(peak))
        }
      >
        <path d="M0 119H600" className="chart-axis" />
        {points.map((p, i) => (
          <rect
            key={p.ts}
            x={i * width + 1}
            y={119 - (p[field] / (peak || 1)) * 100}
            width={Math.max(1, width - 2)}
            height={Math.max(p[field] ? 2 : 0, (p[field] / (peak || 1)) * 100)}
          >
            <title>
              {stamp(p.ts)} UTC: {dollars ? money(p[field]) : fmt(p[field])}
            </title>
          </rect>
        ))}
      </svg>
      <div className="chart-labels">
        <span>{stamp(s.start).slice(5, 16)}</span>
        <span>{stamp(s.end).slice(5, 16)} UTC</span>
      </div>
    </article>
  );
}
function RequestDetail({ request: r }: { request: Data }) {
  return (
    <>
      <div className="detail-identity">
        <Status value={r.status} />
        <code>{r.id}</code>
        <p>
          {r.kind} · {stamp(r.ts)} UTC
        </p>
      </div>
      <dl className="facts">
        <div>
          <dt>Category</dt>
          <dd>{r.category || "Unknown"}</dd>
        </div>
        <div>
          <dt>Selected route</dt>
          <dd>{r.route || "None"}</dd>
        </div>
        <div>
          <dt>Tokens</dt>
          <dd>{fmt(r.total_tokens)}</dd>
        </div>
        <div>
          <dt>Accounting cost</dt>
          <dd>{money(r.accounting_usd)}</dd>
        </div>
      </dl>
      <h3>Routing sequence</h3>
      <ol className="routing-sequence">
        {r.events.map((e: any, i: number) => (
          <li key={i} className={e.kind}>
            <div className="event-title">
              <strong>{pretty(e.kind)}</strong>
              <time>{stamp(e.ts).slice(11)}</time>
            </div>
            {e.route && <code>{e.route}</code>}
            {e.context ? (
              <div className="context-evidence">
                <p>{pretty(e.context.decision)}</p>
                <dl>
                  <dt>Estimated input + buffer</dt>
                  <dd>
                    {fmt(e.context.estimated_input_tokens)} +{" "}
                    {fmt(e.context.buffer_tokens)}
                  </dd>
                  <dt>Reserved output</dt>
                  <dd>
                    {fmt(
                      e.context.reserved_output_tokens ||
                        e.context.output_allowance,
                    )}
                    {e.context.output_cap_enforced === false
                      ? " (uncapped upstream)"
                      : ""}
                  </dd>
                  <dt>Context window / input cap</dt>
                  <dd>
                    {fmt(e.context.context_window_tokens)} /{" "}
                    {fmt(e.context.max_input_tokens)}
                  </dd>
                  <dt>Source</dt>
                  <dd>
                    {e.context.source}
                    {e.context.stale ? " · stale" : ""}
                  </dd>
                </dl>
                <small>{e.context.estimation_method}</small>
              </div>
            ) : (
              e.detail && <p>{e.detail}</p>
            )}
          </li>
        ))}
      </ol>
      <h3>Call accounting</h3>
      {r.calls.map((c: any, i: number) => (
        <article className="call-accounting" key={i}>
          <h4>
            {c.route} <span className="subtle">· {c.category}</span>
          </h4>
          <code>{c.model}</code>
          <p>
            {pretty(c.status)} · {c.effort || "Default effort"}
          </p>
          <dl className="facts">
            <div>
              <dt>Input tokens</dt>
              <dd>
                {fmt(c.input_tokens)}
                {c.reported_input == null ? " estimated" : ""}
              </dd>
            </div>
            <div>
              <dt>Output tokens</dt>
              <dd>
                {fmt(c.output_tokens)}
                {c.reported_output == null ? " estimated" : ""}
              </dd>
            </div>
            <div>
              <dt>Accounting cost</dt>
              <dd>{money(c.accounting_usd)}</dd>
            </div>
            <div>
              <dt>Cost source</dt>
              <dd>{pretty(c.cost_source || "unknown")}</dd>
            </div>
          </dl>
        </article>
      ))}
    </>
  );
}
