export const applicationLabels = { studio: 'Studio 文档任务', 'legal-search': '法律搜索' };
export const executionStatuses = {
  running: '执行中', waiting_for_user: '等待用户确认', completed: '已完成', failed: '执行失败',
  cancelled: '已取消', interrupted: '已中断', skipped: '已跳过',
};

export function artifactStatusText(artifact) {
  return {
    pending: '等待用户确认', accepted: '已应用到编辑器；文件保存未记录',
    rejected: '用户已拒绝', obsolete: '预览已失效', recorded: '已记录',
  }[artifact.status] || artifact.status;
}

export function executionLink(run) {
  return '/flows?' + new URLSearchParams({ view: 'runs', application: run.application, task: run.id });
}

export function selectedRun(items, task, application) {
  const matches = items.filter(item => !application || item.application === application);
  return task ? matches.find(item => item.id === task) : matches[0];
}

export function selectedStep(run, identifier) {
  return run?.steps.find(step => step.id === identifier)
    || run?.steps.find(step => step.kind === 'human-review')
    || run?.steps[0];
}

export function stepStatus(step, run) {
  return step.kind === 'human-review' && step.status === 'running' && run.status === 'waiting_for_user'
    ? 'waiting_for_user' : step.status;
}
