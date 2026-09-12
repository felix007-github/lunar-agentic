import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-merge_cell'
  })
  export class VtIconMergeCell {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g fill="currentColor" clip-path="url(#a)"><path d="M12 12.25H8.197l1.747 1.398L9.5 14 7 12l2.5-2 .44.352-1.743 1.398H12zM14.5 14l2.5-2-2.5-2-.44.352 1.743 1.398H12v.5h3.803l-1.744 1.398zM11 5.5V7H4V5.5zM2 4v4h10V4zm9 13v1.5H4V17zm-9-1v4h10v-4z"/><path d="M20 9v6H4V9zM2 8v8h20V8zm18-2.5V7h-7V5.5zM12 4v4h10V4zm8 13v1.5h-7V17zm-8-1v4h10v-4z"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  