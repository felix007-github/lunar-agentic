import { Navigate, useParams } from "react-router-dom";

/** Preserve existing file links; citation work now belongs to legal chat. */
export default function CitationsPage() {
  const { id } = useParams();
  return (
    <Navigate
      replace
      to={id ? "/search?citation=" + encodeURIComponent(id) : "/search"}
    />
  );
}
