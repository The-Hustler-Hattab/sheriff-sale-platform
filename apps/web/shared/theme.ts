export const themeKey = "sheriff-theme-v1";
export const darkQuery = "(prefers-color-scheme: dark)";
export const preferences = ["light", "dark", "system"] as const;
export type Preference = (typeof preferences)[number];
export type Scheme = Exclude<Preference, "system">;

// Run synchronously in the document head, including on Nuxt error responses.
// Only build-time constants are interpolated. No user data enters the script.
export const themeBootstrap = `(() => {
  const root = document.documentElement;
  let choice;
  try { choice = localStorage.getItem("${themeKey}") } catch {}
  root.dataset.preference = ${JSON.stringify(preferences)}.includes(choice) ? choice : "system";
  root.dataset.theme = root.dataset.preference === "system"
    ? (matchMedia("${darkQuery}").matches ? "dark" : "light")
    : root.dataset.preference;
})()`;
