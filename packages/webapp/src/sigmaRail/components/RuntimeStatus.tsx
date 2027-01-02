import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "@sb/webapp-core/components/ui/button";
import { useCommonQuery } from "@sb/webapp-api-client/providers";
import { authenticatedFetch } from "../api/authenticatedFetch";

type BuildIdentity = { revision: string; branch: string; source_tree: string };
type UiRuntimeIdentity = BuildIdentity & {
  dirty?: boolean;
  process: {
    container?: string;
    container_port?: string | number;
    published_port?: string | number;
    pid?: number;
    cwd?: string;
    port?: number | null;
  };
  browser_origin?: string | null;
  tailscale: unknown;
};
type ApiIdentity = BuildIdentity & {
  container: string;
  image: string;
  ports: { container: string; published: string };
  tailscale: { host: string; port: string; target: string };
};

declare const __SIGMARAIL_BUILD__: BuildIdentity;

/** A revision at 8 characters; the full hash is its tooltip. */
function Revision({ value }: { value: string }) {
  return <span title={value} className="font-mono">{value === "unknown" ? value : value.slice(0, 8)}</span>;
}

/** A path that wraps only after a "/", never mid-name. */
function PathText({ value }: { value: string }) {
  const parts = value.split("/");
  return (
    <span className="break-normal">
      {parts.map((part, i) => (
        <span key={i}>
          {part}
          {i < parts.length - 1 ? <>/<wbr /></> : null}
        </span>
      ))}
    </span>
  );
}

function formatUiProcess(process?: UiRuntimeIdentity["process"]): string {
  if (!process) return "—";
  if (process.container) {
    return `${process.container} · port ${process.published_port ?? "unknown"} → ${process.container_port ?? "unknown"}`;
  }
  if (process.pid !== undefined) return `PID ${process.pid} · port ${process.port ?? "unknown"}`;
  return "—";
}

/**
 * The running build's identity, for operators (#715 C9). It is read once on load. Only the branch
 * decides the warning: on 4300 the UI runs ahead of the API's last rebuild on the same branch,
 * which is normal and reads as a quiet "Build". The panel lists both revisions and sources.
 */
export function RuntimeStatus() {
  const [open, setOpen] = useState(false);
  const [api, setApi] = useState<ApiIdentity | null>(null);
  const [ui, setUi] = useState<UiRuntimeIdentity | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Read only once the signed-in user is known. On load the user query may be refreshing an
  // expired access token; a second request refreshing at the same moment reuses the refresh token
  // that the first just rotated out, fails, and signs the user out.
  const { data: common } = useCommonQuery();
  const signedIn = Boolean((common?.currentUser as { id?: string } | null | undefined)?.id);
  const asked = useRef(false);
  useEffect(() => {
    if (!signedIn || asked.current) return;
    asked.current = true;
    let current = true;
    const fetchIdentity = async <T,>(url: string) => {
      const response = await authenticatedFetch(url, { headers: { Accept: "application/json" } });
      if (!response.ok) throw new Error(`${url} returned HTTP ${response.status}`);
      return response.json() as Promise<T>;
    };
    Promise.all([
      fetchIdentity<ApiIdentity>("/api/runtime/identity"),
      fetchIdentity<UiRuntimeIdentity>("/runtime/identity"),
    ])
      .then(([apiIdentity, uiIdentity]) => {
        if (current) { setApi(apiIdentity); setUi(uiIdentity); setError(null); }
      })
      .catch((reason: unknown) => { if (current) setError(reason instanceof Error ? reason.message : "Runtime identity unavailable"); });
    return () => { current = false; };
  }, [signedIn]);

  const identityKnown = Boolean(api?.branch && ui?.branch && api.branch !== "unknown" && ui.branch !== "unknown");
  const differ = identityKnown && api!.branch !== ui!.branch;
  const sameRevision = Boolean(api && ui && api.revision === ui.revision);
  const status = error
    ? "Runtime identity unavailable"
    : !api || !ui
      ? "Checking runtime identities"
      : !identityKnown
        ? "Build identity metadata is incomplete"
        : differ
          ? "UI and API run different branches"
          : sameRevision
            ? "UI and API run the same build"
            : "Same branch; the UI is at a different revision than the API's last rebuild";

  // The panel closes on Escape, a click outside it, or its ✕, as well as on the button (#688 review).
  // Its Escape comes first, so an open Learn sidecar stays open.
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      buttonRef.current?.focus();
    };
    const onPointer = (event: PointerEvent) => {
      const target = event.target instanceof Node ? event.target : null;
      if (target && !rootRef.current?.contains(target) && !panelRef.current?.contains(target)) setOpen(false);
    };
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointer, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointer, true);
    };
  }, [open]);

  const close = () => {
    setOpen(false);
    buttonRef.current?.focus();
  };
  return (
    <div ref={rootRef} className="relative ml-auto">
      <Button
        ref={buttonRef}
        type="button"
        variant="ghost"
        size="sm"
        data-testid="runtime-status"
        className={differ ? "h-7 px-2 text-[11px] font-semibold text-danger" : "h-7 px-2 text-[11px] text-ink-faint"}
        aria-label={differ ? "UI and API builds differ: show both" : "Build identity"}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        {differ ? "UI and API builds differ" : "Build"}
      </Button>
      {/* A sheet at the window's bottom right, so it never covers the page header's Save and Run
          backtest. It's portaled: the top bar's backdrop blur would otherwise anchor "fixed" to the bar. */}
      {open ? createPortal(
        <section ref={panelRef} className="fixed bottom-3 right-3 z-50 max-h-[70vh] w-[min(92vw,28rem)] overflow-y-auto rounded-md border border-line bg-surface p-3 text-xs shadow-xl" aria-label="Runtime identity">
          <div className="mb-2 flex items-start gap-2">
            <h2 className="flex-1 font-semibold text-heading">Running build identity</h2>
            <button
              type="button"
              aria-label="Close build identity"
              onClick={close}
              className="-mr-1 -mt-1 inline-flex h-6 w-6 items-center justify-center rounded text-ink-muted hover:bg-surface-sunk hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              ✕
            </button>
          </div>
          <p data-testid="runtime-status-line" className={differ ? "mb-2 font-semibold text-danger" : "mb-2 font-semibold"}>
            {status}
          </p>
          <dl className="grid grid-cols-[6rem_1fr] gap-x-2 gap-y-1">
            <dt>UI revision</dt><dd><Revision value={ui?.revision ?? __SIGMARAIL_BUILD__.revision} /></dd>
            <dt>UI branch</dt><dd className="break-words">{ui?.branch ?? __SIGMARAIL_BUILD__.branch}</dd>
            <dt>UI source</dt><dd><PathText value={ui?.source_tree ?? __SIGMARAIL_BUILD__.source_tree} /></dd>
            <dt>UI process</dt><dd className="break-words">{formatUiProcess(ui?.process)}</dd>
            <dt>UI cwd</dt><dd><PathText value={ui?.process.cwd ?? "not reported by static server"} /></dd>
            <dt>Browser URL</dt><dd><PathText value={ui?.browser_origin ?? window.location.origin} /></dd>
            <dt>UI dirty</dt><dd>{ui?.dirty === undefined ? "not reported" : ui.dirty ? "yes (tracked source changes)" : "no"}</dd>
            <dt>API revision</dt><dd>{api ? <Revision value={api.revision} /> : (error ?? "Checking…")}</dd>
            <dt>API branch</dt><dd className="break-words">{api?.branch ?? "—"}</dd>
            <dt>API source</dt><dd><PathText value={api?.source_tree ?? "—"} /></dd>
            <dt>API container</dt><dd className="break-words">{api?.container ?? "—"}</dd>
            <dt>API image</dt>
            <dd><PathText value={api?.image && api.image !== "unknown" ? api.image : "not reported"} /></dd>
            <dt>API ports</dt><dd>{api ? `${api.ports.published} → ${api.ports.container}` : "—"}</dd>
            <dt>Tailscale</dt><dd className="break-words">{api ? `${api.tailscale.host}:${api.tailscale.port} → ${api.tailscale.target}` : "—"}</dd>
          </dl>
          {ui ? (
            <details className="mt-2">
              <summary className="cursor-pointer text-ink-muted">Serve config</summary>
              <pre className="mt-1 max-h-32 overflow-auto whitespace-pre-wrap break-all">{JSON.stringify(ui.tailscale, null, 2)}</pre>
            </details>
          ) : null}
        </section>,
        document.body,
      ) : null}
    </div>
  );
}
