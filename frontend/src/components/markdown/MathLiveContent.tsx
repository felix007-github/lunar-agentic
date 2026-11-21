import { useEffect, useMemo, useRef } from "react";
import { parseMathContent, type MathDisplay } from "../../utils/markdown/math-content";

type MathfieldPreviewElement = HTMLElement & {
  readOnly: boolean;
  smartFence: boolean;
  value: string;
  setValue?: (
    value: string,
    options?: { silenceNotifications?: boolean },
  ) => void;
};

export function MathLiveFormula({
  latex,
  display = "inline",
  className = "",
}: {
  latex: string;
  display?: MathDisplay;
  className?: string;
}) {
  const hostRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) {
      return;
    }

    let disposed = false;
    const mount = () => {
      if (disposed || hostRef.current !== host) {
        return;
      }
      const mathfield = document.createElement(
        "math-field",
      ) as MathfieldPreviewElement;
      mathfield.className = "ai-math-live__field";
      mathfield.readOnly = true;
      mathfield.smartFence = true;
      mathfield.tabIndex = -1;
      mathfield.setAttribute("read-only", "");
      mathfield.setAttribute("contenteditable", "false");
      mathfield.setAttribute("aria-label", `Formula: ${latex}`);
      if (mathfield.setValue) {
        mathfield.setValue(latex, { silenceNotifications: true });
      } else {
        mathfield.value = latex;
      }
      host.replaceChildren(mathfield);
      host.dataset.ready = "true";
    };

    if (customElements.get("math-field")) {
      mount();
    } else {
      void customElements.whenDefined("math-field").then(mount);
    }

    return () => {
      disposed = true;
      delete host.dataset.ready;
      host.replaceChildren();
    };
  }, [latex]);

  return (
    <span
      ref={hostRef}
      className={`ai-math-live ai-math-live--${display}${
        className ? ` ${className}` : ""
      }`}
      data-latex={latex || "∅"}
      title={latex}
    />
  );
}

export function MathLiveContent({ text }: { text: string }) {
  const segments = useMemo(() => parseMathContent(text), [text]);
  return (
    <span className="ai-math-content">
      {segments.map((segment, index) =>
        segment.type === "text" ? (
          <span key={`text-${index}`}>{segment.value}</span>
        ) : (
          <MathLiveFormula
            key={`math-${index}`}
            latex={segment.value}
            display={segment.display}
          />
        ),
      )}
    </span>
  );
}
