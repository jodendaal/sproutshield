import Link from "next/link";
import { allowRegistration } from "@/lib/feature-flags";

export default function Home() {
  return (
    <main style={{ textAlign: "center", padding: "4rem 1rem" }}>
      <h1 style={{ fontSize: "2.5rem", marginBottom: "0.5rem" }}>🌱🛡️ SproutShield</h1>
      <p style={{ fontSize: "1.25rem", color: "var(--muted)", maxWidth: 600, margin: "0 auto 2rem" }}>
        Free, self-hosted family safety, parental controls, and scam protection — for kids, elders, and everyone in between.
      </p>
      <div style={{ display: "flex", gap: "1rem", justifyContent: "center" }}>
        <Link href="/login" className="button">
          Sign in
        </Link>
        {allowRegistration && (
          <Link href="/register" className="button secondary">
            Create account
          </Link>
        )}
      </div>
    </main>
  );
}
