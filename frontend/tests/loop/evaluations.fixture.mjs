import { startLunarApiFixture } from '../../scripts/lunar-api-fixture.mjs';

export function startEvaluationService(options) {
  return startLunarApiFixture({ ...options, mode: 'evaluations' });
}
