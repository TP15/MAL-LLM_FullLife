import { Link } from "react-router-dom";
import { AppShell } from "@/components/layout/AppHeader";

export default function NotFound() {
  return (
    <AppShell >
      <main className="mx-auto max-w-xl px-4 py-16 text-center">
        <h1 className="text-2xl font-semibold">Page not found</h1>
        <p className="mt-2 text-muted-foreground">
          <Link to="/" className="link">Back to the runs</Link>
        </p>
      </main>
    </AppShell>
  );
}
