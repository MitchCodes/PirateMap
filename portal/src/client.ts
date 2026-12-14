import type { Api } from "./ui";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public fields: { path: string; message: string }[] = [],
  ) {
    super(message);
  }
}
export function createClient(key: string, unauthorized: () => void) {
  const lifetime = new AbortController();
  const api: Api = async (path, options = {}) => {
    const signal = options.signal
      ? AbortSignal.any([lifetime.signal, options.signal])
      : lifetime.signal;
    const response = await fetch(path, {
      ...options,
      signal,
      headers: {
        ...Object.fromEntries(new Headers(options.headers)),
        Authorization: "Bearer " + key,
        "Content-Type": "application/json",
      },
    });
    if (response.status === 401) {
      unauthorized();
      throw new ApiError(
        "Your session expired. Enter the dashboard key again.",
        401,
      );
    }
    const result = await response.json().catch(() => ({}));
    if (!response.ok)
      throw new ApiError(
        typeof result.error === "string"
          ? result.error
          : typeof result.detail === "string"
            ? result.detail
            : "The request could not be completed.",
        response.status,
        result.fields || [],
      );
    return result;
  };
  return {
    api,
    close: () => lifetime.abort(),
    events: (refresh: () => void, status: (value: string) => void) => {
      const controller = new AbortController();
      const signal = AbortSignal.any([lifetime.signal, controller.signal]);
      const delay = (ms: number) =>
        new Promise<void>((resolve) => {
          const stop = () => {
            clearTimeout(timer);
            signal.removeEventListener("abort", stop);
            resolve();
          };
          const timer = setTimeout(stop, ms);
          signal.addEventListener("abort", stop, { once: true });
        });
      void (async () => {
        let backoff = 1000;
        while (!signal.aborted) {
          let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
          try {
            status("connecting");
            const response = await fetch("/api/events", {
              headers: { Authorization: "Bearer " + key },
              signal,
            });
            if (response.status === 401) {
              unauthorized();
              return;
            }
            if (!response.ok || !response.body)
              throw Error("Stream unavailable");
            status("live");
            backoff = 1000;
            reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            while (!signal.aborted) {
              let timer: ReturnType<typeof setTimeout> | undefined;
              const part = await Promise.race([
                reader.read(),
                new Promise<never>((_, reject) => {
                  timer = setTimeout(
                    () => reject(Error("Heartbeat timeout")),
                    35000,
                  );
                }),
              ]).finally(() => clearTimeout(timer));
              if (part.done) break;
              buffer += decoder
                .decode(part.value, { stream: true })
                .replaceAll("\r\n", "\n");
              let cut: number;
              while ((cut = buffer.indexOf("\n\n")) !== -1) {
                buffer = buffer.slice(cut + 2);
                refresh();
              }
            }
          } catch {
            if (signal.aborted) return;
          } finally {
            await reader?.cancel().catch(() => {});
          }
          if (!signal.aborted) {
            status("reconnecting");
            await delay(backoff);
            backoff = Math.min(backoff * 2, 10000);
          }
        }
      })();
      return () => controller.abort();
    },
  };
}
