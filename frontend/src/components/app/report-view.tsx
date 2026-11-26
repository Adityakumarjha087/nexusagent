"use client";

import Link from "next/link";
import { useMemo } from "react";
import ReactMarkdown from "react-markdown";
import rehypeSlug from "rehype-slug";
import remarkGfm from "remark-gfm";

import { buildToc, linkCitations } from "@/lib/run-state";
import type { Source } from "@/lib/types";

export function splitReport(markdown: string): string {
  return markdown.split(/\n## Sources\n/)[0];
}

export function ReportView({ markdown, sources }: { markdown: string; sources: Source[] }) {
  const body = useMemo(() => linkCitations(splitReport(markdown)), [markdown]);
  const toc = useMemo(() => buildToc(splitReport(markdown)), [markdown]);

  return (
    <div className="grid gap-8 lg:grid-cols-[220px_minmax(0,1fr)]">
      <nav aria-label="Table of contents" className="lg:sticky lg:top-20 lg:self-start">
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Contents</h2>
        <ol className="space-y-1 text-sm" data-testid="report-toc">
          {toc.map((entry) => (
            <li key={entry.id} className={entry.level === 3 ? "pl-3" : undefined}>
              <a href={`#${entry.id}`} className="line-clamp-2 text-muted-foreground hover:text-foreground">
                {entry.text}
              </a>
            </li>
          ))}
          <li>
            <a href="#sources" className="text-muted-foreground hover:text-foreground">
              Sources ({sources.length})
            </a>
          </li>
        </ol>
      </nav>
      <article className="report-prose max-w-none" data-testid="report-body">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          rehypePlugins={[rehypeSlug]}
          components={{
            a: ({ href, children }) =>
              href?.startsWith("#source-") ? (
                <a href={href} className="citation" aria-label={`Citation ${String(children).replace(/[[\]]/g, "")}`}>
                  {children}
                </a>
              ) : (
                <a href={href} target="_blank" rel="noreferrer noopener">
                  {children}
                </a>
              ),
          }}
        >
          {body}
        </ReactMarkdown>
        <h2 id="sources">Sources</h2>
        <ol className="sources-list" data-testid="sources-list">
          {sources.map((s) => (
            <li key={s.id} id={`source-${s.id}`} value={s.id}>
              <Link href={s.url} target="_blank" rel="noreferrer noopener" className="font-medium">
                {s.title || s.url}
              </Link>
              <span className="block text-xs text-muted-foreground">
                {new URL(s.url).hostname}
                {s.published ? ` · ${s.published}` : ""}
              </span>
              {s.snippet && <span className="mt-1 block text-sm text-muted-foreground">{s.snippet}</span>}
            </li>
          ))}
        </ol>
      </article>
    </div>
  );
}
