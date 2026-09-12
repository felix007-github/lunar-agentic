import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-save_and_close'
  })
  export class VtIconSaveAndClose {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" d="M5 3c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h7.8c-.4-.6-.6-1.3-.7-2H5V5h11.2L19 7.8V12c.7.1 1.4.4 2 .7V7l-4-4zm1 3v4h9V6zm6 6c-1.7 0-3 1.3-3 3s1.3 3 3 3c0-1.9.9-3.7 2.4-4.8-.5-.7-1.4-1.2-2.4-1.2m2.5 3.9 2.1 2.1-2.1 2.1 1.4 1.4 2.1-2.1 2.1 2.1 1.4-1.4-2.1-2.1 2.1-2.1-1.4-1.4-2.1 2.1-2.1-2.1z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  