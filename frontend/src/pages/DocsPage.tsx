import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { AppShell, PageHeader } from "@/components/layout/AppHeader";
import { Markdown } from "@/components/common/Markdown";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { docGroups, resolveDocLink } from "@/lib/docs";
import { cn } from "@/lib/utils";

/** Every README of the repository and the files of docs/, read in the app (D-065). */
export default function DocsPage() {
  const [params] = useSearchParams();
  const [filter, setFilter] = useState("");
  const list = useQuery({ queryKey: ["docs"], queryFn: api.docs, staleTime: 5 * 60_000 });
  const entries = useMemo(() => list.data ?? [], [list.data]);
  const current = params.get("path") ?? entries[0]?.path ?? null;
  const known = useMemo(() => new Set(entries.map((e) => e.path)), [entries]);
  const content = useQuery({ queryKey: ["doc", current], queryFn: () => api.docContent(current!), enabled: Boolean(current && known.has(current)), retry: false });
  const groups = useMemo(() => docGroups(entries, filter), [entries, filter]);
  const entry = entries.find((e) => e.path === current);

  return (
    <AppShell>
      <PageHeader title="Documentation" description="The READMEs of the repository and the project documentation in docs/: architecture, protocol, deployment, evaluation and the work-package specs." />
      <div className="mx-auto grid max-w-workspace gap-8 px-6 py-6 lg:grid-cols-[17rem_minmax(0,1fr)] lg:px-8">
        <nav aria-label="Documents" className="space-y-4 lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)] lg:self-start lg:overflow-y-auto">
          <Input aria-label="Filter documents" placeholder="Filter…" className="h-8" value={filter} onChange={(e) => setFilter(e.target.value)} />
          {list.isLoading && <p className="text-[13px] text-muted-foreground">Loading…</p>}
          {groups.map((g) => (
            <section key={g.label} aria-label={g.label} className="space-y-1">
              <h2 className="label-quiet px-2">{g.label}</h2>
              <ul className="space-y-px">
                {g.items.map((d) => (
                  <li key={d.path}>
                    <Link
                      to={`/docs?path=${encodeURIComponent(d.path)}`}
                      aria-current={d.path === current ? "page" : undefined}
                      className={cn(
                        "block rounded-md px-2 py-1.5 text-[13px] hover:bg-surface-hover",
                        d.path === current ? "bg-surface-hover font-medium text-foreground" : "text-muted-foreground",
                      )}
                    >
                      <span className="block truncate">{d.label}</span>
                      {d.hint && <span className="block truncate text-xs font-normal text-muted-foreground">{d.hint}</span>}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {!list.isLoading && !groups.length && <p className="px-2 text-[13px] text-muted-foreground">No document matches.</p>}
        </nav>

        <article className="min-w-0" aria-label={entry?.title ?? "Document"}>
          {list.error ? (
            <Banner tone="error" title="The documentation could not be loaded.">
              {list.error instanceof ApiError ? list.error.friendly : String(list.error)}
            </Banner>
          ) : current && entries.length && !known.has(current) ? (
            <EmptyState>There is no document “{current}”.</EmptyState>
          ) : content.data !== undefined ? (
            <>
              <p className="mb-4 font-mono text-xs text-muted-foreground">{current}</p>
              <div className="max-w-4xl">
                <Markdown decisionLinks={false} resolveLink={(href) => resolveDocLink(current!, href, known)}>
                  {content.data}
                </Markdown>
              </div>
            </>
          ) : content.error ? (
            <Banner tone="error" title="The document could not be loaded.">
              {content.error instanceof ApiError ? content.error.friendly : String(content.error)}
            </Banner>
          ) : (
            <p className="text-[13px] text-muted-foreground">Loading…</p>
          )}
        </article>
      </div>
    </AppShell>
  );
}
