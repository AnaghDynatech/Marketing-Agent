import type { ReactNode } from "react";

export interface Fact {
  label: string;
  value: ReactNode;
}

// Label / value rows inside a card ("Status: Ready", "Token expires: 3 Feb 2027").
// Labels in a narrow column on the left; stacked under each other at <=520px.
export function FactList({ facts, label }: { facts: Fact[]; label?: string }) {
  return (
    <dl className="ui-facts" aria-label={label}>
      {facts.map((fact) => (
        <div className="ui-facts-row" key={fact.label}>
          <dt>{fact.label}</dt>
          <dd>{fact.value}</dd>
        </div>
      ))}
    </dl>
  );
}
