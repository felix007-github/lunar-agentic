import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-add_doc'
  })
  export class VtIconAddDoc {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g fill="currentColor" clip-path="url(#a)"><path d="M4.11 4.244a2 2 0 0 1 2-2h8l6 6V13h-2V9.244h-5v-5h-7v16h7.08c.12.7.37 1.38.73 2H6.11c-1.11 0-2-.89-2-2z"/><path d="M8.11 14.244v-2h8v2zm0 4v-2h5v2zM15 18h3v-3h2v3h3v2h-3v3h-2v-3h-3z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  