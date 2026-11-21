import { Navigate, useLocation } from 'react-router-dom';

export default function LegacyLoopRoute() {
  const location = useLocation();
  return <Navigate replace to={{ pathname: '/flows', search: location.search }} />;
}
