import React from "react";
import {createRoot} from "react-dom/client";
import {BattleLab} from "./Encounter";
export * from "./Encounter";
if (typeof document !== "undefined" && document.getElementById("root"))
  createRoot(document.getElementById("root")!).render(<BattleLab />);
