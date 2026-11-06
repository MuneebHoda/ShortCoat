import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import App from "./App";
import "./style.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing application root");

if (
  import.meta.env.DEV &&
  new URLSearchParams(window.location.search).get("demo") === "1"
) {
  void import("../tests/browser/setup-demo");
} else
  createRoot(root).render(
    <StrictMode>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </StrictMode>,
  );
