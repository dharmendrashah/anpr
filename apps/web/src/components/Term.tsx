import type { ReactNode } from "react";
import { GLOSSARY, type GlossaryTerm } from "../lib/glossary";

/** A word with its plain meaning on hover (and for screen readers through `title`). */
export function Term({ term, children }: { term: GlossaryTerm; children?: ReactNode }) {
  return (
    <abbr title={GLOSSARY[term]} className="cursor-help underline decoration-dotted underline-offset-4">
      {children ?? term}
    </abbr>
  );
}
