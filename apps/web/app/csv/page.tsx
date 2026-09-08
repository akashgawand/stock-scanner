import type { Metadata } from "next";

import { CsvClient } from "./csv-client";

export const metadata: Metadata = { title: "CSV fallback" };

export default function CsvPage() {
  return <CsvClient />;
}
