import {
  darkQuery,
  themeKey,
  type Preference,
  type Scheme,
} from "~~/shared/theme";

export function useScheme() {
  return useState<Scheme>("scheme", () => "light");
}

// Mounted once by the header (or the error page). Keep the SSR markup stable
// while CSS reads the pre-paint attributes, even before Vue has hydrated.
export function useTheme() {
  const preference = ref<Preference>("system");
  const scheme = useScheme();
  let media: MediaQueryList;
  function apply(value: string | null | undefined) {
    const root = document.documentElement;
    preference.value = value === "light" || value === "dark" ? value : "system";
    scheme.value =
      preference.value === "system"
        ? media.matches
          ? "dark"
          : "light"
        : preference.value;
    root.dataset.preference = preference.value;
    root.dataset.theme = scheme.value;
    let meta = document.querySelector<HTMLMetaElement>(
      'meta[name="theme-color"]',
    );
    if (!meta) {
      meta = document.createElement("meta");
      meta.name = "theme-color";
      document.head.append(meta);
    }
    meta.content = getComputedStyle(root).getPropertyValue("--header").trim();
  }
  function select(value: Preference) {
    apply(value);
    try {
      localStorage.setItem(themeKey, value);
    } catch {
      // Keep this tab's choice for the current visit in restricted browsers.
    }
  }
  function systemChanged() {
    if (preference.value === "system") apply("system");
  }
  function sync(event: StorageEvent) {
    if (event.key !== themeKey && event.key !== null) return;
    if (event.storageArea === window.localStorage) apply(event.newValue);
  }
  onMounted(() => {
    media = matchMedia(darkQuery);
    apply(document.documentElement.dataset.preference);
    media.addEventListener("change", systemChanged);
    window.addEventListener("storage", sync);
    document.documentElement.classList.add("theme-ready");
  });
  onBeforeUnmount(() => {
    media?.removeEventListener("change", systemChanged);
    window.removeEventListener("storage", sync);
  });
  return { preference, select };
}
