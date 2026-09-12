import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-sort_alphabetical_descending'
  })
  export class VtIconSortAlphabeticalDescending {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" d="M9 3H7c-1.1 0-2 .9-2 2v6h2V9h2v2h2V5a2 2 0 0 0-2-2m0 4H7V5h2z"/><path fill="currentColor" d="M11 13v2l-3.33 4H11v2H5v-2l3.33-4H5v-2zm11-6h-3v14h-2V7h-3l4-4z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  