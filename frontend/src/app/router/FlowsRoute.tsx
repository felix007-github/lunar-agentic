import { useSearchParams } from 'react-router-dom';
import { FlowsPage } from '../../pages/FlowsPage';
import { RunsPage } from '../../pages/RunsPage';

export default function FlowsRoute() {
  const [params] = useSearchParams();
  return params.get('view') === 'runs' ? <RunsPage /> : <FlowsPage />;
}
