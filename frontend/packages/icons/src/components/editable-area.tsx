import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-editable-area'
  })
  export class VtIconEditableArea {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><path fill="currentColor" d="M10 20H6V4h7v5h5v3.1l2-2V8l-6-6H6c-1.1 0-2 .9-2 2v16c0 1.1.9 2 2 2h4zm10.2-7c.1 0 .3.1.4.2l1.3 1.3c.2.2.2.6 0 .8l-1 1-2.1-2.1 1-1c.1-.1.2-.2.4-.2m0 3.9L14.1 23H12v-2.1l6.1-6.1z"/><path fill="currentColor" d="M8 10v8h5v-1.6H9.667v-1.6H13v-1.6H9.667v-1.6H13V10z"/></svg></Host>;
    }
  }
  