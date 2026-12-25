/** The panel test's page: connects it to the chat app that shows it. */
import { App } from "@modelcontextprotocol/ext-apps/app-with-deps";

import { callChatTool } from "../chatTool";
import { drawPanelTest } from "./panelTest";

const app = new App({ name: "SigmaRail panel test", version: "1" });
let tenantContext: string | undefined;
app.ontoolinput = (input) => {
  const given = input.arguments?.tenantContext;
  tenantContext = typeof given === "string" && given ? given : undefined;
};

drawPanelTest(document.getElementById("root")!, {
  async connect() {
    await app.connect();
    const context = app.getHostContext();
    return {
      buttonsMayCall: Boolean(app.getHostCapabilities()?.serverTools),
      display: context?.displayMode,
      platform: context?.platform,
    };
  },
  callTool: (name, args) => callChatTool(app, name, args),
  tenantContext: () => tenantContext,
});
