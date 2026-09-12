import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-insert_below'
  })
  export class VtIconInsertBelow {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><path fill="currentColor" d="M8 15h8v2H8z"/><path fill="currentColor" d="M11 20v-8h2v8z"/><path fill="currentColor" fill-rule="evenodd" d="M4 4a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1zm4.333 2H5v2h3.333zm2 0h3.334v2h-3.334zM19 6h-3.333v2H19z" clip-rule="evenodd"/></svg></Host>;
    }
  }
  