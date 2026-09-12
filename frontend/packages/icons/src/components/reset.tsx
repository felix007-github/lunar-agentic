import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-reset'
  })
  export class VtIconReset {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" d="M19.33 5.097H8.191V3.205c0-.171-.2-.266-.336-.161L4.15 5.907a.2.2 0 0 0-.08.162.2.2 0 0 0 .08.16l3.705 2.864c.135.105.336.01.336-.16V7.04h10.826v12.017H3.21a.207.207 0 0 0-.21.203v1.535c0 .112.094.204.209.204H19.33c.921 0 1.67-.734 1.67-1.636V6.734c0-.903-.749-1.637-1.67-1.637"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  