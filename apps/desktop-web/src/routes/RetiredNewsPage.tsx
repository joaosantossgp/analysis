import { Link } from "react-router-dom";
import { StateBanner } from "@/components/feedback/StateBanner";

export function RetiredNewsPage() {
  return <section className="space-y-4 p-6">
    <StateBanner variant="empty" title="News has been retired" message="News is no longer part of CVMAnalytics. Downloaded news from an earlier version is left on disk and listed in Settings · Storage as removable." />
    <div className="flex gap-4"><Link to="/" className="text-id-link underline">Home</Link><Link to="/empresas" className="text-id-link underline">Open Companies</Link></div>
  </section>;
}
