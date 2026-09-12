import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-bold_underline'
  })
  export class VtIconBoldUnderline {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g fill="currentColor" clip-path="url(#a)"><path fill-rule="evenodd" d="M13.197 3h-2.431L5 17h3.24l1.113-2.966h5.181L15.684 17H19zm-2.921 8.424 1.62-4.35 1.64 4.35z" clip-rule="evenodd"/><path d="M19 19H5v2h14z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  