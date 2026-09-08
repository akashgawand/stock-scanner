import type { Metadata } from "next";

import { StrategyLibraryClient } from "./strategy-library-client";

export const metadata: Metadata = {
  title: "Strategy Library",
  description:
    "Definitions, data requirements, execution rules and limitations for every Purple Scanner strategy.",
};

export default function StrategyLibraryPage() {
  return <StrategyLibraryClient />;
}
