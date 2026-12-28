// Which line the caret of a text box is on, as the person sees it: long lines wrap, so counting line breaks isn't
// enough. The text is laid out again in a hidden box of the same width and font, with a mark where the caret is.

const COPIED = [
  "boxSizing", "width", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth",
  "borderRightWidth", "borderBottomWidth", "borderLeftWidth", "fontFamily", "fontSize", "fontWeight", "fontStyle",
  "fontVariantNumeric", "letterSpacing", "wordSpacing", "lineHeight", "textTransform", "textIndent", "tabSize",
] as const;

export function caretEdge(el: HTMLTextAreaElement): { firstLine: boolean; lastLine: boolean } {
  const { value, selectionStart: at } = el;
  const style = window.getComputedStyle(el);
  const box = document.createElement("div");
  for (const name of COPIED) box.style[name] = style[name];
  Object.assign(box.style, {
    position: "absolute",
    top: "0",
    left: "-9999px",
    visibility: "hidden",
    borderStyle: "solid",
    whiteSpace: "pre-wrap",
    overflowWrap: "break-word",
  });
  const mark = () => {
    const span = document.createElement("span");
    span.textContent = "\u200b"; // no width, and a line of its own height
    return span;
  };
  const start = mark();
  const caret = mark();
  const end = mark();
  box.append(start, value.slice(0, at), caret, value.slice(at), end);
  document.body.append(box);
  const top = caret.offsetTop;
  const edge = { firstLine: top <= start.offsetTop, lastLine: top >= end.offsetTop };
  box.remove();
  return edge;
}
