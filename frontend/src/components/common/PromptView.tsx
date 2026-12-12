import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { MessageSquareText } from "lucide-react";
import { CodeView } from "@/components/common/CodeView";
import { Banner } from "@/components/common/Feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { CallRecord } from "@/lib/types";

/** Pretty-print a JSON answer; leave any other text as it is. */
function pretty(text: string | null): { value: string; json: boolean } {
  if (!text) return { value: "", json: false };
  try {
    return { value: JSON.stringify(JSON.parse(text), null, 2), json: true };
  } catch {
    return { value: text, json: false };
  }
}

/** One model call as sent and answered: system prompt, prompt, answer, schema (D-050). */
export function CallRecordView({ record }: { record: CallRecord }) {
  const answer = pretty(record.response);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="outline">{record.provider}</Badge>
        {record.model && <span className="font-mono">{record.model}</span>}
        <span>purpose {record.purpose}</span>
        {record.stage && <span>stage {record.stage}</span>}
        <span>attempt {record.attempt}</span>
        {record.temperature != null && <span>temperature {record.temperature}</span>}
        {record.images.length > 0 && <span>{record.images.length} image(s) sent ({record.images.map((i) => i.media_type).join(", ")}; bytes not stored)</span>}
      </div>
      {record.error && <Banner tone="error" title="The call failed">{record.error}</Banner>}
      <Tabs defaultValue="system">
        <TabsList>
          <TabsTrigger value="system">System prompt</TabsTrigger>
          <TabsTrigger value="prompt">Prompt</TabsTrigger>
          <TabsTrigger value="answer">Answer</TabsTrigger>
          {record.response_schema && <TabsTrigger value="schema">Schema {record.schema_name ? `(${record.schema_name})` : ""}</TabsTrigger>}
        </TabsList>
        <TabsContent value="system">
          <CodeView value={record.system} language="text" filename="system_prompt.txt" height="50vh" />
        </TabsContent>
        <TabsContent value="prompt">
          <CodeView value={record.prompt} language="text" filename="prompt.txt" height="50vh" />
        </TabsContent>
        <TabsContent value="answer">
          {record.response ? (
            <CodeView value={answer.value} language={answer.json ? "json" : "text"} filename={answer.json ? "answer.json" : "answer.txt"} height="50vh" />
          ) : (
            <p className="text-sm text-muted-foreground">No answer was received.</p>
          )}
        </TabsContent>
        {record.response_schema && (
          <TabsContent value="schema">
            <CodeView value={JSON.stringify(record.response_schema, null, 2)} language="json" filename="schema.json" height="50vh" />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}

/** A small button that opens the stored call in a dialog; the call is loaded only when opened. */
export function PromptButton({ queryKey, load, title, disabled, label = "Prompt" }: {
  queryKey: unknown[];
  load: () => Promise<CallRecord>;
  title: string;
  disabled?: boolean;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const call = useQuery({ queryKey: ["call", ...queryKey], queryFn: load, enabled: open, staleTime: Infinity });
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="h-6 gap-1 px-1.5 text-xs"
        disabled={disabled}
        onClick={() => setOpen(true)}
        title={disabled ? "No stored prompt for this call (recorded before prompts were stored)" : "Show system prompt, prompt and answer"}
        aria-label={`Show prompt: ${title}`}
      >
        <MessageSquareText className="h-3.5 w-3.5" /> {label}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-5xl">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>
              Exactly what was sent to the model and what came back. Templates of all prompts:{" "}
              <Link to="/prompts" className="underline">Prompts</Link>.
            </DialogDescription>
          </DialogHeader>
          {call.isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
          {call.error && <Banner tone="error" title="Could not load the call">{(call.error as Error).message}</Banner>}
          {call.data && <CallRecordView record={call.data} />}
        </DialogContent>
      </Dialog>
    </>
  );
}
