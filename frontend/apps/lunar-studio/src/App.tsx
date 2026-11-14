import PageLoading from "@/components/Loading/PageLoading";
import NProgress from "nprogress";
import { Suspense, useEffect } from "react";
import { Outlet, useLocation, useMatches } from "react-router-dom";
NProgress.configure({ showSpinner: false });

const LoadingFallback = () => {
  useEffect(() => {
    NProgress.start();
    return () => {
      NProgress.done();
    };
  }, []);

  return <PageLoading startup />;
};

function App() {
  const location = useLocation();
  const matches = useMatches();

  useEffect(() => {
    NProgress.done();
  }, [location]);

  useEffect(() => {
    const title = [...matches]
      .reverse()
      .map((match) => match.handle)
      .find((handle): handle is { title: string } => {
        return (
          typeof handle === "object" &&
          handle !== null &&
          "title" in handle &&
          typeof handle.title === "string"
        );
      })?.title;

    document.title = title ? `${title} - Red Line` : "Red Line";
  }, [matches]);

  return (
    <div className="app-container">
      <Suspense fallback={<LoadingFallback />}>
        <Outlet />
      </Suspense>
    </div>
  );
}

export default App;
