/** The strategy change panel's page: connects the panel to the chat app that shows it. */
import { App } from "@modelcontextprotocol/ext-apps/app-with-deps";
import { createRoot } from "react-dom/client";

import { ChatPage } from "./ChatPage";

const app = new App({ name: "SigmaRail strategy changes", version: "1" });

createRoot(document.getElementById("root")!).render(<ChatPage app={app} />);
