import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-markup_remove'
  })
  export class VtIconMarkupRemove {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g fill="currentColor" fill-rule="evenodd" clip-path="url(#a)" clip-rule="evenodd"><path d="M20 4H4c-.27 0-.52.1-.71.29-.18.19-.29.44-.29.71v4c0 .27.1.52.29.71.19.18.44.29.71.29h16c.27 0 .52-.1.71-.29.18-.19.29-.44.29-.71V5c0-.27-.1-.52-.29-.71-.19-.18-.44-.29-.71-.29M10 8H9V6h1zM5 8V6h2v2zm7 9.414 2.121 2.121 1.415-1.414L13.414 16l2.122-2.121-1.415-1.415L12 14.587l-2.121-2.122-1.415 1.415L10.586 16l-2.122 2.121 1.415 1.415z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  