// Fonts are bundled and served by the gateway: its Content-Security-Policy allows no font CDN.
// Geist draws Latin letters and digits, Pretendard the Korean; both load only the pieces used.
import "@fontsource-variable/geist";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
