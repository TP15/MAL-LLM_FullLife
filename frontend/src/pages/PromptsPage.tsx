import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { MessageSquareText } from "lucide-react";
import { AppHeader } from "@/components/layout/AppHeader";
import { CodeView } from "@/components/common/CodeView";
import { Banner, EmptyState } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import type { PromptEntry } from "@/lib/types";

const KIND_LABEL: Record<PromptEntry["kind"], string> = {
  system: "system prompt",
  template: "prompt template",
  instruction: "repair instruction",
  judge: "judge prompt",
};

/** Catalogue of every system prompt and prompt template the tool sends to a model (D-050). */
export default function PromptsPage() {
  const catalog = useQuery({ queryKey: ["prompts"], queryFn: api.prompts });
  const location = useLocation();
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState<string>(location.hash.slice(1));
  useEffect(() => {
    const id = location.hash.slice(1);
    if (id) {
      setOpen(id);
      setTimeout(() => document.getElementById(`prompt-${id}`)?.scrollIntoView({ block: "start" }), 50);
    }
  }, [location.hash, catalog.data]);
  const groups = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return (catalog.data?.groups ?? []).map((g) => ({
      ...g,
      prompts: g.prompts.filter((p) => !q || [p.title, p.used_for, p.text, p.purposes.join(" "), p.source].join(" ").toLowerCase().includes(q)),
    }));
  }, [catalog.data, filter]);

  return (
    <div className="min-h-screen">
      <AppHeader />
      <div className="mx-auto max-w-workspace space-y-4 px-4 py-6">
        <div className="flex flex-wrap items-center gap-3">
          <MessageSquareText className="h-5 w-5 text-primary" aria-hidden />
          <h1 className="text-xl font-semibold">Prompts</h1>
          <span className="text-sm text-muted-foreground">Every system prompt and prompt template the copilots, the judges and the MAL-LLM baseline send to a model</span>
          <Input aria-label="Filter prompts" placeholder="Filter (e.g. digest, report, ExPerT)…" className="glass-input ml-auto h-9 w-72" value={filter} onChange={(e) => setFilter(e.target.value)} />
        </div>
        {catalog.data && (
          <Banner tone="info" title="Templates and actual calls">
            {catalog.data.note}{" "}
            {catalog.data.recording ? "Prompt recording is on for this server." : "Prompt recording is switched off on this server (MALC_RECORD_PROMPTS=false), so single calls cannot be shown."}
          </Banner>
        )}
        {catalog.isLoading && <EmptyState>Loading…</EmptyState>}
        {groups.map((g) => (
          <section key={g.id} aria-label={g.title} className="space-y-2">
            <h2 className="text-lg font-semibold">{g.title}</h2>
            <p className="text-sm text-muted-foreground">{g.description}</p>
            {g.prompts.length === 0 && <p className="text-sm text-muted-foreground">No prompt matches the filter.</p>}
            <ul className="space-y-2">
              {g.prompts.map((p) => (
                <li key={p.id} id={`prompt-${p.id}`} className="rounded-lg border border-border bg-card/40">
                  <button
                    className="flex w-full flex-wrap items-center gap-2 p-3 text-left"
                    aria-expanded={open === p.id}
                    onClick={() => setOpen(open === p.id ? "" : p.id)}
                  >
                    <span className="font-medium">{p.title}</span>
                    <Badge variant="outline">{KIND_LABEL[p.kind]}</Badge>
                    {p.stage && <Badge variant="outline">stage {p.stage}</Badge>}
                    <span className="ml-auto font-mono text-xs text-muted-foreground">{p.purposes.join(", ")}</span>
                    <span className="basis-full text-sm text-muted-foreground">{p.used_for}</span>
                  </button>
                  {open === p.id && (
                    <div className="space-y-2 border-t border-border p-3">
                      {p.placeholders.length > 0 && (
                        <p className="text-xs text-muted-foreground">
                          Filled in at call time: {p.placeholders.map((x) => <code key={x} className="mr-1 rounded bg-muted px-1">{x}</code>)}
                        </p>
                      )}
                      {p.note && <p className="text-xs text-muted-foreground">{p.note}</p>}
                      <CodeView value={p.text} language="text" filename={`${p.id}.txt`} height="45vh" />
                      <p className="text-xs text-muted-foreground">Source: <code>{p.source}</code></p>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
