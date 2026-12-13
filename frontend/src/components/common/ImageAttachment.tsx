import { useState } from "react";
import { Image as ImageIcon, Pencil, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Pill } from "@/components/common/StatusChip";
import { notifyError } from "@/hooks/useAction";
import { useRefreshRun } from "@/hooks/useRun";
import { useSettings } from "@/hooks/useSettings";
import { api } from "@/lib/api";
import type { AttachmentRef, ImageDescription, LCO } from "@/lib/types";

/** The current description of an image of ``stage`` (a correction supersedes the model's text). */
export function currentDescription(lco: LCO, stage: string, sha256: string): ImageDescription | undefined {
  return (lco.image_descriptions ?? []).filter((i) => i.stage === stage && i.sha256 === sha256).at(-1);
}

/**
 * An image attachment of the user intent with the text that stands for it (D-037). The copilot never
 * sees the image: the supervisor checks the description and corrects it if needed.
 */
export function ImageAttachment({ lco, attachment }: { lco: LCO; attachment: AttachmentRef }) {
  const { settings, ready, setOpen } = useSettings();
  const refresh = useRefreshRun(lco.run_id);
  const current = currentDescription(lco, "dsl", attachment.sha256);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const actor = settings.supervisor.trim();

  const act = async (label: string, action: () => Promise<unknown>, done: string) => {
    setBusy(label);
    try {
      await action();
      toast.success(done);
      await refresh();
      return true;
    } catch (error) {
      notifyError(error);
      return false;
    } finally {
      setBusy(null);
    }
  };
  const describe = () => act("Describing the image…", () => api.describeAttachment(lco.run_id, attachment.sha256), "Image described – please check the text");
  const save = async () => {
    if (await act("Saving…", () => api.correctImage(lco.run_id, current!.image_id, text.trim(), actor), "Correction saved")) {
      setEditing(false);
      setText("");
    }
  };

  return (
    <div className="grid gap-3 rounded-md border border-border p-3 sm:grid-cols-[160px_1fr]">
      <a href={api.attachmentUrl(lco.run_id, attachment.sha256)} target="_blank" rel="noreferrer" className="block">
        <img src={api.attachmentUrl(lco.run_id, attachment.sha256)} alt={attachment.filename} className="max-h-40 w-full rounded object-contain bg-surface-elevated" />
      </a>
      <div className="space-y-2 text-sm">
        <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <ImageIcon className="h-3 w-3" aria-hidden /> {attachment.filename}
          {current && <Pill>{current.created_by === "human" ? `corrected by ${current.actor}` : `described by ${current.model}`}</Pill>}
        </p>
        {!current && (
          <>
            <p className="text-xs text-muted-foreground">
              The copilot only reads text: this image is described by a vision model first. Describe it now to check the text before generating (otherwise “Generate language” does it).
            </p>
            <Button size="sm" variant="outline" onClick={ready ? describe : () => setOpen(true)} disabled={Boolean(busy)}>
              <Sparkles className="mr-1 h-3.5 w-3.5" /> {busy ?? (ready ? "Describe image" : "Configure API settings first…")}
            </Button>
          </>
        )}
        {current && !editing && (
          <>
            <p className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded bg-surface-elevated p-2 text-xs">{current.text}</p>
            <p className="text-xs text-warn">Written by a model from the image: check it against the image. The copilot sees only this text.</p>
            <Button size="sm" variant="outline" onClick={() => { setText(current.text); setEditing(true); }}>
              <Pencil className="mr-1 h-3.5 w-3.5" /> Correct…
            </Button>
          </>
        )}
        {current && editing && (
          <>
            <Textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} className="glass-input text-xs" aria-label={`Description of ${attachment.filename}`} />
            {!actor && <p className="text-xs text-warn">Enter your supervisor name in the settings first.</p>}
            <div className="flex gap-2">
              <Button size="sm" onClick={save} disabled={!text.trim() || !actor || Boolean(busy)}>Save correction</Button>
              <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setText(""); }} disabled={Boolean(busy)}>Cancel</Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
