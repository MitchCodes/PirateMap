// Test-only entry point; never bundled into the distributed application.
import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "../src/shell";
import "../src/portal.css";
import "../src/console.css";
createRoot(document.getElementById("portal-root")!).render(
  <App initialKey="piratemap-browser-test-key-12345" />,
);
