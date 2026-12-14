import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ACCESS_REQUIRED_EVENT, api, ApiError } from "@/lib/api";
import { Logo } from "@/components/layout/AppHeader";

/** Sign-in with the access code of a public deployment (ADR D-033). Without a configured code
 *  (local use, IAP) the server reports "not required" and the app renders directly. */
export function AccessGate({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const session = useQuery({ queryKey: ["session"], queryFn: api.session, staleTime: Infinity, retry: 1 });
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onRequired = () => client.invalidateQueries({ queryKey: ["session"] });
    window.addEventListener(ACCESS_REQUIRED_EVENT, onRequired);
    return () => window.removeEventListener(ACCESS_REQUIRED_EVENT, onRequired);
  }, [client]);

  if (session.isLoading) return null;
  if (!session.data || !session.data.required || session.data.authenticated) return <>{children}</>;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(code.trim());
      setCode("");
      await client.invalidateQueries(); // reload everything with the new session cookie
    } catch (err) {
      setError(err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-border bg-card p-6" aria-label="Sign in">
        <h1>
          <Logo asLink={false} />
        </h1>
        <p className="text-sm text-muted-foreground">This deployment is protected. Enter the access code you configured for it.</p>
        <label htmlFor="access-code" className="flex items-center gap-1 text-sm font-medium">
          <KeyRound className="h-4 w-4" /> Access code
        </label>
        <Input id="access-code" type="password" autoComplete="current-password" value={code} onChange={(e) => setCode(e.target.value)} autoFocus />
        {error && <p role="alert" className="text-sm text-error">{error}</p>}
        <Button type="submit" className="w-full" disabled={busy || !code.trim()}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : "Sign in"}
        </Button>
        <p className="text-xs text-muted-foreground">You stay signed in on this device for 30 days.</p>
      </form>
    </div>
  );
}
