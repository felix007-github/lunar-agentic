import {
  Component,
  Element,
  h,
  Host,
  Method,
  Prop,
  Watch,
} from '@stencil/core';
import { CodeEditor } from './core/code-editor';
import type { CodeEditorRevealTarget } from './core/types';

@Component({
  tag: 'wt-code-editor',
  styleUrl: 'wt-code-editor.scss',
  shadow: false,
})
export class WtCodeEditor {
  @Element() hostEl!: HTMLElement;
  @Prop() content = '';
  @Prop() readonly = false;
  @Prop() isShowDiff = false;
  @Prop() format = false;
  @Prop() language = 'html';

  private editor?: CodeEditor;
  private editorContainerEl?: HTMLDivElement;
  private diffContainerEl?: HTMLDivElement;
  private resizeObserver?: ResizeObserver;

  async componentDidLoad() {
    this.editor = new CodeEditor(this.editorContainerEl!, this.diffContainerEl!, {
      format: this.format,
      content: this.content,
      readonly: this.readonly,
      language: this.language,
      isShowDiff: this.isShowDiff,
    });
    requestAnimationFrame(() => {
      void this.editor?.layout();
      if (this.isShowDiff) {
        this.editor?.diff();
      }
    });
    this.resizeObserver = new ResizeObserver(() => {
      void this.editor?.layout();
    });
    if (this.hostEl) {
      this.resizeObserver.observe(this.hostEl);
    }
  }

  @Watch('content')
  async onContentChange(value: string) {
    await this.editor?.setValue(value || '');
    await this.editor?.layout();
  }

  @Watch('readonly')
  onReadonlyChange(value: boolean) {
    this.editor?.toggleReadonly(value);
  }

  @Watch('isShowDiff')
  async onIsShowDiffChange(value: boolean) {
    if (value) {
      this.editor?.diff();
    } else {
      this.editor?.hideDiff();
      await this.editor?.layout();
    }
  }

  disconnectedCallback() {
    this.resizeObserver?.disconnect();
    this.editor?.dispose();
    this.editor = undefined;
  }

  @Method()
  async getValue(minify = true) {
    return this.editor?.getValue(minify) || '';
  }

  @Method()
  async setValue(value: string) {
    await this.editor?.setValue(value || '');
    await this.editor?.layout();
  }

  @Method()
  async layout() {
    await this.editor?.layout();
  }

  @Method()
  async revealTarget(target: CodeEditorRevealTarget) {
    return this.editor?.revealTarget(target) ?? false;
  }

  @Method()
  async getCurrentRevealTarget(): Promise<CodeEditorRevealTarget> {
    return this.editor?.getCurrentRevealTarget() ?? {};
  }

  @Method()
  async getUserSelectionVersion() {
    return this.editor?.getUserSelectionVersion() ?? 0;
  }

  @Method()
  async isChanged() {
    return this.editor?.isChanged() ?? false;
  }

  @Method()
  async markClean() {
    this.editor?.markClean();
  }

  @Method()
  async resetHistory() {
    this.editor?.resetHistory();
  }

  @Method()
  async formatDocument() {
    await this.editor?.formatDocument(undefined, { markClean: false });
    await this.editor?.layout();
  }

  @Method()
  async diff() {
    this.editor?.diff();
  }

  render() {
    return (
      <Host>
        <div class="code-editor">
          <div
            ref={(el) => {
              this.editorContainerEl = el as HTMLDivElement;
            }}
            class={{
              'editor-container': true,
              'dialog-ani-lr': this.isShowDiff,
            }}
          ></div>
          <div
            ref={(el) => {
              this.diffContainerEl = el as HTMLDivElement;
            }}
            class={{
              'diff-container': true,
              'dialog-ani-rl': this.isShowDiff,
            }}
          ></div>
        </div>
      </Host>
    );
  }
}
