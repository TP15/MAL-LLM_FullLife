import CodeMirrorMerge from "react-codemirror-merge";
import { EditorView } from "@codemirror/view";
import { EditorState } from "@codemirror/state";
import { json } from "@codemirror/lang-json";
import { malLanguage } from "@/lib/mal-language";
import { useTheme } from "@/lib/theme";
import type { CodeLanguage } from "./CodeView";

const Original = CodeMirrorMerge.Original;
const Modified = CodeMirrorMerge.Modified;

/** Side-by-side diff of two artifact versions (UI spec §6.1). */
export function DiffView({ left, right, language, leftLabel, rightLabel }: { left: string; right: string; language: CodeLanguage; leftLabel: string; rightLabel: string }) {
  const { theme } = useTheme();
  const lang = language === "mal" ? [malLanguage] : language === "json" ? [json()] : [];
  const readonly = [EditorView.editable.of(false), EditorState.readOnly.of(true), EditorView.lineWrapping, ...lang];
  return (
    <div className="rounded-lg border border-border overflow-hidden">
      <div className="grid grid-cols-2 bg-card border-b border-border text-xs font-mono text-muted-foreground">
        <span className="px-3 py-1.5">{leftLabel}</span>
        <span className="px-3 py-1.5 border-l border-border">{rightLabel}</span>
      </div>
      <div className="max-h-[60vh] overflow-auto">
        <CodeMirrorMerge theme={theme} orientation="a-b" collapseUnchanged={{ margin: 3, minSize: 6 }}>
          <Original value={left} extensions={readonly} />
          <Modified value={right} extensions={readonly} />
        </CodeMirrorMerge>
      </div>
    </div>
  );
}
