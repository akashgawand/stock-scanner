import type { Metadata } from "next";

import { AnalysisClient } from "./analysis-client";

export const metadata: Metadata = { title: "Swing analyser" };

export default function AnalysisPage() {
  return <AnalysisClient />;
}
