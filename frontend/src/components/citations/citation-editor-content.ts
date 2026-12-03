const documentTags = new Set(
  "a abbr article aside b blockquote br caption cite code col colgroup dd del div dl dt em figcaption figure h1 h2 h3 h4 h5 h6 hr i img ins kbd li main mark ol p pre q s samp section small span strong sub sup table tbody td tfoot th thead tr u ul var".split(" "),
);

const discardedContent = "title, script, style, noscript, template, iframe, object, embed, svg, math, audio, video";
const citationAttributes = new Set(["data-citation-id", "data-citation-status"]);
const documentAttributes = new Set(["colspan", "rowspan", "span", "scope", "start", "reversed", "value", "alt", "width", "height", "lang", "dir", "title"]);
const embeddedImage = /^data:image\/(?:png|jpeg|gif|webp);base64,[a-z\d+/=\s]+$/i;

/** Project uploaded HTML into inert document markup before mounting it in the application. */
export function prepareCitationEditorContent(html: string) {
  const template = document.createElement("template");
  template.innerHTML = html;
  template.content.querySelectorAll(discardedContent).forEach(element => element.remove());

  for (const element of template.content.querySelectorAll("*")) {
    if (!documentTags.has(element.localName)) {
      while (element.firstChild) element.before(element.firstChild);
      element.remove();
      continue;
    }
    for (const { name, value } of [...element.attributes]) {
      if (documentAttributes.has(name) || citationAttributes.has(name)) continue;
      if (name === "data-type" && value.toLowerCase() === "citation") continue;
      if (element.localName === "img" && name === "src" && embeddedImage.test(value)) continue;
      element.removeAttribute(name);
    }
    if (element.getAttribute("data-type")?.toLowerCase() === "citation" &&
        element.getAttribute("data-citation-status") === "accepted") {
      element.setAttribute("data-anno", '{"unverified":true}');
    }
    if (element.localName === "img" && !element.hasAttribute("src")) {
      element.replaceWith(element.getAttribute("alt") || "");
    }
  }
  return template.innerHTML;
}
