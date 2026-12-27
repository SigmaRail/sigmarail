/** The panel test's page: connects it to the chat app that shows it. */
import { App } from "@modelcontextprotocol/ext-apps/app-with-deps";
import { createElement } from "react";
import { createRoot } from "react-dom/client";

import { callChatTool } from "../chatTool";
import { MadeUpCharts } from "./MadeUpCharts";
import { drawPanelOnly } from "./panelOnly";
import { drawPanelTest } from "./panelTest";

const app = new App({ name: "SigmaRail panel test", version: "1" });
let tenantContext: string | undefined;
app.ontoolinput = (input) => {
  const given = input.arguments?.tenantContext;
  tenantContext = typeof given === "string" && given ? given : undefined;
};

const root = document.getElementById("root")!;
const followAppTheme = () => {
  // Without a theme from the chat app, the page keeps following the device's own setting.
  document.documentElement.style.colorScheme = app.getHostContext()?.theme ?? "";
};
app.onhostcontextchanged = followAppTheme;

drawPanelTest(root, {
  async connect() {
    await app.connect();
    followAppTheme();
    const context = app.getHostContext();
    const can = app.getHostCapabilities();
    return {
      buttonsMayCall: Boolean(can?.serverTools),
      mayPost: Boolean(can?.message),
      display: context?.displayMode,
      platform: context?.platform,
    };
  },
  callTool: (name, args) => callChatTool(app, name, args),
  postMessage: (text) => app.sendMessage({ role: "user", content: [{ type: "text", text }] }),
  tenantContext: () => tenantContext,
});

const section = () => root.appendChild(document.createElement("section"));
drawPanelOnly(section(), (listener) => (app.ontoolresult = listener));
createRoot(section()).render(createElement(MadeUpCharts));
