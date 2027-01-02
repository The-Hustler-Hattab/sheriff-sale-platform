import type { Card } from "~~/shared/types";
export function useFavorites() {
  const saved = useState<Card[]>("favorites", () => []);
  const loaded = useState("favorites-ready", () => false);
  onMounted(() => {
    if (loaded.value) return;
    try {
      const data: unknown = JSON.parse(
        localStorage.getItem("sheriff-favorites-v1") || "[]",
      );
      if (Array.isArray(data))
        saved.value = data
          .filter(
            (p) =>
              p &&
              Number.isInteger(p.listing_id) &&
              typeof p.auction_date === "string",
          )
          .slice(0, 200);
    } catch {
      /* Private browsing can disable storage. */
    }
    loaded.value = true;
  });
  type Identity = Pick<Card, "listing_id" | "property_id">;
  const key = (p: Identity) =>
    p.property_id ? "p" + p.property_id : "l" + p.listing_id;
  const contains = (p: Identity) =>
    saved.value.some((other) => key(p) === key(other));
  function toggle(p: Card) {
    saved.value = contains(p)
      ? saved.value.filter((other) => key(other) !== key(p))
      : [p, ...saved.value].slice(0, 200);
    try {
      localStorage.setItem("sheriff-favorites-v1", JSON.stringify(saved.value));
    } catch {
      /* Memory remains available. */
    }
  }
  return { saved, contains, toggle };
}
