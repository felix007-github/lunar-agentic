/** Accept only application paths, including their original query and fragment. */
export function safeReturnPath(value, origin = "http://lunar.local") {
  if (typeof value !== "string" || !value.startsWith("/") || /^[/\\]{2}/.test(value) || /[\\\u0000-\u001f\u007f]/.test(value)) {
    return "/files-center";
  }
  try {
    const url = new URL(value, origin);
    const decodedPath = decodeURIComponent(url.pathname);
    if (url.origin !== new URL(origin).origin || /^[/\\]{2}/.test(decodedPath) || /[\\\u0000-\u001f\u007f]/.test(decodedPath) || /^\/login(?:\/|$)/i.test(decodedPath)) return "/files-center";
    return url.pathname + url.search + url.hash;
  } catch {
    return "/files-center";
  }
}
