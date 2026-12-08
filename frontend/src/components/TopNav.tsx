import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { BookOpen, Clock, FileSearch } from "lucide-react";
import { fetchSystemStatus } from "../api";
import type { SystemStatus } from "../types";

export function TopNav() {
  const [sys, setSys] = useState<SystemStatus | null>(null);
  const [apiDown, setApiDown] = useState(false);

  useEffect(() => {
    let active = true;
    const load = () => {
      fetchSystemStatus()
        .then((data) => {
          if (active) {
            setSys(data);
            setApiDown(false);
          }
        })
        .catch(() => {
          if (active) setApiDown(true);
        });
    };
    load();
    const timer = window.setInterval(load, 20000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    [
      "inline-flex items-center gap-2 rounded-[6px] px-3 py-1.5 text-[14px] font-medium transition-colors",
      isActive
        ? "bg-accent-soft text-accent"
        : "text-ink-2 hover:bg-surface hover:text-ink",
    ].join(" ");

  const mobileLinkClass = ({ isActive }: { isActive: boolean }) =>
    [
      "inline-flex flex-1 items-center justify-center gap-1.5 rounded-[6px] px-2 py-1.5 text-[12.5px] font-medium transition-colors whitespace-nowrap",
      isActive
        ? "bg-accent-soft text-accent"
        : "text-ink-2 hover:bg-surface hover:text-ink",
    ].join(" ");

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-panel/95 backdrop-blur-sm">
      <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
        <div className="flex items-center gap-6 min-w-0">
          <NavLink
            to="/"
            className="flex items-center gap-2.5 text-ink no-underline shrink-0"
          >
            <span
              className="flex h-7 w-7 items-center justify-center rounded-[6px] bg-accent text-white"
              aria-hidden="true"
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                <rect x="2.5" y="2.5" width="4" height="11" rx="1" fill="currentColor" />
                <rect x="8.5" y="2.5" width="5" height="4.5" rx="1" fill="currentColor" fillOpacity="0.65" />
                <rect x="8.5" y="9" width="5" height="4.5" rx="1" fill="currentColor" />
              </svg>
            </span>
            <span className="text-[15px] font-semibold tracking-[-0.02em] text-ink">
              DPDP Workbench
            </span>
          </NavLink>

          <nav className="hidden md:flex items-center gap-1" aria-label="Primary">
            <NavLink to="/" end className={linkClass}>
              <FileSearch className="h-4 w-4 shrink-0" />
              <span>Analyze</span>
            </NavLink>
            <NavLink to="/statute" className={linkClass}>
              <BookOpen className="h-4 w-4 shrink-0" />
              <span>DPDP Act Tree</span>
            </NavLink>
            <NavLink to="/history" className={linkClass}>
              <Clock className="h-4 w-4 shrink-0" />
              <span>Recent Runs</span>
            </NavLink>
          </nav>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {apiDown ? (
            <span
              className="inline-flex items-center gap-2 rounded-[6px] border border-st-conflict/25 bg-st-conflict-bg px-2.5 py-1 text-[12px] font-medium text-st-conflict-fg"
              title="FastAPI backend is unreachable on port 8000"
            >
              <span className="h-1.5 w-1.5 rounded-full bg-st-conflict" />
              <span>API offline</span>
            </span>
          ) : sys ? (
            <span
              className={[
                "inline-flex items-center gap-2 rounded-[6px] border px-2.5 py-1 text-[12px] font-medium",
                sys.kev_reachable
                  ? "border-line bg-ground text-ink-2"
                  : "border-st-partial/30 bg-st-partial-bg text-st-partial-fg",
              ].join(" ")}
              title={
                sys.kev_reachable
                  ? `Kev decision server connected at ${sys.kev_base_url}`
                  : `Kev decision server unreachable at ${sys.kev_base_url}. Run bash scripts/start_kev.sh to analyse policies; the DPDP Act Tree remains browsable.`
              }
            >
              <span
                className={[
                  "h-1.5 w-1.5 rounded-full",
                  sys.kev_reachable ? "bg-st-addressed" : "bg-st-partial",
                ].join(" ")}
              />
              <span className="font-mono text-[11px] tabular">
                {sys.kev_reachable ? "Kev ready" : "Kev offline"}
              </span>
              <span className="hidden lg:inline text-ink-muted">·</span>
              <span className="hidden lg:inline font-mono text-[11px] text-ink-muted tabular">
                {sys.mappable_leaves} DPDP leaves
              </span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-2 rounded-[6px] border border-line bg-ground px-2.5 py-1 text-[12px] text-ink-muted">
              <span className="h-1.5 w-1.5 rounded-full bg-line-strong" />
              <span className="font-mono text-[11px]">Checking…</span>
            </span>
          )}
        </div>
      </div>

      {/* Compact mobile navigation row (< 768px) */}
      <nav
        className="flex md:hidden items-center gap-1 border-t border-line bg-ground/70 px-3 py-1.5"
        aria-label="Mobile navigation"
      >
        <NavLink to="/" end className={mobileLinkClass}>
          <FileSearch className="h-3.5 w-3.5 shrink-0" />
          <span>Analyze</span>
        </NavLink>
        <NavLink to="/statute" className={mobileLinkClass}>
          <BookOpen className="h-3.5 w-3.5 shrink-0" />
          <span>DPDP Tree</span>
        </NavLink>
        <NavLink to="/history" className={mobileLinkClass}>
          <Clock className="h-3.5 w-3.5 shrink-0" />
          <span>History</span>
        </NavLink>
      </nav>
    </header>
  );
}
