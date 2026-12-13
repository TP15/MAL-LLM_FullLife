import { useRef, useState } from "react";
import { FileText, Image as ImageIcon, Upload, X } from "lucide-react";
import { cn } from "@/lib/utils";

export const IMAGE_ACCEPT = ".png,.jpg,.jpeg,.gif,.webp";
const ACCEPT = `.pdf,.doc,.docx,.txt,.md,.csv,.json,.yaml,.yml,${IMAGE_ACCEPT}`;

/** PNG, JPEG, GIF or WEBP: described as text by a vision model and reviewed (D-037). */
export const isImageFile = (f: File) => /\.(png|jpe?g|gif|webp)$/i.test(f.name) || /^image\/(png|jpeg|gif|webp)$/.test(f.type);

/** Upload zone of the original frontend ("PDF, DOC, TXT, MD, CSV, JSON"), reused in all stages. */
export function FileDropzone({ files, onChange, disabled, accept = ACCEPT, hint }: { files: File[]; onChange: (files: File[]) => void; disabled?: boolean; accept?: string; hint?: string }) {
  const [active, setActive] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const add = (list: FileList | null) => list && onChange([...files, ...Array.from(list)]);
  return (
    <div className="space-y-2">
      <div
        role="button"
        tabIndex={0}
        aria-disabled={disabled}
        onClick={() => !disabled && input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && !disabled && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setActive(true);
        }}
        onDragLeave={() => setActive(false)}
        onDrop={(e) => {
          e.preventDefault();
          setActive(false);
          if (!disabled) add(e.dataTransfer.files);
        }}
        className={cn("upload-zone flex cursor-pointer flex-col items-center gap-1 px-4 py-5 text-center", active && "upload-zone-active", disabled && "opacity-50 cursor-not-allowed")}
      >
        <Upload className="h-5 w-5 text-muted-foreground" aria-hidden />
        <p className="text-sm">Drop files here or click to upload</p>
        <p className="text-xs text-muted-foreground">{hint ?? "PDF, DOCX, TXT, MD, CSV, JSON – images (PNG, JPG, WEBP, GIF) are described as text"}</p>
        <input ref={input} type="file" multiple accept={accept} className="hidden" onChange={(e) => {
            add(e.target.files);
            e.target.value = ""; // the same file can be chosen again after it was removed
          }} />
      </div>
      {files.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="flex items-center gap-1 rounded-md bg-surface-elevated px-2 py-1 text-xs">
              {isImageFile(f) ? <ImageIcon className="h-3 w-3" aria-hidden /> : <FileText className="h-3 w-3" aria-hidden />} {f.name}
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => onChange(files.filter((_, j) => j !== i))}>
                <X className="h-3 w-3 text-muted-foreground hover:text-foreground" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Text of uploaded text files, appended to stage 2/3 inputs (binary formats only in stage 1). */
export async function readTextFiles(files: File[]): Promise<{ text: string; skipped: string[] }> {
  const parts: string[] = [];
  const skipped: string[] = [];
  for (const f of files) {
    if (/\.(txt|md|csv|json|ya?ml)$/i.test(f.name)) parts.push(`\n\n--- ${f.name} ---\n${await f.text()}`);
    else skipped.push(f.name);
  }
  return { text: parts.join(""), skipped };
}
