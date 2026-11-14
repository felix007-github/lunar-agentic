/// <reference types="jest" />
import { readFileSync, writeFileSync } from 'node:fs';
import { Session } from 'node:inspector';
import { EditorState, TextSelection, history } from '@mache-hangar/lunar-editor-core/pm';
import {
  createAiEditPreviewPlugin,
  createAiSelectionAnchorPlugin,
} from '../../plugins/ai/index';
import { createLunarDecorationsPlugin } from '../../plugins/decorations/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceState,
} from '../../runtime/source/index';
import { toggleLunarInlineFormatting } from '@mache-hangar/lunar-editor-core/selection/selection-formatting';

// Opt-in real-document profiling; default is a deterministic synthetic fixture.
it('profiles repeated input, deletion and formatting on an isolated document', async () => {
  const html = process.env.LUNAR_PERF_HTML
    ? readFileSync(process.env.LUNAR_PERF_HTML, 'utf8')
    : `<div data-type="case_summary">${Array.from(
        { length: 1000 },
        (_, i) =>
          `<p data-type="paragraph">Paragraph ${i} has enough text to edit.</p>`
      ).join('')}</div>`;
  const projection = projectLunarHtml(html);
  let state = EditorState.create({
    doc: projection.doc,
    plugins: [
      createLunarSourceMapPlugin({
        document: projection.sourceDocument,
        sourceMap: projection.sourceMap,
      }),
      history(),
      createLunarDecorationsPlugin(),
      createAiSelectionAnchorPlugin(),
      createAiEditPreviewPlugin(),
    ],
  });
  let position: number | undefined;
  state.doc.descendants((node, pos) => {
    if (position !== undefined) return false;
    if (node.isText && node.text!.length > 30) position = pos + 8;
    return true;
  });
  expect(position).toBeDefined();
  const timings: Record<string, number[]> = {
    input: [],
    deletion: [],
    formatting: [],
  };
  const session = new Session();
  const post = (method: string) =>
    new Promise<any>((resolve, reject) =>
      session.post(method as any, (err, result) =>
        err ? reject(err) : resolve(result)
      )
    );
  if (process.env.LUNAR_PERF_PROFILE) {
    session.connect();
    await post('Profiler.enable');
    await post('Profiler.start');
  }
  const count = Number(process.env.LUNAR_PERF_ITERATIONS || 8);
  for (const kind of ['input', 'deletion'] as const) {
    for (let index = 0; index < count; index++) {
      const start = performance.now();
      const tr =
        kind === 'input'
          ? state.tr.insertText('x', position!)
          : state.tr.delete(position!, position! + 1);
      state = state.apply(compileLunarSourceTransaction(state, tr));
      timings[kind].push(performance.now() - start);
    }
  }
  expect(state.doc.textContent).toBe(projection.doc.textContent);
  for (const tag of ['b', 'i', 'i', 'b'] as const) {
    state = state.apply(
      state.tr.setSelection(
        TextSelection.create(state.doc, position!, position! + 8)
      )
    );
    const start = performance.now();
    const view = {
      get state() {
        return state;
      },
      dispatch(tr) {
        state = state.apply(tr);
      },
      focus() {},
    };
    expect(toggleLunarInlineFormatting(view as never, tag).kind).toBe(
      'applied'
    );
    timings.formatting.push(performance.now() - start);
  }
  expect(state.doc.textContent).toBe(projection.doc.textContent);
  if (process.env.LUNAR_PERF_PROFILE) {
    const result = await post('Profiler.stop');
    writeFileSync(
      process.env.LUNAR_PERF_PROFILE,
      JSON.stringify(result.profile)
    );
    session.disconnect();
  }
  expect(getLunarSourceState(state)?.status).toBe('synchronized');
  console.info(
    '[editing-performance]',
    JSON.stringify({
      characters: html.length,
      nodes: projection.sourceDocument.nodes.size,
      timings: Object.fromEntries(
        Object.entries(timings).map(([key, values]) => [
          key,
          {
            medianMs: +[...values]
              .sort((a, b) => a - b)
              .at(Math.floor(values.length / 2))!
              .toFixed(1),
            maxMs: +Math.max(...values).toFixed(1),
            samples: values.map((value) => +value.toFixed(1)),
          },
        ])
      ),
    })
  );
}, 120_000);
