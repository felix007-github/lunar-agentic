import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-format_bold'
  })
  export class VtIconFormatBold {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" d="M15.6 11.76c1.083-.766 1.842-2.023 1.842-3.189C17.442 5.99 15.488 4 12.977 4H6v16h7.859C16.192 20 18 18.057 18 15.669c0-1.738-.96-3.223-2.4-3.909M9.349 6.857h3.349c.926 0 1.674.766 1.674 1.714 0 .949-.748 1.715-1.674 1.715h-3.35zm3.907 10.286H9.349v-3.429h3.907c.926 0 1.674.766 1.674 1.715 0 .948-.748 1.714-1.674 1.714"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  