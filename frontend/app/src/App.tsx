import NProgress from "nprogress";
import { Suspense, useEffect } from "react";
import { Outlet, useLocation, useMatches } from "react-router-dom";
import Loading from "@/components/Loading";
NProgress.configure({ showSpinner: false });

const LoadingFallback = () => {
  useEffect(() => {
    NProgress.start();
    return () => {
      NProgress.done();
    };
  }, []);

  return (
    <Loading style={{ height: "100vh" }} text={"Loading page, please wait..."} />
  );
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

    document.title = title ? `${title} - Lunar Agentic` : "Lunar Agentic";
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
