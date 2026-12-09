import { useEffect, useRef, useState } from "react";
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
  return (
    <div className="relative ml-auto">
      <Button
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
      {open ? (
        <section className="absolute right-0 top-8 z-50 w-[min(92vw,28rem)] rounded-md border border-line bg-surface p-3 text-xs shadow-xl" aria-label="Runtime identity">
          <h2 className="mb-2 font-semibold">Running build identity</h2>
          <dl className="grid grid-cols-[6rem_1fr] gap-x-2 gap-y-1">
            <dt>UI revision</dt><dd className="break-all">{ui?.revision ?? __SIGMARAIL_BUILD__.revision}</dd>
            <dt>UI branch</dt><dd className="break-all">{ui?.branch ?? __SIGMARAIL_BUILD__.branch}</dd>
            <dt>UI source</dt><dd className="break-all">{ui?.source_tree ?? __SIGMARAIL_BUILD__.source_tree}</dd>
            <dt>UI process</dt><dd className="break-all">{formatUiProcess(ui?.process)}</dd>
            <dt>UI cwd</dt><dd className="break-all">{ui?.process.cwd ?? "not reported by static server"}</dd>
            <dt>Browser URL</dt><dd className="break-all">{ui?.browser_origin ?? window.location.origin}</dd>
            <dt>UI dirty</dt><dd>{ui?.dirty === undefined ? "not reported" : ui.dirty ? "yes (tracked source changes)" : "no"}</dd>
            <dt>API revision</dt><dd className="break-all">{api?.revision ?? error ?? "Checking…"}</dd>
            <dt>API branch</dt><dd className="break-all">{api?.branch ?? "—"}</dd>
            <dt>API source</dt><dd className="break-all">{api?.source_tree ?? "—"}</dd>
            <dt>API container</dt><dd className="break-all">{api?.container ?? "—"}</dd>
            <dt>API image</dt>
            <dd className="break-all">{api?.image && api.image !== "unknown" ? api.image : "not reported"}</dd>
            <dt>API ports</dt><dd>{api ? `${api.ports.published} → ${api.ports.container}` : "—"}</dd>
            <dt>Tailscale</dt><dd className="break-all">{api ? `${api.tailscale.host}:${api.tailscale.port} → ${api.tailscale.target}` : "—"}</dd>
            {ui ? <><dt>Serve config</dt><dd className="break-all"><pre className="max-h-24 overflow-auto whitespace-pre-wrap">{JSON.stringify(ui.tailscale, null, 2)}</pre></dd></> : null}
            <dt>Status</dt>
            <dd>
              {error
                ? "Runtime identity unavailable"
                : !api || !ui
                  ? "Checking runtime identities"
                  : !identityKnown
                    ? "Build identity metadata is incomplete"
                    : differ
                      ? "UI and API run different branches"
                      : sameRevision
                        ? "UI and API run the same build"
                        : "Same branch; the UI is at a different revision than the API's last rebuild"}
            </dd>
          </dl>
        </section>
      ) : null}
    </div>
  );
}
