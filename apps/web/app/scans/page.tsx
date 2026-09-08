import type { Metadata } from "next";

import { ScansClient } from "./scans-client";

export const metadata: Metadata = { title: "Results" };

export default function ScansPage() {
  return <ScansClient />;
}
