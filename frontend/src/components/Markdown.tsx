import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { rehypeFinanceTables } from "../lib/tables";

const cx = (...c: (string | undefined | false)[]) => c.filter(Boolean).join(" ");

// Raw HTML in answers is never rendered (skipHtml, no rehype-raw).
const components: Components = {
  p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-6 marker:text-slate-400">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-6 marker:text-slate-500">{children}</ol>,
  strong: ({ children }) => <strong className="font-semibold text-slate-950">{children}</strong>,
  code: ({ children }) => <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.9em]">{children}</code>,
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto rounded-lg border border-slate-200">
      <table className="answer-table min-w-full border-collapse text-sm">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-slate-50">{children}</thead>,
  tr: ({ children, className }) => <tr className={cx("border-t border-slate-200 first:border-t-0", className)}>{children}</tr>,
  th: ({ children, className, style }) => (
    <th
      scope="col"
      style={style}
      className={cx(
        "border-b border-slate-200 px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-slate-600",
        className,
      )}
    >
      {children}
    </th>
  ),
  td: ({ children, className, style }) => (
    <td style={style} className={cx("px-3 py-2 align-top text-slate-800", className)}>
      {children}
    </td>
  ),
  a: ({ children, href }) => (
    <a href={href} className="text-teal-800 underline" target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
};

export function Markdown({ text }: { text: string }) {
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeFinanceTables]} skipHtml components={components}>
      {text}
    </ReactMarkdown>
  );
}
