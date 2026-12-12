import { server } from "@sb/webapp-api-client/tests/mocks/server";
import { LocalesProvider } from "@sb/webapp-core/providers";
import { useLocales } from "@sb/webapp-core/hooks";
import { act, render, screen, waitFor } from "@testing-library/react";
import { rest } from "msw";
import { MemoryRouter, Outlet, Route, Routes, useLocation } from "react-router-dom";

import { LANG_PREFIX, TENANT_PREFIX } from "../../app/config/routes";
import { useRouteLanguage } from "../../app/providers/validRoutesProvider/useRouteLanguage";
import { tabForPath } from "../routes";

// #1087: an address whose first segment is not a language Studio offers (/false/strategies)
// was kept as the language, stored, and read as the page name, so Studio showed the Screener
// with every link under /false/. Such an address goes to the same page under the default
// language. Only the network (the available-locales request, through msw) is mocked.

type LocaleRow = { code: string; is_default: boolean; is_active: boolean };

const row = (code: string, isDefault = false): LocaleRow => ({ code, is_default: isDefault, is_active: true });

/** The locales request answers `rows`, or fails; "pending" holds it until `release(rows)`. */
function mockLocalesApi(answer: LocaleRow[] | "fail" | "pending") {
  let release: (rows: LocaleRow[]) => void = () => undefined;
  const held = new Promise<LocaleRow[]>((resolve) => (release = resolve));
  let requests = 0;
  server.use(
    rest.get("*/locales/", async (_req, res, ctx) => {
      requests += 1;
      if (answer === "fail") return res(ctx.status(503));
      const rows = answer === "pending" ? await held : answer;
      return res(ctx.status(200), ctx.json(rows));
    }),
  );
  return { requests: () => requests, release };
}

/** Every address the shell rendered at, in order. */
let navigations: string[] = [];

const Shell = () => {
  const language = useRouteLanguage();
  const { locales } = useLocales();
  const { pathname, search, hash } = useLocation();
  navigations.push(`${pathname}${search}${hash}`);
  return (
    <>
      <span data-testid="where">{`${pathname}${search}${hash}`}</span>
      <span data-testid="rendered-language">{language ?? "none"}</span>
      <span data-testid="stored-language">{locales.language ?? "none"}</span>
      {language ? <Outlet /> : null}
    </>
  );
};

function renderAt(address: string) {
  return render(
    <MemoryRouter initialEntries={[address]}>
      <LocalesProvider>
        <Routes>
          <Route element={<Shell />}>
            <Route path={LANG_PREFIX}>
              <Route path="strategies/*" element={<span data-testid="page">strategies</span>} />
              <Route path="screens/*" element={<span data-testid="page">screens</span>} />
              <Route path="auth/login" element={<span data-testid="page">login</span>} />
              <Route path={TENANT_PREFIX}>
                <Route index element={<span data-testid="page">home</span>} />
              </Route>
            </Route>
          </Route>
        </Routes>
      </LocalesProvider>
    </MemoryRouter>,
  );
}

const where = () => screen.getByTestId("where").textContent;
const stored = () => screen.getByTestId("stored-language").textContent;

beforeEach(() => {
  navigations = [];
  jest.spyOn(console, "warn").mockImplementation(() => undefined);
});

afterEach(() => jest.restoreAllMocks());

describe("an address whose first segment is not an available language", () => {
  it("goes to the same page, query and hash kept, under the default language", async () => {
    mockLocalesApi([row("en", true), row("pl")]);
    renderAt("/false/strategies?view=list#rules");

    await waitFor(() => expect(where()).toBe("/en/strategies?view=list#rules"));
    expect(screen.getByTestId("page")).toHaveTextContent("strategies");
    expect(stored()).toBe("en");
    expect(new Set(navigations)).toEqual(new Set(["/false/strategies?view=list#rules", "/en/strategies?view=list#rules"]));
  });

  it("uses the default language the locales API names", async () => {
    mockLocalesApi([row("en"), row("pl", true)]);
    renderAt("/xx/screens?view=list");

    await waitFor(() => expect(where()).toBe("/pl/screens?view=list"));
    expect(stored()).toBe("pl");
  });

  it("never stores the unknown segment as the language", async () => {
    mockLocalesApi([row("en", true)]);
    renderAt("/false/strategies");

    await waitFor(() => expect(where()).toBe("/en/strategies"));
    expect(screen.getByTestId("rendered-language")).toHaveTextContent("en");
    expect(stored()).toBe("en");
  });
});

describe("an address with no language", () => {
  it("keeps the page: /strategies/abc goes to /en/strategies/abc", async () => {
    mockLocalesApi([row("en", true)]);
    renderAt("/strategies/abc?view=list#top");

    await waitFor(() => expect(where()).toBe("/en/strategies/abc?view=list#top"));
    expect(stored()).toBe("en");
  });

  it("keeps the page: /screens goes to /en/screens", async () => {
    mockLocalesApi([row("en", true)]);
    renderAt("/screens?view=list");

    await waitFor(() => expect(where()).toBe("/en/screens?view=list"));
  });

  it("sends / to the default language's home", async () => {
    mockLocalesApi([row("en", true)]);
    renderAt("/");

    await waitFor(() => expect(where()).toBe("/en/"));
    expect(screen.getByTestId("page")).toHaveTextContent("home");
  });
});

describe("a language the app offers", () => {
  it("is kept and stored", async () => {
    mockLocalesApi([row("en", true), row("pl")]);
    renderAt("/pl/strategies?view=list");

    await waitFor(() => expect(stored()).toBe("pl"));
    expect(where()).toBe("/pl/strategies?view=list");
    expect(navigations.every((address) => address === "/pl/strategies?view=list")).toBe(true);
  });

  it("is kept when only the locales API offers it, and nothing moves before the list arrives", async () => {
    const api = mockLocalesApi("pending");
    renderAt("/it/strategies");

    // Before the list arrives: no redirect, nothing stored, nothing rendered in an unchecked language.
    await act(async () => undefined);
    expect(where()).toBe("/it/strategies");
    expect(stored()).toBe("none");
    expect(screen.getByTestId("rendered-language")).toHaveTextContent("none");

    await act(async () => api.release([row("en", true), row("it")]));
    await waitFor(() => expect(stored()).toBe("it"));
    expect(where()).toBe("/it/strategies");
    expect(screen.getByTestId("page")).toHaveTextContent("strategies");
  });

  it("does not redirect an unknown segment before the list arrives", async () => {
    const api = mockLocalesApi("pending");
    renderAt("/xx/screens");

    await act(async () => undefined);
    expect(where()).toBe("/xx/screens");
    expect(stored()).toBe("none");

    await act(async () => api.release([row("en", true)]));
    await waitFor(() => expect(where()).toBe("/en/screens"));
  });
});

describe("when the locales API fails", () => {
  it("uses the built-in list, redirects once and renders the page", async () => {
    const api = mockLocalesApi("fail");
    renderAt("/xx/screens?view=list");

    await waitFor(() => expect(where()).toBe("/en/screens?view=list"));
    expect(screen.getByTestId("page")).toHaveTextContent("screens");
    expect(stored()).toBe("en");
    expect(api.requests()).toBe(1);
    expect(new Set(navigations)).toEqual(new Set(["/xx/screens?view=list", "/en/screens?view=list"]));
  });

  it("keeps a built-in language", async () => {
    mockLocalesApi("fail");
    renderAt("/de/strategies");

    await waitFor(() => expect(stored()).toBe("de"));
    expect(where()).toBe("/de/strategies");
  });
});

describe("while the locales list loads", () => {
  it("renders a built-in language at once but stores it only once the list confirms it", async () => {
    const api = mockLocalesApi("pending");
    renderAt("/pl/screens");

    await act(async () => undefined);
    expect(screen.getByTestId("rendered-language")).toHaveTextContent("pl");
    expect(screen.getByTestId("page")).toHaveTextContent("screens");
    expect(stored()).toBe("none");

    await act(async () => api.release([row("en", true), row("pl")]));
    await waitFor(() => expect(stored()).toBe("pl"));
    expect(where()).toBe("/pl/screens");
  });

  it("moves a built-in language the API no longer offers to the default", async () => {
    const api = mockLocalesApi("pending");
    renderAt("/de/screens");

    await act(async () => undefined);
    expect(where()).toBe("/de/screens");

    await act(async () => api.release([row("en", true), row("pl")]));
    await waitFor(() => expect(where()).toBe("/en/screens"));
    expect(stored()).toBe("en");
  });
});

describe("tabForPath reads past any language segment", () => {
  it("maps /false/strategies and /it/strategies to the strategy editor", () => {
    expect(tabForPath("/false/strategies")).toBe("compose");
    expect(tabForPath("/it/strategies")).toBe("compose");
    expect(tabForPath("/en/backtests/r1")).toBe("runs");
    expect(tabForPath("/strategies")).toBe("compose");
    expect(tabForPath("/en")).toBe("screens");
  });
});
