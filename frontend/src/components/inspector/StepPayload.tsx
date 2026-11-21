export function StepPayload({ step }: { step: { input?: unknown; output?: unknown } }) {
  return <><h3>输入</h3><pre>{JSON.stringify(step.input ?? '未记录', null, 2)}</pre><h3>输出</h3><pre>{JSON.stringify(step.output ?? '未记录', null, 2)}</pre></>;
}
