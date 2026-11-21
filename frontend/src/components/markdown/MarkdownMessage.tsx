import { createContext, memo, useContext, useDeferredValue, useMemo } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { MathLiveFormula } from "./MathLiveContent";
import { prepareMessageMarkdown } from "../../utils/markdown/markdown-content";
import "./markdown-message.scss";

const FormulaContext = createContext<ReturnType<typeof prepareMessageMarkdown>["formulas"]>(new Map());
const remarkPlugins = [remarkGfm];

const MessageCode: Components["code"] = ({ children, className }) => {
  const formulas = useContext(FormulaContext);
  const formula = typeof children === "string" ? formulas.get(children) : undefined;
  return formula
    ? <MathLiveFormula latex={formula.value} display={formula.display} />
    : <code className={className}>{children}</code>;
};

const components: Components = {
  code: MessageCode,
  a: ({ href, children, title }) => href && /^(https?:\/\/|mailto:)/i.test(href)
    ? <a href={href} title={title} target="_blank" rel="noopener noreferrer">{children}</a>
    : <span>{children}</span>,
  // Model-generated image URLs are displayed as descriptions, not fetched automatically.
  img: ({ alt }) => <span className="ai-markdown__image-alt">{alt || "图片"}</span>,
  table: ({ children }) => <div className="ai-markdown__table-scroll"><table>{children}</table></div>,
};

export const MarkdownMessage = memo(function MarkdownMessage({
  text,
  streaming = false,
}: {
  text: string;
  streaming?: boolean;
}) {
  const deferredText = useDeferredValue(text);
  const renderedText = streaming ? deferredText : text;
  const { markdown, formulas } = useMemo(
    () => prepareMessageMarkdown(renderedText, streaming),
    [renderedText, streaming],
  );
  return (
    <div className="ai-markdown">
      <FormulaContext.Provider value={formulas}>
        <Markdown remarkPlugins={remarkPlugins} components={components}>{markdown}</Markdown>
      </FormulaContext.Provider>
    </div>
  );
});
