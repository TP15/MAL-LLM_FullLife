import ReactMarkdown from "react-markdown";
import { Link } from "react-router-dom";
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

export function Markdown({
  children,
  decisionLinks = true,
  resolveLink,
}: {
  children: string;
  /** turn D-xxx into decision chips of the open run (off for project documentation) */
  decisionLinks?: boolean;
  /** maps a relative link to an in-app route (documentation page); null keeps it inert */
  resolveLink?: (href: string) => string | null;
}) {
  return (
    <div className="prose prose-sm max-w-none dark:prose-invert prose-headings:font-semibold prose-a:text-link prose-table:text-sm prose-code:before:content-none prose-code:after:content-none">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          a: ({ href, children: label }) => {
            if (href?.startsWith("#decision-")) return <DecisionChip id={href.slice("#decision-".length)} />;
            const internal = href && resolveLink && !/^[a-z]+:/i.test(href) ? resolveLink(href) : null;
            if (internal)
              return (
                <Link to={internal} className="link">
                  {label}
                </Link>
              );
            const safe = href && /^(https?:|mailto:|#)/.test(href) ? href : undefined;
            if (!safe) return <span>{label}</span>; // relative link outside the app: plain text
            return (
              <a href={safe} target="_blank" rel="noopener noreferrer" className="link">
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
        {decisionLinks ? withDecisionLinks(children) : children}
      </ReactMarkdown>
    </div>
  );
}
