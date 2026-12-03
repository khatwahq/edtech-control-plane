import { TriangleAlert } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";

/**
 * A route's error boundary (React Router `errorElement`). It says something went wrong and offers a way back. It never
 * shows the error itself (a message or a stack can carry server text or data); the browser console keeps it.
 */
export function RouteErrorPage() {
  return (
    <div className="p-6">
      <EmptyState
        icon={TriangleAlert}
        title="Something went wrong on this page"
        description="Reload the page or go back to the overview. If it keeps happening, tell an Owner what you were doing."
        action={
          <div className="flex gap-3">
            <Button variant="secondary" onClick={() => window.location.reload()}>Reload</Button>
            <Button asChild><Link to="/">Back to overview</Link></Button>
          </div>
        }
      />
    </div>
  );
}
