import type { Metadata } from "next";

import { RallyClient } from "./rally-client";

export const metadata: Metadata = { title: "Rally scanner" };

export default function RallyPage() {
  return <RallyClient />;
}
