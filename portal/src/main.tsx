import { createRoot } from "react-dom/client";
import { App } from "./shell";
import "./portal.css";
createRoot(document.getElementById("portal-root")!).render(<App />);
import "./console.css";
