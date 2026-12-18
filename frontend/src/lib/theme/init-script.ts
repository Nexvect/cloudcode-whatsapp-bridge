/**
 * The pieces of the theme that the root layout (a Server Component) needs. Kept apart from
 * theme.ts, which uses browser-only React APIs.
 */
export const THEME_STORAGE_KEY = "cc-theme";

/** Runs before the first paint. Keep it in sync with `resolveTheme` and `applyTheme` in theme.ts. */
export const THEME_INIT_SCRIPT = `(function(){try{var p=localStorage.getItem("${THEME_STORAGE_KEY}");var d=p==="dark"||(p!=="light"&&window.matchMedia("(prefers-color-scheme: dark)").matches);var r=document.documentElement;r.classList.toggle("dark",d);r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;
