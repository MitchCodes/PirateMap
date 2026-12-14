import React, {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
export type Data = Record<string, any>;
export type Api = (path: string, options?: RequestInit) => Promise<any>;
export const clone = (value: any) => structuredClone(value);
export const pretty = (value: string) =>
  value.replaceAll("_", " ").replace(/^./, (s) => s.toUpperCase());
export const fmt = (value: any) =>
  value == null
    ? "Unknown"
    : typeof value === "number"
      ? value.toLocaleString(undefined, { maximumFractionDigits: 6 })
      : String(value);
export const money = (value: any) =>
  value == null
    ? "Unknown"
    : "$" +
      Number(value).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 6,
      });
export const stamp = (value: number) =>
  new Date(value * 1000).toISOString().replace("T", " ").slice(0, 19);
export function Button({
  children,
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={"btn " + className} {...props}>
      {children}
    </button>
  );
}
export function Select({
  label,
  value,
  items,
  onChange,
  empty = false,
  emptyLabel = "None",
  ...props
}: any) {
  return (
    <label>
      {label}
      <select
        {...props}
        aria-label={label}
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
      >
        {empty && <option value="">{emptyLabel}</option>}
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
export function Status({ value }: { value: string }) {
  return (
    <span className={"status status-" + value.replaceAll("_", "-")}>
      <span aria-hidden="true" className="status-dot" />
      {pretty(value)}
    </span>
  );
}
export function Notice({
  error,
  children,
}: {
  error?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      className={"notice" + (error ? " error" : "")}
      role={error ? "alert" : "status"}
    >
      {children}
    </div>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="empty-state">
      <h3>{title}</h3>
      {children && <p>{children}</p>}
    </div>
  );
}
export function Dialog({
  title,
  children,
  onClose,
  panel = false,
}: {
  title: string;
  children: React.ReactNode;
  onClose: () => void;
  panel?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement;
    const dialog = ref.current!;
    dialog.showModal();
    const cancel = (e: Event) => {
      e.preventDefault();
      close.current();
    };
    dialog.addEventListener("cancel", cancel);
    return () => {
      dialog.removeEventListener("cancel", cancel);
      dialog.close();
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  return createPortal(
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      className={panel ? "detail-drawer" : "app-dialog"}
    >
      <header className="dialog-header">
        <h2 id={titleId}>{title}</h2>
        <Button aria-label={"Close " + title} onClick={onClose}>
          Close
        </Button>
      </header>
      <div className="dialog-body">{children}</div>
    </dialog>,
    document.body,
  );
}
type Ask = {
  title: string;
  description?: string;
  initial?: string;
  confirm?: boolean;
  action?: string;
};
const DialogContext = createContext<(options: Ask) => Promise<string | null>>(
  async () => null,
);
export const useAsk = () => useContext(DialogContext);
export function DialogProvider({ children }: { children: React.ReactNode }) {
  const [request, setRequest] = useState<
    (Ask & { resolve: (value: string | null) => void }) | null
  >(null);
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const ask = (options: Ask) =>
    new Promise<string | null>((resolve) => {
      setValue(options.initial || "");
      setError("");
      setRequest({ ...options, resolve });
    });
  const finish = (result: string | null) => {
    request?.resolve(result);
    setRequest(null);
  };
  return (
    <DialogContext.Provider value={ask}>
      {children}
      {request && (
        <Dialog title={request.title} onClose={() => finish(null)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (
                !request.confirm &&
                !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$/.test(value.trim())
              ) {
                setError(
                  "Use 1–80 letters, numbers, dots, dashes or underscores.",
                );
                return;
              }
              finish(request.confirm ? "confirmed" : value.trim());
            }}
          >
            {request.description && <p>{request.description}</p>}
            {!request.confirm && (
              <label>
                Name
                <input
                  autoFocus
                  value={value}
                  onChange={(e) => setValue(e.target.value)}
                  aria-invalid={!!error}
                  aria-describedby={error ? "name-error" : undefined}
                />
              </label>
            )}
            {error && (
              <p id="name-error" className="field-error" role="alert">
                {error}
              </p>
            )}
            <div className="dialog-actions">
              <Button onClick={() => finish(null)}>Cancel</Button>
              <button type="submit" className="btn primary">
                {request.action || "Save name"}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </DialogContext.Provider>
  );
}
