/** Plain-words help for terms a person new to the project meets on Training and Releases. */
export const GLOSSARY = {
  golden: "Fixed test pictures the models never learn from. They are used to score a model.",
  exam: "Pictures used to check the front finder before it may go on one pilot gate.",
  epoch: "One pass over all the training pictures.",
  candidate: "Trained, but not chosen. A front finder may run on one pilot gate.",
} as const;

export type GlossaryTerm = keyof typeof GLOSSARY;
