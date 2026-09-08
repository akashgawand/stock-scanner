import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <EmptyState
      title="Page not found"
      description="That route does not exist in the scanner. Use the navigation above, or go back to the dashboard."
      action={
        <Button asChild>
          <Link href="/">Go to the dashboard</Link>
        </Button>
      }
    />
  );
}
