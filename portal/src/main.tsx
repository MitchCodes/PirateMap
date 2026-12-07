import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  references,
  rename,
  move,
  comparableBenchmarks,
} from "./references.js";
import "./portal.css";
type Data = Record<string, any>;
type Api = (path: string, options?: RequestInit) => Promise<any>;
const clone = (x: any) => structuredClone(x);
const pretty = (s: string) =>
  s.replaceAll("_", " ").replace(/^./, (s) => s.toUpperCase());
const fmt = (x: any) =>
  x === null || x === undefined
    ? "Unknown"
    : typeof x === "number"
      ? x.toLocaleString(undefined, { maximumFractionDigits: 6 })
      : String(x);
function Button({ children, onClick, ...props }: any) {
  return (
    <button type="button" onClick={onClick} {...props}>
      {children}
    </button>
  );
}
function Select({ label, value, items, onChange, empty = false }: any) {
  return (
    <label>
      {label}
      <select
        aria-label={label}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
      >
        {empty && <option value="">None</option>}
        {items.map((x: any) => (
          <option
            key={typeof x === "string" ? x : x.id}
            value={typeof x === "string" ? x : x.id}
          >
            {typeof x === "string" ? x : x.name || x.label || x.id}
          </option>
        ))}
      </select>
    </label>
  );
}
function App({ api, features }: { api: Api; features: Data }) {
  const [view, setView] = useState("Traffic"),
    [error, setError] = useState(""),
    [message, setMessage] = useState("");
  const [saved, setSaved] = useState<Data>(),
    [draft, setDraft] = useState<Data>(),
    [yaml, setYaml] = useState<string | null>(null),
    [review, setReview] = useState<Data>(),
    [busy, setBusy] = useState(false);
  const [section, setSection] = useState("Connections"),
    [activeItems, setActiveItems] = useState<Record<string, string>>({}),
    [credentials, setCredentials] = useState<any[]>([]),
    [history, setHistory] = useState<any[]>([]);
  const dirty =
    !!saved &&
    (yaml !== null
      ? yaml !== saved.yaml
      : JSON.stringify(draft) !== JSON.stringify(saved.defaults));
  const run = async (fn: () => Promise<any>) => {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      return await fn();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const accept = (data: Data) => {
    setSaved(data);
    setDraft(clone(data.defaults));
    setYaml(null);
    setReview(undefined);
  };
  const load = () =>
    run(async () => {
      accept(await api("/api/admin/config"));
      setCredentials((await api("/api/admin/credentials")).credentials);
    });
  useEffect(() => {
    document.body.dataset.portalView = view;
    return () => {
      delete document.body.dataset.portalView;
    };
  }, [view]);
  useEffect(() => {
    if (view === "Configuration" && !saved) load();
  }, [view]);
  useEffect(() => {
    const listener = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  const update = (next: Data) => {
    setDraft(next);
    setReview(undefined);
    setMessage("");
  };
  const set = (group: string, id: string, value: any) => {
    const c = clone(draft);
    if (id) c[group][id] = value;
    else c[group] = value;
    update(c);
  };
  const payload = () => (yaml !== null ? { yaml } : { config: draft });
  const validate = () =>
    run(async () => {
      const data = await api("/api/admin/validate", {
        method: "POST",
        body: JSON.stringify(payload()),
      });
      setReview(data);
      setSection("Review & Apply");
      setMessage("Validation passed. Review the changes before applying.");
    });
  const apply = () =>
    run(async () => {
      const data = await api("/api/admin/apply", {
        method: "POST",
        body: JSON.stringify({
          ...payload(),
          expected_revision: saved?.revision,
        }),
      });
      accept(data);
      setMessage("Configuration applied. New requests use this revision.");
    });
  const formSchema = (name: string) => saved?.schema.$defs[name];
  const referenceItems = (field: string) =>
    field === "backend"
      ? Object.keys(draft?.backends || {})
      : ["route", "fallback_route"].includes(field)
        ? Object.keys(draft?.routes || {})
        : field.endsWith("_category")
          ? Object.keys(draft?.categories || {})
          : null;
  const field = (
    name: string,
    schema: any,
    value: any,
    change: (x: any) => void,
  ) => {
    const types = schema.anyOf || [schema],
      spec = types.find((s: any) => s.type !== "null") || schema;
    const nullable = types.some((s: any) => s.type === "null");
    const options = referenceItems(name) || spec.enum;
    if (options)
      return (
        <Select
          key={name}
          label={pretty(name)}
          value={value}
          items={options}
          empty={nullable}
          onChange={(v: string) => change(v || null)}
        />
      );
    if (spec.type === "boolean")
      return (
        <label key={name} className="toggle">
          <input
            type="checkbox"
            checked={!!value}
            onChange={(e) => change(e.target.checked)}
          />
          {pretty(name)}
        </label>
      );
    if (spec.type === "array")
      return (
        <label key={name}>
          {pretty(name)}
          <input
            value={(value || []).join(", ")}
            placeholder="Comma-separated values"
            onChange={(e) =>
              change(
                e.target.value
                  .split(",")
                  .map((x) => x.trim())
                  .filter(Boolean),
              )
            }
          />
        </label>
      );
    if (["instructions", "description"].includes(name))
      return (
        <label key={name} className="wide">
          {pretty(name)}
          <textarea
            value={value ?? ""}
            onChange={(e) => change(e.target.value)}
          />
        </label>
      );
    return (
      <label key={name}>
        {pretty(name)}
        <input
          type={["integer", "number"].includes(spec.type) ? "number" : "text"}
          step={spec.type === "integer" ? 1 : "any"}
          min={spec.minimum ?? spec.exclusiveMinimum}
          max={spec.maximum}
          value={value ?? ""}
          placeholder={nullable ? "Automatic / unset" : undefined}
          onChange={(e) =>
            change(
              e.target.value === "" && nullable
                ? null
                : ["integer", "number"].includes(spec.type)
                  ? Number(e.target.value)
                  : e.target.value,
            )
          }
        />
        {schema.description && <small>{schema.description}</small>}
      </label>
    );
  };
  const fields = (
    schema: any,
    value: Data,
    change: (x: Data) => void,
    skip: string[] = [],
  ) => (
    <div className="field-grid">
      {Object.entries(schema?.properties || {})
        .filter(([k]) => !skip.includes(k))
        .map(([key, s]) =>
          field(key, s, value?.[key], (v) => change({ ...value, [key]: v })),
        )}
    </div>
  );
  const editName = (group: string, id: string) => {
    const name = window.prompt("New name. All references will be updated.", id);
    if (name)
      try {
        update(rename(draft, group, id, name));
      } catch (e: any) {
        setError(e.message);
      }
  };
  const duplicate = (group: string, id: string) => {
    const name = window.prompt("Name for the copy", id + "-copy");
    if (name) {
      if (draft?.[group][name]) return setError("That name already exists.");
      const c = clone(draft);
      c[group][name] = clone(c[group][id]);
      update(c);
    }
  };
  const remove = (group: string, id: string) => {
    const refs = references(draft, group, id);
    if (refs.length)
      return setError(
        "This item is used by: " +
          refs.join(", ") +
          ". Update those references first.",
      );
    const c = clone(draft);
    delete c[group][id];
    update(c);
  };
  const add = (group: string) => {
    const id = window.prompt("Name for the new item");
    if (!id) return;
    if (draft?.[group][id]) return setError("That name already exists.");
    const c = clone(draft);
    c[group][id] =
      group === "backends"
        ? {
            adapter: "openai",
            enabled: true,
            base_url: "https://openrouter.ai/api/v1",
            key_env: "",
            subscription: false,
          }
        : group === "routes"
          ? {
              backend: Object.keys(c.backends)[0] || "",
              model: "",
              protocol: "chat",
              tools: true,
              vision: false,
            }
          : {
              description: "",
              routes: Object.keys(c.routes)
                .filter((r) => c.routes[r].protocol !== "decisions")
                .slice(0, 1),
              routing_order: "subscription_first",
              classifier: true,
              keywords: [],
              priority: 0,
            };
    update(c);
    setActiveItems({ ...activeItems, [group]: id });
  };
  const cards = (group: string, type: string) => (
    <>
      <div className="section-title">
        <p>
          {group === "backends"
            ? "Connect an API or use an existing subscription login."
            : group === "routes"
              ? "Choose the connection, model and limits for each route."
              : "Arrange fallbacks and define how tasks are classified."}
        </p>
        <Button onClick={() => add(group)}>+ Add {type.toLowerCase()}</Button>
      </div>
      <Select
        label={"Choose " + type.toLowerCase()}
        value={
          activeItems[group] && draft?.[group][activeItems[group]]
            ? activeItems[group]
            : Object.keys(draft?.[group] || {})[0]
        }
        items={Object.keys(draft?.[group] || {})}
        onChange={(id: string) =>
          setActiveItems({ ...activeItems, [group]: id })
        }
      />
      {Object.entries(draft?.[group] || {})
        .filter(
          ([id]) =>
            id ===
            (activeItems[group] && draft?.[group][activeItems[group]]
              ? activeItems[group]
              : Object.keys(draft?.[group] || {})[0]),
        )
        .map(([id, raw]) => {
          const item = raw as Data;
          return (
            <article className="editor-card" key={id}>
              <div className="section-title">
                <h3>{id}</h3>
                <div className="button-row">
                  <Button onClick={() => editName(group, id)}>Rename</Button>
                  <Button onClick={() => duplicate(group, id)}>
                    Duplicate
                  </Button>
                  <Button onClick={() => remove(group, id)}>Delete</Button>
                </div>
              </div>
              {fields(
                formSchema(type),
                item,
                (v) => set(group, id, v),
                group === "backends"
                  ? ["credential_ref"]
                  : group === "routes"
                    ? ["model"]
                    : ["routes"],
              )}
              {group === "backends" && (
                <>
                  <Select
                    label="Saved credential"
                    value={item.credential_ref}
                    empty
                    items={credentials}
                    onChange={(v: string) =>
                      set(group, id, { ...item, credential_ref: v || null })
                    }
                  />
                  <Credential
                    api={api}
                    onSave={(c) => {
                      setCredentials([...credentials, c]);
                      set(group, id, { ...item, credential_ref: c.id });
                    }}
                    onError={setError}
                  />
                  <ConnectionActions
                    api={api}
                    id={id}
                    saved={!!saved?.config.backends[id]}
                    adapter={item.adapter}
                    onError={setError}
                  />
                </>
              )}
              {group === "routes" && (
                <ModelPicker
                  api={api}
                  connection={item.backend}
                  value={item.model}
                  onChange={(v: string) =>
                    set(group, id, { ...item, model: v })
                  }
                />
              )}
              {group === "categories" && (
                <RouteOrder
                  value={item.routes || []}
                  choices={Object.keys(draft?.routes || {}).filter(
                    (r) => draft?.routes[r].protocol !== "decisions",
                  )}
                  onChange={(v: string[]) =>
                    set(group, id, { ...item, routes: v })
                  }
                />
              )}
            </article>
          );
        })}
    </>
  );
  return (
    <div className="portal">
      <nav className="portal-nav" aria-label="Portal sections">
        {[
          "Traffic",
          "Model Explorer",
          ...(features.editor ? ["Configuration"] : []),
        ].map((v) => (
          <Button
            key={v}
            className={view === v ? "active" : ""}
            onClick={() => setView(v)}
          >
            {v}
          </Button>
        ))}
      </nav>
      {view !== "Traffic" && (
        <main className="portal-main">
          <div className="section-title">
            <div>
              <span className="eyebrow">
                PIRATEMAP /{" "}
                {view === "Configuration" ? "CONTROL ROOM" : "MODEL EXPLORER"}
              </span>
              <h1>
                {view === "Configuration"
                  ? "Your routing, your rules."
                  : "Find the right model."}
              </h1>
            </div>
            {view === "Configuration" && saved && (
              <span className="badge">
                Revision {saved.revision.slice(0, 8)}
              </span>
            )}
          </div>
          {error && (
            <p role="alert" className="notice error">
              {error}
            </p>
          )}
          {message && (
            <p role="status" className="notice">
              {message}
            </p>
          )}
          {view === "Model Explorer" && (
            <Explorer api={api} editor={features.editor} onError={setError} />
          )}
          {view === "Configuration" && draft && saved && (
            <>
              <div className="editor-layout">
                <aside>
                  {[
                    "Connections",
                    "Models & Routes",
                    "Task Categories",
                    "Classifier",
                    "Limits & Settings",
                    "Advanced YAML",
                    "Review & Apply",
                  ].map((s) => (
                    <Button
                      key={s}
                      className={section === s ? "active" : ""}
                      onClick={() => setSection(s)}
                    >
                      {s}
                    </Button>
                  ))}
                </aside>
                <section className="editor-body">
                  <h2>{section}</h2>
                  {yaml !== null &&
                  !["Advanced YAML", "Review & Apply"].includes(section) ? (
                    <div className="notice">
                      YAML changes are active.{" "}
                      <Button
                        onClick={() =>
                          run(async () => {
                            const data = await api("/api/admin/validate", {
                              method: "POST",
                              body: JSON.stringify({ yaml }),
                            });
                            setDraft(data.config);
                            setYaml(null);
                            setReview(undefined);
                          })
                        }
                      >
                        Validate YAML and return to forms
                      </Button>
                    </div>
                  ) : (
                    <>
                      {section === "Connections" && (
                        <>
                          {cards("backends", "Backend")}
                          <h3>Saved credentials</h3>
                          {credentials.map((c) => (
                            <div className="history-row" key={c.id}>
                              <span>{c.label}</span>
                              <Button
                                onClick={() =>
                                  run(async () => {
                                    await api(
                                      "/api/admin/credentials/" + c.id,
                                      { method: "DELETE" },
                                    );
                                    setCredentials(
                                      credentials.filter((x) => x.id !== c.id),
                                    );
                                    setMessage("Credential removed.");
                                  })
                                }
                              >
                                Remove credential
                              </Button>
                            </div>
                          ))}
                        </>
                      )}
                      {section === "Models & Routes" &&
                        cards("routes", "Route")}
                      {section === "Task Categories" &&
                        cards("categories", "Category")}
                      {section === "Classifier" &&
                        fields(
                          formSchema("Classifier"),
                          draft.classifier,
                          (v) => set("classifier", "", v),
                        )}
                      {section === "Limits & Settings" && (
                        <>
                          {fields(formSchema("Limits"), draft.limits, (v) =>
                            set("limits", "", v),
                          )}
                          <h3>Default categories & deployment</h3>
                          {fields(saved.schema, draft, update, [
                            "backends",
                            "routes",
                            "categories",
                            "classifier",
                            "limits",
                            "dashboard",
                          ])}
                          <h3>Web dashboard</h3>
                          {fields(
                            formSchema("Dashboard"),
                            draft.dashboard,
                            (v) => set("dashboard", "", v),
                          )}
                          <p className="muted">
                            Database, Hermes paths and dashboard settings are
                            saved for the next service restart. The dashboard
                            always uses port 3183.
                          </p>
                        </>
                      )}
                    </>
                  )}
                  {section === "Advanced YAML" && (
                    <>
                      <p>
                        Forms and YAML share one draft. Validate before
                        returning to forms.
                      </p>
                      <Button
                        onClick={() =>
                          run(async () => {
                            const r = await api("/api/admin/validate", {
                              method: "POST",
                              body: JSON.stringify({ config: draft }),
                            });
                            setYaml(r.yaml);
                          })
                        }
                      >
                        Generate YAML from forms
                      </Button>
                      <textarea
                        className="yaml-editor"
                        aria-label="Configuration YAML"
                        spellCheck={false}
                        value={yaml ?? saved.yaml}
                        onChange={(e) => {
                          setYaml(e.target.value);
                          setReview(undefined);
                        }}
                      />
                    </>
                  )}
                  {section === "Review & Apply" && (
                    <>
                      <Button disabled={busy} onClick={validate}>
                        Validate & review draft
                      </Button>
                      {review && (
                        <>
                          <p className="notice">
                            {review.changes.length} changed fields.{" "}
                            {review.restart_required.length > 0
                              ? "Restart required: " +
                                review.restart_required.join(", ")
                              : "Routing changes take effect for new requests immediately."}
                          </p>
                          {review.warnings.map((w: any, i: number) => (
                            <p key={i}>
                              {w.path}: {w.message}
                            </p>
                          ))}
                          <div className="scroll">
                            <table>
                              <thead>
                                <tr>
                                  <th>Field</th>
                                  <th>Saved</th>
                                  <th>Draft</th>
                                </tr>
                              </thead>
                              <tbody>
                                {review.changes.map((c: any) => (
                                  <tr key={c.path}>
                                    <td>{c.path}</td>
                                    <td>
                                      <pre>
                                        {JSON.stringify(c.before, null, 2)}
                                      </pre>
                                    </td>
                                    <td>
                                      <pre>
                                        {JSON.stringify(c.after, null, 2)}
                                      </pre>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                          <Button
                            className="primary"
                            disabled={busy || !dirty}
                            onClick={apply}
                          >
                            Apply reviewed configuration
                          </Button>
                        </>
                      )}
                      <h3>Revision history</h3>
                      <Button
                        onClick={() =>
                          run(async () =>
                            setHistory(
                              (await api("/api/admin/history")).revisions,
                            ),
                          )
                        }
                      >
                        Load revisions
                      </Button>
                      {history.map((r) => (
                        <div className="history-row" key={r.id}>
                          <span>
                            {new Date(r.saved_at * 1000).toLocaleString()} ·{" "}
                            {r.revision.slice(0, 8)}
                          </span>
                          <Button
                            onClick={() =>
                              run(async () => {
                                const data = await api(
                                  "/api/admin/history/" + r.id,
                                );
                                setYaml(data.yaml);
                                setReview(undefined);
                                setMessage(
                                  "Revision loaded as a draft. Validate and review before applying.",
                                );
                              })
                            }
                          >
                            Load as draft
                          </Button>
                        </div>
                      ))}
                    </>
                  )}
                </section>
              </div>
              {saved.restart_required.length > 0 && (
                <p className="notice">
                  Saved settings pending restart:{" "}
                  {saved.restart_required.join(", ")}
                </p>
              )}
              <div className="draft-bar">
                <span>{dirty ? "Unsaved changes" : "All changes saved"}</span>
                <div className="button-row">
                  <Button
                    disabled={busy}
                    onClick={() => {
                      if (
                        !dirty ||
                        window.confirm(
                          "Discard this draft and reload the saved configuration?",
                        )
                      )
                        load();
                    }}
                  >
                    Reload saved
                  </Button>
                  <Button
                    className="primary"
                    disabled={busy || !dirty}
                    onClick={validate}
                  >
                    {busy ? "Working…" : "Review changes"}
                  </Button>
                </div>
              </div>
            </>
          )}
        </main>
      )}
    </div>
  );
}
function Credential({
  api,
  onSave,
  onError,
}: {
  api: Api;
  onSave: (c: any) => void;
  onError: (s: string) => void;
}) {
  const [open, toggle] = useState(false),
    [label, setLabel] = useState(""),
    [value, setValue] = useState("");
  return (
    <details open={open} onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>Save a new API key</summary>
      <p>
        Stored separately from configuration. Existing environment variables
        also remain supported.
      </p>
      <div className="field-grid">
        <label>
          Credential label
          <input value={label} onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label>
          API key
          <input
            type="password"
            autoComplete="off"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </label>
      </div>
      <Button
        disabled={!label || !value}
        onClick={async () => {
          try {
            const c = await api("/api/admin/credentials", {
              method: "POST",
              body: JSON.stringify({ label, value }),
            });
            setValue("");
            onSave(c);
            toggle(false);
          } catch (e: any) {
            onError(e.message);
          }
        }}
      >
        Save key
      </Button>
    </details>
  );
}
function ConnectionActions({ api, id, saved, adapter, onError }: any) {
  const [status, setStatus] = useState(""),
    [job, setJob] = useState<any>(),
    [token, setToken] = useState("");
  useEffect(() => {
    if (!job || !["starting", "waiting"].includes(job.status)) return;
    const timer = setInterval(
      () =>
        api("/api/admin/auth-jobs/" + job.id)
          .then(setJob)
          .catch((e: any) => onError(e.message)),
      2000,
    );
    return () => clearInterval(timer);
  }, [job?.id, job?.status]);
  const login = async () => {
    try {
      setJob(
        await api(
          "/api/admin/connections/" + encodeURIComponent(id) + "/login",
          {
            method: "POST",
            body: JSON.stringify({ setup_token: token || undefined }),
          },
        ),
      );
      setToken("");
    } catch (e: any) {
      onError(e.message);
    }
  };
  return (
    <div className="connection-actions">
      <Button
        disabled={!saved}
        onClick={async () => {
          try {
            const r = await api(
              "/api/admin/discovery/" + encodeURIComponent(id),
              { method: "POST" },
            );
            setStatus(
              r.discovery.error ||
                "Discovery requested. Open Model Explorer to see results.",
            );
          } catch (e: any) {
            onError(e.message);
          }
        }}
      >
        Refresh available models
      </Button>
      <span role="status">{status}</span>
      {!saved && (
        <small>
          Save this connection before discovering its account models.
        </small>
      )}
      {["codex", "claude_code", "litellm"].includes(adapter) && (
        <>
          <p className="muted">
            Uses the provider-owned login on the router host. Signing in changes
            that login separately from configuration revisions. Disabling this
            connection preserves host credentials.
          </p>
          {adapter === "claude_code" && (
            <label>
              Claude setup-token
              <input
                type="password"
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </label>
          )}
          <Button
            disabled={
              !saved ||
              ["starting", "waiting"].includes(job?.status) ||
              (adapter === "claude_code" && !token)
            }
            onClick={login}
          >
            {adapter === "claude_code"
              ? "Add setup-token"
              : "Sign in with device code"}
          </Button>
          {job && (
            <div role="status">
              <p>
                Login: {job.status} {job.error}
              </p>
              {job.status === "waiting" && (
                <>
                  <p>
                    <a
                      href={job.verification_uri}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open provider sign-in
                    </a>{" "}
                    · Code <strong>{job.user_code}</strong>
                  </p>
                  <p>
                    Expires{" "}
                    {new Date(job.expires_at * 1000).toLocaleTimeString()}
                  </p>
                </>
              )}
              {["starting", "waiting"].includes(job.status) && (
                <Button
                  onClick={async () =>
                    setJob(
                      await api("/api/admin/auth-jobs/" + job.id, {
                        method: "DELETE",
                      }),
                    )
                  }
                >
                  Cancel login
                </Button>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
function RouteOrder({ value, choices, onChange }: any) {
  const [drag, setDrag] = useState<number | null>(null);
  return (
    <div>
      <h4>Fallback order</h4>
      <ol className="route-order">
        {value.map((r: string, i: number) => (
          <li
            key={r + "-" + i}
            draggable
            onDragStart={() => setDrag(i)}
            onDragOver={(e) => e.preventDefault()}
            onDrop={() => {
              if (drag !== null) onChange(move(value, drag, i));
              setDrag(null);
            }}
          >
            <span>
              {i + 1}. {r}
            </span>
            <div className="button-row">
              <Button
                aria-label={"Move " + r + " up"}
                disabled={i === 0}
                onClick={() => onChange(move(value, i, i - 1))}
              >
                ↑
              </Button>
              <Button
                aria-label={"Move " + r + " down"}
                disabled={i === value.length - 1}
                onClick={() => onChange(move(value, i, i + 1))}
              >
                ↓
              </Button>
              <Button
                aria-label={"Remove " + r}
                onClick={() =>
                  onChange(value.filter((_: any, j: number) => j !== i))
                }
              >
                Remove
              </Button>
            </div>
          </li>
        ))}
      </ol>
      <Select
        label="Add fallback route"
        value=""
        empty
        items={choices.filter((r: string) => !value.includes(r))}
        onChange={(r: string) => r && onChange([...value, r])}
      />
      <p className="muted">
        Subscription-first preserves this order within subscription and metered
        groups. Configured uses this exact order.
      </p>
    </div>
  );
}
function ModelPicker({ api, connection, value, onChange }: any) {
  const [models, setModels] = useState<any[]>([]);
  useEffect(() => {
    let active = true;
    if (connection)
      api("/api/models?connection=" + encodeURIComponent(connection))
        .then((r: any) => active && setModels(r.models))
        .catch(() => {});
    return () => {
      active = false;
    };
  }, [connection]);
  const list = "models-" + React.useId();
  return (
    <label>
      Model ID
      <input
        list={list}
        value={value || ""}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search models or enter an exact ID"
      />
      <datalist id={list}>
        {models.map((m) => (
          <option value={m.id} key={m.id}>
            {m.name}
          </option>
        ))}
      </datalist>
      <small>
        Manual IDs are allowed. Catalog listing does not guarantee access.
      </small>
    </label>
  );
}
function Explorer({
  api,
  editor,
  onError,
}: {
  api: Api;
  editor: boolean;
  onError: (s: string) => void;
}) {
  const [connections, setConnections] = useState<any[]>([]),
    [connection, setConnection] = useState(""),
    [result, setResult] = useState<Data>(),
    [search, setSearch] = useState(""),
    [selected, setSelected] = useState<any[]>([]),
    [detail, setDetail] = useState<any>();
  useEffect(() => {
    api("/api/models/connections")
      .then((r) => {
        setConnections(r.connections);
        setConnection(r.connections[0]?.id || "");
      })
      .catch((e) => onError(e.message));
  }, []);
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const r = await api(
          "/api/models?connection=" + encodeURIComponent(connection),
        );
        if (active) {
          setResult(r);
          timer = setTimeout(
            load,
            r.sources.some((s: any) => s.refreshing) || r.discovery.refreshing
              ? 2000
              : 60000,
          );
        }
      } catch (e: any) {
        if (active) onError(e.message);
      }
    };
    if (connection) load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [connection]);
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
                  : "not fetched"}{" "}
            ·{" "}
            {s.fetched_at
              ? new Date(s.fetched_at * 1000).toLocaleDateString()
              : "not fetched"}
          </span>
        ))}
      </div>
      {selected.length > 0 && (
        <section className="compare">
          <div className="section-title">
            <h2>Compare ({selected.length}/4)</h2>
            <Button onClick={() => setSelected([])}>Clear</Button>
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
      )}
      {detail && (
        <ModelDetail
          api={api}
          editor={editor}
          model={detail}
          onClose={() => setDetail(undefined)}
        />
      )}
      <div className="model-grid">
        {models.map((m: any) => (
          <article className="model-card" key={m.id}>
            <span className="eyebrow">
              {m.protocol} · {m.access.replaceAll("_", " ")}
            </span>
            <h3>{m.name}</h3>
            <code>{m.id}</code>
            <dl>
              <dt>Input / output per 1M</dt>
              <dd>
                {m.pricing.billing === "subscription"
                  ? "Included subject to plan quota"
                  : fmt(m.pricing.input_per_million) +
                    " / " +
                    fmt(m.pricing.output_per_million) +
                    " USD"}
              </dd>
              <dt>Context</dt>
              <dd>{fmt(m.provider_context || m.advertised_context)} tokens</dd>
              <dt>Evidence</dt>
              <dd>{m.benchmarks.length} benchmark records</dd>
            </dl>
            <div className="button-row">
              <Button onClick={() => setDetail(m)}>Model details</Button>
              <Button
                disabled={
                  selected.length === 4 &&
                  !selected.some(
                    (x) => x.id === m.id && x.connection === m.connection,
                  )
                }
                onClick={() => toggle(m)}
              >
                {selected.some(
                  (x) => x.id === m.id && x.connection === m.connection,
                )
                  ? "Remove comparison"
                  : "Compare"}
              </Button>
            </div>
          </article>
        ))}
      </div>
    </>
  );
}
function ModelDetail({ api, editor, model: m, onClose }: any) {
  const [input, setInput] = useState(1000),
    [output, setOutput] = useState(1000),
    [cached, setCached] = useState(0),
    [estimate, setEstimate] = useState<any>();
  return (
    <section className="model-detail">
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
          <a href={m.provenance.source_url} target="_blank" rel="noreferrer">
            Source
          </a>
        )}
      </p>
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
            {(m.architecture?.input_modalities || []).join(", ") || "Unknown"}
          </p>
          <p>
            Parameters: {(m.supported_parameters || []).join(", ") || "Unknown"}
          </p>
          <p>
            Reasoning: {m.reasoning ? JSON.stringify(m.reasoning) : "Unknown"}
          </p>
        </div>
      </div>
      <h3>Cost estimate</h3>
      <p>{m.pricing.note}</p>
      <p>
        Input ${fmt(m.pricing.input_per_million)} · Output $
        {fmt(m.pricing.output_per_million)} · Cache read $
        {fmt(m.pricing.cache_read_per_million)} · Cache write $
        {fmt(m.pricing.cache_write_per_million)} per million tokens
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
                body: JSON.stringify({ connection: m.connection, model: m.id }),
              });
              setEstimate({ note: r.message });
            } catch (e: any) {
              setEstimate({ note: e.message });
            }
          }}
        >
          Run model test (may incur cost)
        </Button>
      )}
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
    </section>
  );
}
const root = createRoot(document.getElementById("portal-root")!);
window.addEventListener("piratemap-session", ((e: CustomEvent) => {
  if (!e.detail) {
    root.render(null);
    delete document.body.dataset.portalView;
    return;
  }
  root.render(
    <App
      key={e.detail.session}
      api={e.detail.api}
      features={e.detail.features}
    />,
  );
}) as EventListener);
