import type { Metadata } from "next";

import { ChampionLabClient } from "./champion-lab-client";

export const metadata: Metadata = {
  title: "Champion Lab",
  description:
    "Test trader-inspired technical playbooks against synced daily and weekly stock data.",
};

export default function ChampionLabPage() {
  return <ChampionLabClient />;
}
