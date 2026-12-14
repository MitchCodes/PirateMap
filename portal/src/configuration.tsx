import { useEffect, useState } from "react";
import { Api, Data, Button, Select, clone, pretty, Notice, useAsk } from "./ui";
import { references, rename } from "./references.js";
import {
  Credential,
  ConnectionActions,
  RouteOrder,
  ModelPicker,
} from "./connection-controls";
export function Configuration({
  api,
  section,
  onSection,
  onDirty,
}: {
  api: Api;
  section: string;
  onSection: (value: string) => void;
  onDirty: (value: boolean) => void;
}) {
  const ask = useAsk();
  const [validationErrors, setValidationErrors] = useState<
    { path: string; message: string }[]
  >([]);
  const [conflict, setConflict] = useState(false);
  const [searches, setSearches] = useState<Record<string, string>>({});
  const [error, setError] = useState(""),
    [message, setMessage] = useState("");
  const [saved, setSaved] = useState<Data>(),
    [draft, setDraft] = useState<Data>(),
    [yaml, setYaml] = useState<string | null>(null),
    [review, setReview] = useState<Data>(),
    [busy, setBusy] = useState(false);
  const setSection = onSection;
  const [activeItems, setActiveItems] = useState<Record<string, string>>({}),
    [credentials, setCredentials] = useState<any[]>([]),
    [history, setHistory] = useState<any[]>([]);
  const dirty =
    !!saved &&
    (yaml !== null
      ? yaml !== saved.yaml
      : JSON.stringify(draft) !== JSON.stringify(saved.defaults));
  const run = async (fn: () => Promise<any>) => {
    setError("");
    setValidationErrors([]);
    setConflict(false);
    setMessage("");
    setBusy(true);
    try {
      return await fn();
    } catch (e: any) {
      setError(e.message);
      setValidationErrors(e.fields || []);
      setConflict(e.status === 409);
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
    load();
  }, []);
  useEffect(() => {
    onDirty(dirty);
  }, [dirty, onDirty]);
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
      setSection("Review & History");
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
      setMessage(
        "Configuration applied. New requests use this revision." +
          (data.restart_required?.length
            ? " Restart required: " + data.restart_required.join(", ")
            : ""),
      );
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
  const fieldPath = (name: string) => {
    const group =
      section === "Connections"
        ? "backends"
        : section === "Routes"
          ? "routes"
          : section === "Categories"
            ? "categories"
            : "";
    if (group)
      return (
        group +
        "." +
        (activeItems[group] && draft?.[group][activeItems[group]]
          ? activeItems[group]
          : Object.keys(draft?.[group] || {})[0]) +
        "." +
        name
      );
    if (section === "Classifier") return "classifier." + name;
    if (Object.hasOwn(draft?.limits || {}, name)) return "limits." + name;
    if (Object.hasOwn(draft?.dashboard || {}, name)) return "dashboard." + name;
    return name;
  };
  const errorFor = (name: string) =>
    validationErrors.find((e) => e.path === fieldPath(name));
  const fieldProps = (name: string) => ({
    "aria-invalid": !!errorFor(name),
    "aria-describedby": errorFor(name) ? "error-" + fieldPath(name) : undefined,
  });
  const renderField = (
    name: string,
    schema: any,
    value: Data,
    change: (x: Data) => void,
  ) => (
    <div
      key={name}
      className={
        ["instructions", "description"].includes(name)
          ? "wide"
          : "field-wrapper"
      }
    >
      {field(name, schema, value?.[name], (v) =>
        change({ ...value, [name]: v }),
      )}
      {errorFor(name) && (
        <p id={"error-" + fieldPath(name)} className="field-error">
          {errorFor(name)?.message}
        </p>
      )}
    </div>
  );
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
          {...fieldProps(name)}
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
            {...fieldProps(name)}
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
            {...fieldProps(name)}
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
            {...fieldProps(name)}
            value={value ?? ""}
            onChange={(e) => change(e.target.value)}
          />
        </label>
      );
    return (
      <label key={name}>
        {pretty(name)}
        <input
          {...fieldProps(name)}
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
  const advancedFields = new Set([
    "max_input_tokens",
    "context_window_tokens",
    "input_per_million",
    "output_per_million",
    "headers",
    "extra_body",
    "timeout_seconds",
    "max_retries",
    "context_safety_margin",
    "context_estimation_buffer_tokens",
    "priority",
    "key_env",
    "max_concurrency",
    "requests_per_minute",
    "tokens_per_minute",
  ]);
  const fields = (
    schema: any,
    value: Data,
    change: (x: Data) => void,
    skip: string[] = [],
  ) => (
    <>
      <div className="field-grid">
        {Object.entries(schema?.properties || {})
          .filter(([key]) => !skip.includes(key) && !advancedFields.has(key))
          .map(([key, s]) => renderField(key, s, value, change))}
      </div>
      {Object.keys(schema?.properties || {}).some(
        (key) => !skip.includes(key) && advancedFields.has(key),
      ) && (
        <details
          open={
            validationErrors.some((e) =>
              advancedFields.has(e.path.split(".").at(-1)!),
            ) || undefined
          }
        >
          <summary>Advanced parameters</summary>
          <div className="field-grid">
            {Object.entries(schema?.properties || {})
              .filter(([key]) => !skip.includes(key) && advancedFields.has(key))
              .map(([key, s]) => renderField(key, s, value, change))}
          </div>
        </details>
      )}
    </>
  );
  const editName = async (group: string, id: string) => {
    const name = await ask({
      title: "Rename item",
      description: "All configuration references will be updated.",
      initial: id,
      action: "Rename item",
    });
    if (name)
      try {
        update(rename(draft, group, id, name));
        setActiveItems({ ...activeItems, [group]: name });
      } catch (e: any) {
        setError(e.message);
      }
  };
  const duplicate = async (group: string, id: string) => {
    const name = await ask({
      title: "Duplicate item",
      initial: id + "-copy",
      action: "Create copy",
    });
    if (name) {
      if (draft?.[group][name]) return setError("That name already exists.");
      const c = clone(draft);
      c[group][name] = clone(c[group][id]);
      update(c);
      setActiveItems({ ...activeItems, [group]: name });
    }
  };
  const remove = async (group: string, id: string) => {
    const refs = references(draft, group, id);
    if (refs.length)
      return setError(
        "This item is used by: " +
          refs.join(", ") +
          ". Update those references first.",
      );
    if (
      !(await ask({
        title: "Delete " + id,
        description:
          "This removes the item from your draft. Apply the draft to activate the change.",
        confirm: true,
        action: "Delete item",
      }))
    )
      return;
    const c = clone(draft);
    delete c[group][id];
    update(c);
  };
  const add = async (group: string) => {
    const id = await ask({
      title:
        "Add " +
        (group === "backends"
          ? "connection"
          : group === "routes"
            ? "route"
            : "category"),
      action: "Create item",
    });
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
        <Button onClick={() => add(group)}>
          + Add {group === "backends" ? "connection" : type.toLowerCase()}
        </Button>
      </div>
      <div className="item-workspace">
        <div className="item-list">
          <label>
            Search {group === "backends" ? "connections" : group}
            <input
              type="search"
              value={searches[group] || ""}
              onChange={(e) =>
                setSearches({ ...searches, [group]: e.target.value })
              }
            />
          </label>
          <div
            className="item-buttons"
            role="group"
            aria-label={type + " selection"}
          >
            {Object.keys(draft?.[group] || {})
              .filter((id) =>
                id
                  .toLowerCase()
                  .includes((searches[group] || "").toLowerCase()),
              )
              .map((id) => (
                <Button
                  key={id}
                  aria-pressed={
                    id ===
                    (activeItems[group] && draft?.[group][activeItems[group]]
                      ? activeItems[group]
                      : Object.keys(draft?.[group] || {})[0])
                  }
                  onClick={() =>
                    setActiveItems({ ...activeItems, [group]: id })
                  }
                >
                  {id}
                </Button>
              ))}
          </div>
        </div>
        <div className="item-form">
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
                      <Button onClick={() => editName(group, id)}>
                        Rename
                      </Button>
                      <Button onClick={() => duplicate(group, id)}>
                        Duplicate
                      </Button>
                      <Button onClick={() => remove(group, id)}>Delete</Button>
                    </div>
                  </div>
                  {group === "routes" && (
                    <>
                      <div className="field-grid">
                        {renderField(
                          "backend",
                          formSchema(type).properties.backend,
                          item,
                          (v) => set(group, id, v),
                        )}
                      </div>
                      <ModelPicker
                        api={api}
                        connection={item.backend}
                        value={item.model}
                        error={errorFor("model")?.message}
                        onChange={(v: string) =>
                          set(group, id, { ...item, model: v })
                        }
                      />
                    </>
                  )}
                  {fields(
                    formSchema(type),
                    item,
                    (v) => set(group, id, v),
                    group === "backends"
                      ? ["credential_ref"]
                      : group === "routes"
                        ? ["model", "backend"]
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
        </div>
      </div>
    </>
  );
  return (
    <div className="configuration-page">
      {validationErrors.length > 0 && (
        <Notice error>
          <strong>Check these configuration fields</strong>
          <ul>
            {validationErrors.map((e) => (
              <li key={e.path}>
                <code>{e.path}</code>: {e.message}
              </li>
            ))}
          </ul>
        </Notice>
      )}
      {conflict && (
        <Notice error>
          Your draft is preserved. Another revision was saved while you were
          editing. Copy your draft from Advanced YAML, then reload the saved
          configuration and review your changes again.
        </Notice>
      )}

      {error && (
        <p role="alert" className="notice error">
          {error}
          {!saved && (
            <Button onClick={load} disabled={busy}>
              Retry configuration
            </Button>
          )}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {draft && saved && (
        <>
          <div className="editor-layout">
            <aside>
              {[
                "Connections",
                "Routes",
                "Categories",
                "Classifier",
                "Limits & Settings",
                "Advanced YAML",
                "Review & History",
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
              !["Advanced YAML", "Review & History"].includes(section) ? (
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
                                await api("/api/admin/credentials/" + c.id, {
                                  method: "DELETE",
                                });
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
                  {section === "Routes" && cards("routes", "Route")}
                  {section === "Categories" && cards("categories", "Category")}
                  {section === "Classifier" &&
                    fields(formSchema("Classifier"), draft.classifier, (v) =>
                      set("classifier", "", v),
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
                      {fields(formSchema("Dashboard"), draft.dashboard, (v) =>
                        set("dashboard", "", v),
                      )}
                      <p className="muted">
                        Database, Hermes paths and dashboard settings are saved
                        for the next service restart. The dashboard always uses
                        port 3183.
                      </p>
                    </>
                  )}
                </>
              )}
              {section === "Advanced YAML" && (
                <>
                  <p>
                    Forms and YAML share one draft. Validate before returning to
                    forms.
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
              {section === "Review & History" && (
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
                      <ReviewDiff changes={review.changes} />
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
                        setHistory((await api("/api/admin/history")).revisions),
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
                onClick={async () => {
                  if (
                    !dirty ||
                    (await ask({
                      title: "Discard draft",
                      description:
                        "Reload the saved configuration and discard unsaved edits?",
                      confirm: true,
                      action: "Discard draft",
                    }))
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
      {!saved && !error && <p role="status">Loading configuration…</p>}
    </div>
  );
}

function ReviewDiff({ changes }: { changes: Data[] }) {
  const groups = new Map<string, Data[]>();
  for (const change of changes) {
    const key = change.path.split(".")[0];
    groups.set(key, [...(groups.get(key) || []), change]);
  }
  return (
    <div className="review-groups">
      {[...groups].map(([group, items]) => (
        <details key={group} open>
          <summary>
            {group === "backends" ? "Connections" : pretty(group)} ·{" "}
            {items.length} changes
          </summary>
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
                {items.map((item) => (
                  <tr key={item.path}>
                    <td>{item.path}</td>
                    <td>
                      <pre>{JSON.stringify(item.before, null, 2)}</pre>
                    </td>
                    <td>
                      <pre>{JSON.stringify(item.after, null, 2)}</pre>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ))}
    </div>
  );
}
