import type { TopicCitation, TopicSourceItem } from "../../api";
import { formatDate } from "../../lib/format";
import { CitedText, SourceNumber } from "../ui/CitedText";

// What a topic says and where it comes from: its caption and brief with the sources each sentence is taken from, and
// the sources. Shared by the work panel's Topic tab and the topics card's popup.
export function TopicFacts({
  caption,
  brief,
  sources,
  citations,
}: {
  caption: string;
  brief: string;
  sources: TopicSourceItem[];
  citations: TopicCitation[];
}) {
  return (
    <>
      {caption && (
        <section className="ui-wp-section" aria-label="Caption">
          <h4 className="ui-wp-section-title">Caption</h4>
          <p className="ui-wp-text">
            <CitedText text={caption} part="caption" citations={citations} sources={sources} />
          </p>
        </section>
      )}
      {brief && (
        <section className="ui-wp-section" aria-label="Short brief">
          <h4 className="ui-wp-section-title">Short brief</h4>
          <p className="ui-wp-text">
            <CitedText text={brief} part="brief" citations={citations} sources={sources} />
          </p>
        </section>
      )}

      {sources.length > 0 && (
        <section className="ui-wp-section" aria-label="Sources">
          <h4 className="ui-wp-section-title">
            {sources.length === 1 ? "Source" : `Based on ${sources.length} sources`}
          </h4>
          <ol className="ui-wp-sources">
            {sources.map((s, i) => (
              <li key={`${s.url}-${i}`}>
                <SourceNumber n={i + 1} />
                <span className="ui-wp-source-text">
                  <span className="ui-wp-source-name">
                    {[s.is_primary && sources.length > 1 ? "Main" : "", s.source, s.published ? formatDate(s.published, "") : ""]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noreferrer" className="ui-wp-source-link" title={s.title}>
                      {s.title || s.url}
                    </a>
                  ) : (
                    <span className="ui-wp-source-link">{s.title}</span>
                  )}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
    </>
  );
}
