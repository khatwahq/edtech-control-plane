import { Home } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { visibleNavGroups } from "@/components/layout/navigation";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";

const TINTS = [
  "bg-brand-soft text-primary-text group-hover:bg-primary/10",
  "bg-blue-100 text-blue-600 group-hover:bg-blue-200",
  "bg-green-100 text-green-600 group-hover:bg-green-200",
  "bg-orange-100 text-orange-600 group-hover:bg-orange-200",
];

/**
 * The CRM's 404 page (pages/layout/PageNotFound.tsx), inside the shell: the big 404, the message, up to four cards for
 * pages this person may open (the sidebar's own permission rules), then the way back.
 */
export function NotFoundPage() {
  const me = useMe();
  const { t } = useT();
  const pages = visibleNavGroups(me).flatMap((group) => group.items).slice(0, 4);
  return (
    <div className="container py-4">
    <div className="min-h-[70vh] rounded-xl bg-gradient-to-br from-brand-soft via-white to-brand-soft flex items-center justify-center p-4">
      <div className="max-w-2xl w-full text-center">
        <div className="mb-8">
          <div aria-hidden="true" className="text-8xl md:text-9xl font-bold text-primary-text/20 mb-4 motion-safe:animate-pulse">404</div>
          <h1 className="text-3xl md:text-4xl font-bold text-gray-900 mb-4">Page not found</h1>
          <p className="text-lg text-gray-600 mb-8 max-w-md mx-auto">
            This address does not match any page. Check the link, or go back to the overview.
          </p>
        </div>
        {pages.length > 0 && (
          <nav aria-label="Pages you can open" className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-8">
            {pages.map(({ to, labelKey, icon: Icon }, index) => (
              <Link key={to} to={to} className="group block rounded-lg">
                <Card className="h-full hover:shadow-lg transition-all duration-300 hover:scale-105">
                  <CardContent className="p-6">
                    <div className="flex items-center justify-center mb-3">
                      <div className={`w-12 h-12 rounded-lg flex items-center justify-center transition-colors ${TINTS[index % TINTS.length]}`}>
                        <Icon className="w-6 h-6" aria-hidden="true" />
                      </div>
                    </div>
                    <span className="block font-semibold text-gray-900">{t(labelKey)}</span>
                  </CardContent>
                </Card>
              </Link>
            ))}
          </nav>
        )}
        <div className="flex flex-col sm:flex-row gap-4 justify-center">
          <Button asChild>
            <Link to="/"><Home className="w-4 h-4 mr-2" aria-hidden="true" />Back to Today</Link>
          </Button>
          <Button variant="outline" onClick={() => window.history.back()}>Go back</Button>
        </div>
      </div>
    </div>
    </div>
  );
}
