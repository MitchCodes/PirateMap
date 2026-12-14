import { useEffect, useRef, useState } from "react";
import { createClient } from "./client";
import {
  Button,
  Data,
  Dialog,
  DialogProvider,
  Notice,
  Status,
  useAsk,
} from "./ui";
import { Traffic } from "./traffic";
import { Models } from "./models";
import { Configuration } from "./configuration";
type Session = { client: ReturnType<typeof createClient>; features: Data };
export function App({ initialKey = "" }: { initialKey?: string }) {
  const [session, setSession] = useState<Session>();
  const [key, setKey] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const current = useRef<ReturnType<typeof createClient> | undefined>(
    undefined,
  );
  const signOut = () => {
    current.current?.close();
    current.current = undefined;
    setSession(undefined);
    setKey("");
  };
  const connect = async (value: string) => {
    signOut();
    setBusy(true);
    setError("");
    const client = createClient(value, () => {
      if (current.current === client) {
        signOut();
        setError("Your session ended. Enter the dashboard key to reconnect.");
      }
    });
    current.current = client;
    try {
      const features = await client.api("/api/features");
      if (current.current === client) setSession({ client, features });
    } catch (e: any) {
      if (e.name !== "AbortError") setError(e.message);
      client.close();
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (initialKey) void connect(initialKey);
    return () => current.current?.close();
  }, []);
  return (
    <DialogProvider>
      {session ? (
        <Console session={session} signOut={signOut} />
      ) : (
        <main className="login-page">
          <div className="login-brand">
            PirateMap<span>Routing console</span>
          </div>
          <form
            className="login-form"
            onSubmit={(e) => {
              e.preventDefault();
              void connect(key);
              setKey("");
            }}
          >
            <h1>Connect to PirateMap</h1>
            <p>
              Inspect requests, compare models, and manage your routing
              configuration.
            </p>
            <label>
              Dashboard key
              <input
                type="password"
                autoComplete="off"
                required
                minLength={24}
                value={key}
                onChange={(e) => setKey(e.target.value)}
              />
            </label>
            {error && <Notice error>{error}</Notice>}
            <button className="btn primary" disabled={busy}>
              {busy ? "Connecting…" : "Connect dashboard"}
            </button>
            <small>
              Your key stays in this tab’s memory. Reloading signs you out.
            </small>
          </form>
        </main>
      )}
    </DialogProvider>
  );
}
const sections = [
  "Connections",
  "Routes",
  "Categories",
  "Classifier",
  "Limits & Settings",
  "Advanced YAML",
  "Review & History",
];
const slug = (value: string) =>
  value.toLowerCase().replaceAll(" & ", "-").replaceAll(" ", "-");
function Console({
  session,
  signOut,
}: {
  session: Session;
  signOut: () => void;
}) {
  const { client, features } = session;
  const [hash, setHash] = useState(location.hash || "#/traffic");
  const [tick, setTick] = useState(0);
  const [status, setStatus] = useState("connecting");
  const [collapsed, setCollapsed] = useState(false);
  const [menu, setMenu] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const ask = useAsk();
  const path = hash.split("?")[0].split("/");
  const view =
    path[1] === "models" && features.model_explorer
      ? "models"
      : path[1] === "configuration" && features.editor
        ? "configuration"
        : "traffic";
  const visited = useRef(new Set(["traffic"]));
  visited.current.add(view);
  const last = useRef<Record<string, string>>({
    traffic: "#/traffic",
    models: "#/models",
    configuration: "#/configuration/connections",
  });
  last.current[view] = hash;
  const section =
    sections.find(
      (x) => slug(x) === last.current.configuration.split("/")[2],
    ) || "Connections";
  const navigate = (next: string) => {
    location.hash = next;
  };
  useEffect(() => {
    const change = () => {
      setHash(location.hash || "#/traffic");
      setMenu(false);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(
    () => client.events(() => setTick((n) => n + 1), setStatus),
    [client],
  );
  useEffect(() => {
    document.title = "PirateMap · " + view[0].toUpperCase() + view.slice(1);
  }, [view]);
  const links = (
    <nav aria-label="Main navigation">
      {[
        "traffic",
        ...(features.model_explorer ? ["models"] : []),
        ...(features.editor ? ["configuration"] : []),
      ].map((item, i) => (
        <a
          href={last.current[item]}
          key={item}
          aria-current={view === item ? "page" : undefined}
          aria-label={item[0].toUpperCase() + item.slice(1)}
        >
          <span className="nav-symbol" aria-hidden="true">
            {["↗", "◈", "⚙"][i]}
          </span>
          <span className="nav-label">
            {item[0].toUpperCase() + item.slice(1)}
          </span>
          {item === "configuration" && dirty && (
            <span aria-label="Unsaved changes" className="draft-dot" />
          )}
        </a>
      ))}
    </nav>
  );
  return (
    <div
      className={"app-shell portal" + (collapsed ? " sidebar-collapsed" : "")}
    >
      <a
        className="skip-link"
        href="#main-content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        Skip to content
      </a>
      <aside className="sidebar">
        <a className="brand" href="#/traffic">
          P<span className="nav-label">irateMap</span>
        </a>
        {links}
        <Button
          className="collapse-nav"
          onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
        >
          {collapsed ? "→" : "← Collapse"}
        </Button>
      </aside>
      <div className="app-workspace">
        <header className="app-header">
          <Button
            className="mobile-menu"
            onClick={() => setMenu(true)}
            aria-expanded={menu}
          >
            Menu
          </Button>
          <span className="breadcrumb">
            PirateMap / <strong>{view[0].toUpperCase() + view.slice(1)}</strong>
          </span>
          <div className="header-actions">
            <Status value={status} />
            <Button
              onClick={async () => {
                if (
                  !dirty ||
                  (await ask({
                    title: "Discard unsaved changes?",
                    description:
                      "Signing out discards your configuration draft.",
                    confirm: true,
                    action: "Discard and sign out",
                  }))
                )
                  signOut();
              }}
            >
              Sign out
            </Button>
          </div>
        </header>
        <main
          id="main-content"
          tabIndex={-1}
          className={"app-content view-" + view}
        >
          {error && (
            <Notice error>
              {error}
              <Button onClick={() => setError("")}>Dismiss error</Button>
            </Notice>
          )}
          <div hidden={view !== "traffic"}>
            <Traffic
              api={client.api}
              tick={tick}
              active={view === "traffic"}
              hash={last.current.traffic}
              navigate={navigate}
            />
          </div>
          {visited.current.has("models") && (
            <div hidden={view !== "models"}>
              <div className="page-heading">
                <h1>Models</h1>
                <p>Choose models with evidence.</p>
              </div>
              <Models
                visible={view === "models"}
                api={client.api}
                editor={features.editor}
                onError={setError}
              />
            </div>
          )}
          {visited.current.has("configuration") && (
            <div hidden={view !== "configuration"}>
              <div className="page-heading">
                <h1>Configuration</h1>
                <p>Connect providers and define how requests are routed.</p>
              </div>
              <Configuration
                api={client.api}
                section={section}
                onSection={(s) => navigate("#/configuration/" + slug(s))}
                onDirty={setDirty}
              />
            </div>
          )}
        </main>
      </div>
      {menu && (
        <Dialog title="Navigation" onClose={() => setMenu(false)}>
          {links}
        </Dialog>
      )}
    </div>
  );
}
