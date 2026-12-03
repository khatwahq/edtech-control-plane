import { SearchX } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";

export function NotFoundPage() {
  return (
    <EmptyState
      icon={SearchX}
      title="Page not found"
      description="This address does not match any page. Check the link, or go back to the overview."
      action={
        <Button asChild variant="secondary">
          <Link to="/">Back to overview</Link>
        </Button>
      }
    />
  );
}
