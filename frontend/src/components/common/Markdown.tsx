import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { isElementName } from "@/lib/elements";
import { DecisionChip, ElementChip } from "./Chips";

// LLM output is rendered as Markdown WITHOUT raw HTML (react-markdown ignores HTML unless a rehype
// plugin enables it) and never via dangerouslySetInnerHTML (UI spec §10). Decision references
// (D-012) become clickable chips; inline code that is a qualified element name becomes an element chip.

const DECISION = /\[?\b(D-\d{3,})\b\]?/g;

function withDecisionLinks(markdown: string): string {
  return markdown.replace(DECISION, (_m, id: string) => `[${id}](#decision-${id})`);
}

export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose prose-invert prose-sm max-w-none prose-headings:font-semibold prose-table:text-sm prose-code:before:content-none prose-code:after:content-none">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          a: ({ href, children: label }) => {
            if (href?.startsWith("#decision-")) return <DecisionChip id={href.slice("#decision-".length)} />;
            const safe = href && /^(https?:|mailto:|#)/.test(href) ? href : undefined;
            return (
              <a href={safe} target="_blank" rel="noopener noreferrer" className="text-primary">
                {label}
              </a>
            );
          },
          code: ({ children: code, className }) => {
            const text = String(code ?? "");
            if (!className && isElementName(text)) return <ElementChip name={text} />;
            return <code className={className}>{code}</code>;
          },
          img: () => null, // no remote images from model output
        }}
      >
        {withDecisionLinks(children)}
      </ReactMarkdown>
    </div>
  );
}
