/** Plain-words help for terms a person new to the project meets on Training and Releases. */
export const GLOSSARY = {
  golden: "Fixed test pictures the models never learn from. They are used to score a model.",
  exam: "Pictures used to check the front finder before it may go on one pilot gate.",
  mAP: "How well the boxes match the people's boxes, from 0 to 1. Higher is better.",
  epoch: "One pass over all the training pictures.",
  candidate: "Trained, but not yet the model in use. A front finder may run on one pilot gate.",
  champion: "The model in use today.",
} as const;

export type GlossaryTerm = keyof typeof GLOSSARY;
