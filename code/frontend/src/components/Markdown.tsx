import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * Model output is untrusted. react-markdown builds React elements (never HTML strings), shows
 * raw HTML as plain text, and drops unsafe link protocols; the overrides below close what is left.
 */
const COMPONENTS: Components = {
  a: ({ node: _node, href, children, ...rest }) => {
    // A blocked URL arrives empty: as a link it would reload the page and lose the typed key.
    if (!href) return <span>{children}</span>;
    if (href.startsWith("#")) {
      return (
        <a {...rest} href={href}>
          {children}
        </a>
      );
    }
    return (
      <a {...rest} href={href} target="_blank" rel="noopener noreferrer nofollow">
        {children}
      </a>
    );
  },
  // Showing an image fetches its URL, which can carry data out. Only the description is kept.
  img: ({ alt }) => <span className="md-image">[그림: {alt || "설명 없음"}]</span>,
  table: ({ node: _node, ...props }) => (
    <div className="table-wrap">
      <table {...props} />
    </div>
  ),
};

const PLUGINS = [remarkGfm];

export default function Markdown({ text, typing = false }: { text: string; typing?: boolean }) {
  return (
    <div className={typing ? "markdown typing" : "markdown"}>
      <ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS}>
        {text}
      </ReactMarkdown>
    </div>
  );
}
