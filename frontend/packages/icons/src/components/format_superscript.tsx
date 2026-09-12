import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-format_superscript'
  })
  export class VtIconFormatSuperscript {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" d="M16 6.41 11.41 11 16 15.59 14.59 17 10 12.41 5.41 17 4 15.59 8.59 11 4 6.41 5.41 5 10 9.59 14.59 5zM21.85 8h-4.88V7l.89-.82c.76-.64 1.32-1.18 1.7-1.63q.555-.66.57-1.23a.88.88 0 0 0-.27-.7c-.18-.19-.47-.28-.86-.29-.31.01-.58.07-.84.17l-.66.39-.45-1.17c.27-.22.59-.39.98-.53S18.85 1 19.32 1c.78 0 1.38.2 1.78.61.4.39.62.93.62 1.57-.01.56-.19 1.08-.54 1.55-.34.48-.76.93-1.27 1.36l-.64.52v.02h2.58z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  