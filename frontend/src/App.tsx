import { useEffect, useState } from "react";
import DiscoveryPage from "./pages/DiscoveryPage";
import JobsPage from "./pages/JobsPage";
import ProfilePage from "./pages/ProfilePage";
import RecommendedPage from "./pages/RecommendedPage";

const PAGES = [
  { id: "jobs", label: "Jobs" },
  { id: "recommended", label: "Recommended Jobs" },
  { id: "profile", label: "Profile" },
  { id: "discovery", label: "Discovery" },
] as const;

type PageId = (typeof PAGES)[number]["id"];

function pageFromHash(): PageId {
  const id = window.location.hash.replace(/^#\/?/, "");
  return PAGES.find((p) => p.id === id)?.id ?? "jobs";
}

export default function App() {
  const [page, setPage] = useState<PageId>(pageFromHash);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <div className="page">
      <header className="top">
        <h1>Job Intelligence</h1>
        <nav className="nav" aria-label="Main">
          {PAGES.map((p) => (
            <a key={p.id} href={`#/${p.id}`} aria-current={page === p.id ? "page" : undefined}>
              {p.label}
            </a>
          ))}
        </nav>
      </header>
      {page === "jobs" && <JobsPage />}
      {page === "recommended" && <RecommendedPage />}
      {page === "profile" && <ProfilePage />}
      {page === "discovery" && (
        <DiscoveryPage onOpenProfile={() => (window.location.hash = "#/profile")} />
      )}
    </div>
  );
}
