import type { Metadata } from "next";

import { EmaCrossoverClient } from "./ema-crossover-client";

export const metadata: Metadata = { title: "EMA crossover" };

export default function EmaCrossoverPage() {
  return <EmaCrossoverClient />;
}
