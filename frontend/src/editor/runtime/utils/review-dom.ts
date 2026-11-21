export function removeReviewActionElements(root: ParentNode) {
  root
    .querySelectorAll(
      '.review-change-actions, [data-html-editor-artifact="review-actions-anchor"]'
    )
    .forEach((element) => {
      element.remove();
    });
}

export function removeEditorArtifactElements(root: ParentNode) {
  root
    .querySelectorAll(
      '[data-html-editor-artifact], [data-conversion-critic-review-nav-ui]'
    )
    .forEach((element) => {
      element.remove();
    });
}

export function cleanChangePresentationStyles(html: string) {
  const template = document.createElement('template');
  template.innerHTML = html;
  template.content
    .querySelectorAll<HTMLElement>('.review-change--block')
    .forEach((element) => {
      element.classList.remove('review-change--block');
      if (!element.getAttribute('class')?.trim()) {
        element.removeAttribute('class');
      }
    });
  removeReviewActionElements(template.content);
  removeEditorArtifactElements(template.content);
  return template.innerHTML;
}

export function getCleanReviewDomHtml(root: ParentNode) {
  const template = document.createElement('template');
  const container = document.createElement('div');
  container.append(
    ...Array.from(root.childNodes).map((node) => node.cloneNode(true))
  );
  template.content.append(container);
  removeReviewActionElements(template.content);
  removeEditorArtifactElements(template.content);
  template.content
    .querySelectorAll<HTMLElement>(
      'add.review-change--block, del.review-change--block'
    )
    .forEach((element) => {
      element.classList.remove('review-change--block');
      if (!element.getAttribute('class')?.trim()) {
        element.removeAttribute('class');
      }
    });
  return container.innerHTML;
}
