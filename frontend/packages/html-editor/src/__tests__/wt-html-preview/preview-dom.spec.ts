// @ts-nocheck
import { prepareHtmlPreview } from '../../components/wt-html-preview/preview-dom';

describe('prepareHtmlPreview', () => {
  it('sanitizes unsafe markup and builds collapsible document sections', () => {
    const html = prepareHtmlPreview(`
      <html>
        <body>
          <div data-type="front_matter" onclick="alert(1)">
            <script>alert(1)</script>
            <a href="javascript:alert(1)">Unsafe link</a>
            <p>Act No. 15 of 2022</p>
          </div>
        </body>
      </html>
    `);
    const document = new DOMParser().parseFromString(html, 'text/html');
    const section = document.querySelector<HTMLElement>('.html-preview__section');

    expect(document.querySelector('script')).toBeNull();
    expect(section?.hasAttribute('onclick')).toBe(false);
    expect(document.querySelector('a')?.hasAttribute('href')).toBe(false);
    expect(section?.querySelector('.html-preview__section-title')?.textContent).toBe(
      'Front Matter',
    );
    expect(section?.querySelector('.html-preview__section-body')?.textContent).toContain(
      'Act No. 15 of 2022',
    );
  });

  it('adds page markers and horizontal table containers', () => {
    const html = prepareHtmlPreview(`
      <div data-type="content">
        <!-- page_number: 12 -->
        <table><tbody><tr><td>A</td><td>B</td></tr></tbody></table>
      </div>
    `);
    const document = new DOMParser().parseFromString(html, 'text/html');

    expect(document.querySelector('#html-page-section-12')?.textContent).toBe(
      'Page 12',
    );
    expect(
      document.querySelector('.html-preview__table-scroll > table'),
    ).not.toBeNull();
  });
});
