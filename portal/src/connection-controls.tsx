import React, { useEffect, useState } from "react";
import { Api, Button, Select } from "./ui";
import { move } from "./references.js";
export function Credential({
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
    [value, setValue] = useState(""),
    [saving, setSaving] = useState(false);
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
        disabled={saving || !label || !value}
        onClick={async () => {
          setSaving(true);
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
          } finally {
            setSaving(false);
          }
        }}
      >
        Save key
      </Button>
    </details>
  );
}
export function ConnectionActions({ api, id, saved, adapter, onError }: any) {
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
                "Discovery requested. Open Models to see results.",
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
                  onClick={async () => {
                    try {
                      setJob(
                        await api("/api/admin/auth-jobs/" + job.id, {
                          method: "DELETE",
                        }),
                      );
                    } catch (e: any) {
                      onError(e.message);
                    }
                  }}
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
export function RouteOrder({ value, choices, onChange }: any) {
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
export function ModelPicker({ api, connection, value, onChange, error }: any) {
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
        aria-label="Model ID"
        aria-invalid={!!error}
        aria-describedby={error ? list + "-error" : undefined}
        value={value || ""}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search models or enter an exact ID"
      />
      {error && (
        <small className="field-error" id={list + "-error"}>
          {error}
        </small>
      )}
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
