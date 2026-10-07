import { useState } from "react";
import { Link } from "react-router-dom";
import { Loader2, Send } from "lucide-react";
import { toast } from "sonner";
import { AppHeader } from "@/components/layout/AppHeader";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { CodeView } from "@/components/common/CodeView";
import { FileDropzone } from "@/components/common/FileDropzone";
import { useSettings } from "@/hooks/useSettings";
import { toApiError } from "@/lib/api";

/** "Classic mode": the original single-page MAL-LLM flow against POST /generate-mal (UI spec §4). */
export default function ClassicPage() {
  const { settings, ready, setOpen } = useSettings();
  const [prompt, setPrompt] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ status: string; compiler_status: string; mal_code: string } | null>(null);
  const geminiKey = settings.providers.gemini?.apiKey ?? "";

  const submit = async () => {
    setBusy(true);
    setResult(null);
    try {
      const form = new FormData();
      form.append("prompt", prompt);
      if (geminiKey) form.append("api_key", geminiKey); // the original contract (per-request Gemini key)
      files.forEach((f) => form.append("files", f));
      const response = await fetch("/generate-mal", { method: "POST", body: form });
      if (!response.ok) throw await toApiError(response);
      const data = await response.json();
      setResult(data);
      toast.success(data.compiler_status.split("\n")[0]);
    } catch (error) {
      toast.error("Generation failed", { description: error instanceof Error ? error.message : String(error) });
    } finally {
      setBusy(false);
    }
  };

  const configured = Boolean(geminiKey) || ready;
  return (
    <div className="min-h-screen">
      <AppHeader />
      <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
        <p className="text-sm text-muted-foreground">
          Classic mode: the original MAL-LLM flow (text → compiled .mal) without gates or LCO. For the full lifecycle use a <Link to="/?new=1" className="text-primary hover:underline">new run</Link>.
        </p>
        <div className="glass-card space-y-4 p-5">
          <FileDropzone files={files} onChange={setFiles} disabled={busy} />
          <Textarea rows={6} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder={configured ? "Describe the threats the language must cover…" : "Configure API settings first..."} disabled={!configured || busy} className="glass-input" aria-label="Prompt" />
          <div className="flex justify-between">
            {!configured ? (
              <Button variant="outline" onClick={() => setOpen(true)}>
                Configure API settings
              </Button>
            ) : (
              <span />
            )}
            <Button onClick={submit} disabled={!configured || busy || !prompt.trim()} className="glow-button">
              {busy ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Send className="mr-2 h-4 w-4" />} Send
            </Button>
          </div>
        </div>
        {result && (
          <div className="space-y-3 fade-in">
            <p className="whitespace-pre-wrap rounded-lg border border-border bg-card p-3 font-mono text-xs">{result.compiler_status}</p>
            <CodeView value={result.mal_code} language="mal" filename="generated.mal" />
          </div>
        )}
      </main>
    </div>
  );
}
