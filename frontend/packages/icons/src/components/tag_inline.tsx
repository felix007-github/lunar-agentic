import { Component, Host, h } from '@stencil/core';

  @Component({
    tag: 'wt-icon-tag_inline'
  })
  export class VtIconTagInline {
    render() {
      return <Host class="wt-svg"><svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><path fill="currentColor" fill-rule="evenodd" d="M3 20a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1zM5 7v12h14V7z" clip-rule="evenodd"/><path fill="currentColor" d="M11.064 17.7v-6.222h1.152q.174 0 .288.078.12.078.168.234l.108.36a5 5 0 0 1 .372-.312q.192-.144.408-.24.222-.102.474-.156.258-.06.558-.06.51 0 .9.18.396.174.666.492.27.312.408.75.138.432.138.942V17.7h-1.86v-3.954q0-.456-.21-.708-.21-.258-.618-.258-.306 0-.576.132a2.2 2.2 0 0 0-.516.354V17.7zm-1.624 0H7.4V8.958h2.04z"/></svg></Host>;
    }
  }
  