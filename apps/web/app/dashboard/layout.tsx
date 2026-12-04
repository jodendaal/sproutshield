"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Shield, Leaf, Menu, X } from "lucide-react";
import AuthGuard from "@/components/AuthGuard";
import { api } from "@/lib/api";

const navItems = [
  { href: "/dashboard", label: "Overview" },
  { href: "/dashboard/family", label: "Family" },
  { href: "/dashboard/devices", label: "Devices" },
  { href: "/dashboard/usage", label: "Usage" },
  { href: "/dashboard/alerts", label: "Alerts" },
  { href: "/dashboard/location", label: "Location" },
];

function useAlertCount() {
  const [count, setCount] = useState(0);

  useEffect(() => {
    let cancelled = false;
    async function fetchCount() {
      const familyId = localStorage.getItem("sproutshield_family_id");
      if (!familyId) return;
      try {
        const result = await api.listAlerts(familyId, { limit: 1, unacknowledged_only: true });
        if (!cancelled) setCount(result.total);
      } catch {
        if (!cancelled) setCount(0);
      }
    }
    fetchCount();
    const id = setInterval(fetchCount, 30000);
    window.addEventListener("sproutshield:alerts-updated", fetchCount);
    return () => {
      cancelled = true;
      clearInterval(id);
      window.removeEventListener("sproutshield:alerts-updated", fetchCount);
    };
  }, []);

  return count;
}

function NavLink({
  href,
  label,
  badge,
  onClick,
}: {
  href: string;
  label: string;
  badge?: number;
  onClick?: () => void;
}) {
  const pathname = usePathname();
  const isActive = href === "/dashboard" ? pathname === href : pathname.startsWith(href);

  return (
    <Link
      href={href}
      onClick={onClick}
      className={isActive ? "navbar-link active" : "navbar-link"}
      aria-current={isActive ? "page" : undefined}
    >
      {label}
      {badge ? <span className="nav-badge">{badge > 99 ? "99+" : badge}</span> : null}
    </Link>
  );
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const alertCount = useAlertCount();
  const [menuOpen, setMenuOpen] = useState(false);

  function logout() {
    localStorage.removeItem("sproutshield_token");
    localStorage.removeItem("sproutshield_family_id");
    router.replace("/login");
  }

  return (
    <AuthGuard>
      <div>
        <header className="navbar">
          <Link href="/dashboard" className="brand" aria-label="SproutShield home" onClick={() => setMenuOpen(false)}>
            <Shield className="brand-icon-shield" size={22} />
            <Leaf className="brand-icon-leaf" size={18} />
            <span>SproutShield</span>
          </Link>
          <button
            type="button"
            className="secondary mobile-menu-toggle"
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((o) => !o)}
          >
            {menuOpen ? <X size={18} /> : <Menu size={18} />}
            {!menuOpen && alertCount > 0 && (
              <span className="nav-badge" style={{ marginLeft: 0 }}>
                {alertCount > 99 ? "99+" : alertCount}
              </span>
            )}
          </button>
          <nav className={menuOpen ? "open" : undefined}>
            {navItems.map((item) => (
              <NavLink
                key={item.href}
                href={item.href}
                label={item.label}
                badge={item.href === "/dashboard/alerts" ? alertCount : undefined}
                onClick={() => setMenuOpen(false)}
              />
            ))}
            <button onClick={logout} className="secondary" style={{ padding: "0.4rem 0.75rem" }}>
              Log out
            </button>
          </nav>
        </header>
        <main>{children}</main>
      </div>
    </AuthGuard>
  );
}
