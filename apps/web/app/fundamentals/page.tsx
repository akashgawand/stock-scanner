import type { Metadata } from "next";

import { FundamentalsClient } from "./fundamentals-client";

export const metadata: Metadata = { title: "Fundamental Growth Rank" };

export default function FundamentalsPage() {
  return <FundamentalsClient />;
}
