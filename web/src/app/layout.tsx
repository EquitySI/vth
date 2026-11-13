import type { Metadata } from "next";
import Link from "next/link";
import "@/styles/globals.css";
import { Providers } from "@/components/Providers";
import {
  LineChart,
  Sliders,
  FolderGit2,
  Cpu,
  Layers,
  Database,
  Terminal,
  Activity,
} from "lucide-react";

export const metadata: Metadata = {
  title: "VectorTrading Research Dashboard",
  description: "Quantitative strategy research, simulation, and backtesting dashboard",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-background text-foreground antialiased flex flex-col">
        <Providers>
          {/* Top Navigation */}
          <header className="sticky top-0 z-40 border-b border-border bg-card/80 backdrop-blur-md">
            <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4 sm:px-6">
              <div className="flex items-center gap-6">
                <Link href="/" className="flex items-center gap-2.5 font-bold tracking-tight text-foreground">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
                    <Activity className="h-4 w-4" />
                  </div>
                  <span className="text-base tracking-wide font-mono">VectorTrading</span>
                </Link>

                <nav className="hidden md:flex items-center gap-1 text-sm font-medium">
                  <Link
                    href="/backtest"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <LineChart className="h-4 w-4 text-primary" />
                    Backtest
                  </Link>
                  <Link
                    href="/optimize"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <Sliders className="h-4 w-4 text-emerald-500" />
                    Optimize
                  </Link>
                  <Link
                    href="/runs"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <FolderGit2 className="h-4 w-4 text-amber-500" />
                    Runs
                  </Link>
                  <Link
                    href="/alphas"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <Cpu className="h-4 w-4 text-purple-500" />
                    Alphas
                  </Link>
                  <Link
                    href="/profiles"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <Layers className="h-4 w-4 text-cyan-500" />
                    Profiles
                  </Link>
                  <Link
                    href="/datasets"
                    className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                  >
                    <Database className="h-4 w-4 text-rose-500" />
                    Datasets
                  </Link>
                </nav>
              </div>

              <div className="flex items-center gap-3">
                <div className="flex items-center gap-1.5 rounded-full border border-border bg-muted/50 px-2.5 py-1 text-xs font-mono text-muted-foreground">
                  <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                  <span>pbt engine</span>
                </div>
              </div>
            </div>
          </header>

          {/* Main Workspace Body */}
          <main className="flex-1 mx-auto w-full max-w-7xl px-4 py-6 sm:px-6">
            {children}
          </main>

          {/* Footer */}
          <footer className="border-t border-border bg-card py-4 text-center text-xs text-muted-foreground">
            <div className="mx-auto flex max-w-7xl items-center justify-between px-4 sm:px-6">
              <span className="font-mono">VectorTrading v0.1.0 (Polars vectorized engine)</span>
              <span>alpha.sqlite3 snapshot store</span>
            </div>
          </footer>
        </Providers>
      </body>
    </html>
  );
}
