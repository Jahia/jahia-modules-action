export interface Route {
  readonly triggerLabel: string;
  readonly targetRepo: string;
}

export interface LabelSpec {
  readonly name: string;
  readonly color: string;
}

export const DEFAULT_LABEL_COLOR = 'e327ae';

// "LABEL:REPOSITORY" routes issues labeled LABEL to REPOSITORY.
// A bare "REPOSITORY" keeps the behavior of the original action: the label and the repository share the name.
export const parseRouter = (router: string): Route => {
  const [first, second] = router.split(':').map((part) => part.trim());
  return { triggerLabel: first, targetRepo: second || first };
};

// "LABEL" or "LABEL:HEXCOLOR"; the color of the original action when none is given.
export const parseLabel = (applyLabel: string): LabelSpec => {
  const [name, color] = applyLabel.split(':').map((part) => part.trim());
  return { name, color: color || DEFAULT_LABEL_COLOR };
};
