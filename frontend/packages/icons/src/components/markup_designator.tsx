import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-markup_designator'
  })
  export class VtIconMarkupDesignator {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><path fill="currentColor" fill-rule="evenodd" d="M20 4H4c-.27 0-.52.1-.71.29-.18.19-.29.44-.29.71v4c0 .27.1.52.29.71.19.18.44.29.71.29h16c.27 0 .52-.1.71-.29.18-.19.29-.44.29-.71V5c0-.27-.1-.52-.29-.71-.19-.18-.44-.29-.71-.29M10 8H9V6h1zM5 8V6h2v2z" clip-rule="evenodd"/><path fill="currentColor" d="M16.349 16.99q0 .87-.302 1.607a3.75 3.75 0 0 1-.842 1.27 3.9 3.9 0 0 1-1.315.836 4.7 4.7 0 0 1-1.699.297H9.078v-8.014h3.113q.935 0 1.7.303.77.303 1.314.836.544.534.842 1.27.302.732.302 1.596m-1.903 0q0-.593-.154-1.072a2.2 2.2 0 0 0-.445-.808 1.86 1.86 0 0 0-.704-.512 2.4 2.4 0 0 0-.952-.182h-1.243v5.154h1.243q.534 0 .951-.176a1.94 1.94 0 0 0 .705-.511q.29-.336.445-.814.154-.48.154-1.078"/></svg></Host>;
    }
  }
  