import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-mindmap'
  })
  export class VtIconMindmap {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><g clip-path="url(#a)"><path fill="currentColor" fill-rule="evenodd" d="M16 2a3 3 0 1 1-.335 5.98l-.743 1.29A4 4 0 0 1 16 12h1.174A2.998 2.998 0 0 1 23 13a3 3 0 0 1-5.826 1h-1.71a4 4 0 0 1-1.047 1.185l1.072 1.858q.25-.042.511-.043a3 3 0 1 1-2.254 1.023l-1.191-2.062q-.273.038-.555.039a4 4 0 0 1-2.89-1.237L6.998 15.98 7 16a3 3 0 1 1-.7-1.925l1.83-1.056a4 4 0 0 1 .424-3.05L6.29 7.704A3 3 0 0 1 5 8a3 3 0 1 1 3-3c0 .463-.109.899-.296 1.29l2.264 2.264a4 4 0 0 1 3.265-.36l.63-1.091A3 3 0 0 1 16 2m0 17a1 1 0 1 0 0 2 1 1 0 0 0 0-2M4 15a1 1 0 1 0 0 2 1 1 0 0 0 0-2m8-5a2 2 0 1 0 0 4 2 2 0 0 0 0-4m8 2a1 1 0 1 0 0 2 1 1 0 0 0 0-2M5 4a1 1 0 1 0 0 2 1 1 0 0 0 0-2m11 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2" clip-rule="evenodd"/></g><defs><clipPath id="a"><path fill="currentColor" d="M0 0h24v24H0z"/></clipPath></defs></svg></Host>;
    }
  }
  