import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-text-increase'
  })
  export class VtIconTextIncrease {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g fill="currentColor" clip-path="url(#a)"><path d="M6.663 5.099h1.539L13.56 18.9h-1.98l-1.256-3.411h-5.96L3.127 18.9H1.146zm3.042 8.753L7.371 7.516h-.036l-2.37 6.336z"/><path fill-rule="evenodd" d="M6.596 5H8.27l5.435 14H11.51l-1.256-3.412h-5.82L3.196 19H1zM4.364 15.49h5.96l1.256 3.41h1.98L8.202 5.1H6.663L1.146 18.9h1.98zm2.971-7.974h.036l2.334 6.336h-4.74zm.018.236-2.245 6.002h4.456z" clip-rule="evenodd"/><path d="M14 11h8v2h-8z"/><path d="M17 16V8h2v8z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  