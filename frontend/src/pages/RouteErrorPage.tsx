import { Home, RotateCw, TriangleAlert } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";

/**
 * A route's error boundary (React Router `errorElement`), in the look of the CRM's 404 page. It says something went
 * wrong and offers a way back. It never shows the error itself (a message or a stack can carry server text or data);
 * the browser console keeps it. It reads nothing from the session, so it also works on the sign-in pages.
 */
export function RouteErrorPage() {
  return (
    <div className="p-6">
      <div className="min-h-[70vh] rounded-xl bg-gradient-to-br from-brand-soft via-white to-brand-soft flex items-center justify-center p-4">
        <div className="max-w-2xl w-full text-center">
          <div className="flex items-center justify-center mb-6">
            <div className="w-16 h-16 bg-red-100 rounded-lg flex items-center justify-center">
              <TriangleAlert className="w-8 h-8 text-red-600" aria-hidden="true" />
            </div>
          </div>
          <h1 className="text-3xl md:text-4xl font-bold text-gray-900 mb-4">Something went wrong on this page</h1>
          <p className="text-lg text-gray-600 mb-8 max-w-md mx-auto">
            Reload the page or go back to the overview. If it keeps happening, tell an Owner what you were doing.
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Button asChild>
              <Link to="/"><Home className="w-4 h-4 mr-2" aria-hidden="true" />Back to overview</Link>
            </Button>
            <Button variant="outline" onClick={() => window.location.reload()}>
              <RotateCw className="w-4 h-4 mr-2" aria-hidden="true" />Reload
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
