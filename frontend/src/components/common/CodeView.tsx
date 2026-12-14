import { forwardRef, useImperativeHandle, useMemo, useRef } from "react";
import CodeMirror, { type ReactCodeMirrorRef } from "@uiw/react-codemirror";
import { json } from "@codemirror/lang-json";
import { yaml } from "@codemirror/lang-yaml";
import { EditorView } from "@codemirror/view";
import { Copy, Download } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { malLanguage } from "@/lib/mal-language";
import { downloadText } from "@/lib/format";
import { useTheme } from "@/lib/theme";

export type CodeLanguage = "mal" | "json" | "yaml" | "text" | "markdown";

export interface CodeViewHandle {
  goToLine: (line: number) => void;
}

interface Props {
  value: string;
  language: CodeLanguage;
  filename?: string;
  editable?: boolean;
  onChange?: (value: string) => void;
  height?: string;
}

const extensionsFor = (language: CodeLanguage) =>
  language === "mal" ? [malLanguage] : language === "json" ? [json()] : language === "yaml" ? [yaml()] : [];

/** Code viewer with line numbers, highlighting, copy and download (UI spec §3). */
export const CodeView = forwardRef<CodeViewHandle, Props>(function CodeView(
  { value, language, filename, editable = false, onChange, height = "60vh" },
  ref,
) {
  const editor = useRef<ReactCodeMirrorRef>(null);
  const { theme } = useTheme();
  const extensions = useMemo(() => [...extensionsFor(language), EditorView.lineWrapping], [language]);

  useImperativeHandle(ref, () => ({
    goToLine(line: number) {
      const view = editor.current?.view;
      if (!view) return;
      const target = view.state.doc.line(Math.min(Math.max(line, 1), view.state.doc.lines));
      view.dispatch({ selection: { anchor: target.from, head: target.to }, effects: EditorView.scrollIntoView(target.from, { y: "center" }) });
      view.focus();
    },
  }));

  return (
    <div className="rounded-lg border border-border overflow-hidden">
      <div className="flex items-center justify-between bg-card px-3 py-1.5 border-b border-border">
        <span className="font-mono text-xs text-muted-foreground">{filename ?? language}</span>
        <div className="flex gap-1">
          <Button
            variant="ghost"
            size="sm"
            className="h-7 px-2"
            onClick={() => navigator.clipboard.writeText(value).then(() => toast.success("Copied"))}
            aria-label="Copy"
          >
            <Copy className="h-3.5 w-3.5" />
          </Button>
          {filename && (
            <Button variant="ghost" size="sm" className="h-7 px-2" onClick={() => downloadText(filename, value)} aria-label="Download">
              <Download className="h-3.5 w-3.5" />
            </Button>
          )}
        </div>
      </div>
      <CodeMirror
        ref={editor}
        value={value}
        height={height}
        theme={theme}
        editable={editable}
        readOnly={!editable}
        extensions={extensions}
        onChange={onChange}
        basicSetup={{ lineNumbers: true, foldGutter: true, highlightActiveLine: editable }}
      />
    </div>
  );
});
