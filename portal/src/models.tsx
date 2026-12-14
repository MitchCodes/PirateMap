import { useEffect, useRef, useState } from "react";
import {
  Api,
  Data,
  Button,
  Select,
  pretty,
  fmt,
  money,
  Dialog,
  Notice,
  Empty,
} from "./ui";
import { comparableBenchmarks } from "./references.js";
export function Models({
  api,
  editor,
  onError,
  visible = true,
}: {
  api: Api;
  editor: boolean;
  visible?: boolean;
  onError: (s: string) => void;
}) {
  const [connections, setConnections] = useState<any[]>([]),
    [connection, setConnection] = useState(""),
    [result, setResult] = useState<Data>(),
    [search, setSearch] = useState(""),
    [selected, setSelected] = useState<any[]>([]),
    [detail, setDetail] = useState<any>(),
    [comparing, setComparing] = useState(false),
    [loadError, setLoadError] = useState(""),
    [retry, setRetry] = useState(0);
  const lastConnection = useRef("");
  useEffect(() => {
    let active = true;
    api("/api/models/connections")
      .then((r) => {
        if (!active) return;
        setConnections(r.connections);
        setConnection((old) =>
          r.connections.some((c: any) => c.id === old)
            ? old
            : r.connections[0]?.id || "",
        );
        if (!r.connections.length)
          setLoadError(
            "No connections are configured. Add a connection in Configuration to discover models.",
          );
      })
      .catch((e) => {
        if (active) setLoadError(e.message);
      });
    return () => {
      active = false;
    };
  }, [retry]);
  useEffect(() => {
    if (!visible) return;
    if (lastConnection.current !== connection) {
      setResult(undefined);
      lastConnection.current = connection;
    }
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const r = await api(
          "/api/models?connection=" + encodeURIComponent(connection),
        );
        if (active) {
          setResult(r);
          setLoadError("");
          timer = setTimeout(
            load,
            r.sources.some((s: any) => s.refreshing) || r.discovery.refreshing
              ? 2000
              : 60000,
          );
        }
      } catch (e: any) {
        if (active) setLoadError(e.message);
      }
    };
    if (connection) load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [connection, visible, retry]);
  useEffect(() => {
    if (result) {
      setDetail((old: any) =>
        old?.connection === connection
          ? result.models.find((m: any) => m.id === old.id) || old
          : old,
      );
      setSelected((old) =>
        old.map((m) =>
          m.connection === connection
            ? result.models.find((x: any) => x.id === m.id) || m
            : m,
        ),
      );
    }
  }, [result]);
  const models = (result?.models || []).filter((m: any) =>
    (m.name + " " + m.id).toLowerCase().includes(search.toLowerCase()),
  );
  const toggle = (m: any) =>
    setSelected((s) =>
      s.some((x) => x.id === m.id && x.connection === m.connection)
        ? s.filter((x) => x.id !== m.id || x.connection !== m.connection)
        : s.length < 4
          ? [...s, m]
          : s,
    );
  return (
    <>
      {loadError && (
        <Notice error>
          {loadError}{" "}
          <Button
            onClick={() => {
              setLoadError("");
              setRetry((n) => n + 1);
            }}
          >
            Retry model catalog
          </Button>
        </Notice>
      )}
      <p>
        Provider pricing, context limits and attributed benchmark evidence.
        Cached datasets refresh in the background: seven days for
        specifications, thirty days for benchmarks.
      </p>
      <div className="explorer-toolbar">
        <Select
          label="Connection"
          items={connections}
          value={connection}
          onChange={setConnection}
        />
        <label>
          Search models
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Model name or exact ID"
          />
        </label>
        {editor && (
          <Button
            onClick={async () => {
              try {
                setResult(
                  await api(
                    "/api/admin/discovery/" + encodeURIComponent(connection),
                    { method: "POST" },
                  ),
                );
              } catch (e: any) {
                onError(e.message);
              }
            }}
          >
            Refresh sources
          </Button>
        )}
      </div>
      <p className="muted">
        {models.length} models · Refresh requests limited to once per source
        every 15 minutes. Listing is not a successful inference test.
      </p>
      <div className="source-strip">
        {result?.sources.map((s: any) => (
          <span className="badge" key={s.source}>
            {s.source}:{" "}
            {s.refreshing
              ? "refreshing"
              : s.error || s.stale
                ? "stale / unavailable"
                : s.fetched_at
                  ? "cached"
                  : "not fetched"}
            {s.fetched_at
              ? " · " + new Date(s.fetched_at * 1000).toLocaleDateString()
              : ""}
          </span>
        ))}
      </div>
      {selected.length > 0 && (
        <div className="comparison-tray">
          <span>{selected.length} of 4 models selected</span>
          <div className="button-row">
            <Button onClick={() => setComparing(true)}>
              Compare selected models
            </Button>
            <Button
              onClick={() => {
                setSelected([]);
                setComparing(false);
              }}
            >
              Clear selection
            </Button>
          </div>
        </div>
      )}
      {visible && comparing && selected.length > 0 && (
        <Dialog
          title="Model comparison"
          onClose={() => setComparing(false)}
          panel
        >
          <section className="compare">
            <div className="section-title">
              <h2>Compare ({selected.length}/4)</h2>
              <Button
                onClick={() => {
                  setSelected([]);
                  setComparing(false);
                }}
              >
                Clear
              </Button>
            </div>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Input / output per 1M</th>
                    <th>Provider context</th>
                    <th>Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {selected.map((m) => (
                    <tr key={m.connection + m.id}>
                      <td>
                        {m.id}
                        <small>{m.connection}</small>
                      </td>
                      <td>
                        {m.pricing.billing === "subscription"
                          ? "Plan quota"
                          : fmt(m.pricing.input_per_million) +
                            " / " +
                            fmt(m.pricing.output_per_million) +
                            " USD"}
                      </td>
                      <td>{fmt(m.provider_context)}</td>
                      <td>
                        <Button onClick={() => setDetail(m)}>
                          View benchmarks
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="scroll">
              <table>
                <tbody>
                  {comparableBenchmarks(selected).map((r: any) => (
                    <tr key={r.name}>
                      <th>
                        {r.name} ({r.unit})
                      </th>
                      {r.scores.map((n: number, i: number) => (
                        <td key={i}>{fmt(n)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted">
              Compare scores only when benchmark, version, units and evaluation
              conditions match. Unknown conditions do not establish comparable
              results.
            </p>
          </section>
        </Dialog>
      )}
      {visible && detail && (
        <ModelDetail
          key={detail.connection + ":" + detail.id}
          api={api}
          editor={editor}
          model={detail}
          onClose={() => setDetail(undefined)}
        />
      )}
      <div className="surface model-table">
        <div
          className="table-scroll"
          tabIndex={0}
          aria-label="Available models"
        >
          <table>
            <thead>
              <tr>
                <th>Model</th>
                <th>Access</th>
                <th>Input / output per 1M</th>
                <th>Context</th>
                <th>Evidence</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m: any) => {
                const checked = selected.some(
                  (x) => x.id === m.id && x.connection === m.connection,
                );
                return (
                  <tr key={m.id}>
                    <td className="model-cell">
                      <strong>{m.name}</strong>
                      <small>
                        <code>{m.id}</code>
                      </small>
                    </td>
                    <td>
                      {pretty(m.access)}
                      <small>{m.protocol}</small>
                    </td>
                    <td>
                      {m.pricing.billing === "subscription"
                        ? "Plan quota"
                        : fmt(m.pricing.input_per_million) +
                          " / " +
                          fmt(m.pricing.output_per_million) +
                          " USD"}
                    </td>
                    <td>
                      {fmt(m.provider_context ?? m.advertised_context)} tokens
                    </td>
                    <td>
                      {m.benchmarks.length}{" "}
                      {m.benchmarks.length === 1 ? "record" : "records"}
                    </td>
                    <td>
                      <div className="button-row">
                        <Button
                          onClick={() => setDetail(m)}
                          aria-label={"Model details: " + m.id}
                        >
                          Details
                        </Button>
                        <Button
                          aria-pressed={checked}
                          disabled={selected.length === 4 && !checked}
                          onClick={() => toggle(m)}
                          aria-label={"Compare " + m.id}
                        >
                          {checked ? "Remove" : "Compare"}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {!models.length && (
          <Empty
            title={
              loadError
                ? "Model catalog unavailable"
                : result
                  ? "No matching models"
                  : "Loading models…"
            }
          >
            {result
              ? "Choose another connection or adjust your search."
              : "Reading cached model information."}
          </Empty>
        )}
      </div>
    </>
  );
}
function ModelDetail({ api, editor, model: m, onClose }: any) {
  const [tab, setTab] = useState("Overview");
  const [testResult, setTestResult] = useState("");
  const [input, setInput] = useState(1000),
    [output, setOutput] = useState(1000),
    [cached, setCached] = useState(0),
    [estimate, setEstimate] = useState<any>();
  return (
    <Dialog title={m.name} onClose={onClose} panel>
      <section className="model-detail">
        <div
          className="detail-tabs"
          role="group"
          aria-label="Model detail sections"
        >
          {["Overview", "Pricing", "Context & Capabilities", "Benchmarks"].map(
            (name) => (
              <Button
                key={name}
                aria-pressed={tab === name}
                onClick={() => setTab(name)}
              >
                {name}
              </Button>
            ),
          )}
        </div>
        <div hidden={tab !== "Overview"}>
          <div className="section-title">
            <div>
              <span className="eyebrow">MODEL DETAILS</span>
              <h2>{m.name}</h2>
              <code>{m.canonical_id}</code>
            </div>
            <Button onClick={onClose}>Close details</Button>
          </div>
          <p>
            {m.provenance.status.replaceAll("_", " ")} ·{" "}
            {m.provenance.fetched_at
              ? new Date(m.provenance.fetched_at * 1000).toLocaleString()
              : m.provenance.research_date || "Unknown date"}{" "}
            ·{" "}
            {m.provenance.source_url && (
              <a
                href={m.provenance.source_url}
                target="_blank"
                rel="noreferrer"
              >
                Source
              </a>
            )}
          </p>
          <p>
            Connection: {m.connection} · {pretty(m.access)}
          </p>
          <p>{m.pricing.note}</p>
        </div>
        <div hidden={tab !== "Context & Capabilities"}>
          <div className="field-grid">
            <div>
              <h3>Context limits</h3>
              <p>
                Advertised: {fmt(m.advertised_context)} tokens
                <br />
                Provider: {fmt(m.provider_context)} tokens
                <br />
                Output maximum: {fmt(m.max_output_tokens)} tokens
              </p>
              {m.routes.map((r: any) => (
                <p key={r.name}>
                  {r.name}: effective window {fmt(r.effective_context_window)},
                  input cap {fmt(r.effective_input_limit)}, configured output{" "}
                  {fmt(r.max_output_tokens)}
                </p>
              ))}
            </div>
            <div>
              <h3>Capabilities</h3>
              <p>Protocol: {m.protocol}</p>
              <p>
                Modalities:{" "}
                {(m.architecture?.input_modalities || []).join(", ") ||
                  "Unknown"}
              </p>
              <p>
                Parameters:{" "}
                {(m.supported_parameters || []).join(", ") || "Unknown"}
              </p>
              <p>
                Reasoning:{" "}
                {m.reasoning ? JSON.stringify(m.reasoning) : "Unknown"}
              </p>
            </div>
          </div>
        </div>
        <div hidden={tab !== "Pricing"}>
          <h3>Cost estimate</h3>
          <p>{m.pricing.note}</p>
          <dl className="facts">
            {[
              ["Input", m.pricing.input_per_million],
              ["Output", m.pricing.output_per_million],
              ["Cache read", m.pricing.cache_read_per_million],
              ["Cache write", m.pricing.cache_write_per_million],
            ].map(([label, rate]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{money(rate)}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            USD per million tokens. Unknown rates are not treated as free.
          </p>
          {m.pricing.tiers?.length > 0 && (
            <details>
              <summary>Context pricing tiers</summary>
              <pre>{JSON.stringify(m.pricing.tiers, null, 2)}</pre>
            </details>
          )}
          <details>
            <summary>Other billing units</summary>
            <pre>{JSON.stringify(m.pricing.other_units || {}, null, 2)}</pre>
          </details>
          <div className="field-grid">
            {[
              ["Input tokens", input, setInput],
              ["Output tokens", output, setOutput],
              ["Cached input tokens", cached, setCached],
            ].map(([label, value, setter]: any) => (
              <label key={label}>
                {label}
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={value}
                  onChange={(e) => setter(Number(e.target.value))}
                />
              </label>
            ))}
          </div>
          <Button
            onClick={async () => {
              try {
                setEstimate(
                  await api(
                    "/api/models/estimate?" +
                      new URLSearchParams({
                        connection: m.connection,
                        model: m.id,
                        input_tokens: String(input),
                        output_tokens: String(output),
                        cached_tokens: String(cached),
                      }),
                  ),
                );
              } catch (e: any) {
                setEstimate({ note: e.message });
              }
            }}
          >
            Calculate
          </Button>
          {estimate && (
            <p role="status">
              {estimate.usd === null || estimate.usd === undefined
                ? "Unknown"
                : "$" + estimate.usd.toFixed(8)}{" "}
              · {estimate.note}
            </p>
          )}
        </div>
        <div hidden={tab !== "Overview"}>
          <h3>Connection test</h3>
          <p>
            A test sends a small synthetic classification request and uses your
            normal budget and subscription guards. Metered tests require an
            estimated cost below $0.01.
          </p>
          {editor && (
            <Button
              onClick={async () => {
                try {
                  const r = await api("/api/admin/test-model", {
                    method: "POST",
                    body: JSON.stringify({
                      connection: m.connection,
                      model: m.id,
                    }),
                  });
                  setTestResult(r.message);
                } catch (e: any) {
                  setTestResult(e.message);
                }
              }}
            >
              Run model test (may incur cost)
            </Button>
          )}
          {testResult && <Notice>{testResult}</Notice>}
        </div>
        <div hidden={tab !== "Benchmarks"}>
          <h3>Benchmarks by use case</h3>
          <p className="muted">
            Scores reflect the named evaluation, model version and settings. No
            combined quality score is calculated.
          </p>
          {m.benchmarks.map((b: any, i: number) => (
            <article className="benchmark" key={i}>
              <div className="section-title">
                <h4>
                  {pretty(b.use_case)} · {b.name}
                </h4>
                <strong>
                  {fmt(b.score)} {b.unit}
                </strong>
              </div>
              <p>
                {b.attribution || b.source} · {b.evidence_type} ·{" "}
                {b.proxy ? "Proxy evidence · " : ""}
                {b.evaluation_date ||
                  b.publication_date ||
                  b.research_date ||
                  "Date unknown"}
              </p>
              <p>{b.conditions}</p>
              <small>
                Model: {b.model_version} · Version: {b.version || "unknown"} ·
                Configuration:{" "}
                {b.configuration
                  ? JSON.stringify(b.configuration)
                  : b.evaluated_name || "unknown"}{" "}
                · Samples: {fmt(b.sample_size)}
              </small>
              {b.source_url && (
                <p>
                  <a href={b.source_url} target="_blank" rel="noreferrer">
                    Evaluation source
                  </a>
                </p>
              )}
            </article>
          ))}
          <p>
            Unknown evidence:{" "}
            {m.unknown_benchmark_groups.map(pretty).join(", ") || "None"}
          </p>
        </div>
      </section>
    </Dialog>
  );
}
