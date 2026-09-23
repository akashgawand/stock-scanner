import type { Metadata } from "next";

import { BacktestsClient } from "./backtests-client";

export const metadata: Metadata = {
  title: "Strategy Backtests",
  description:
    "Replay every scanner strategy over locally stored market history.",
};

export default function BacktestsPage() {
  return <BacktestsClient />;
}
