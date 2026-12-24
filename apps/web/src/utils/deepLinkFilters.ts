export type ManagementListFilters = Record<string, string | undefined>;

/**
 * Parse deep-link list filters from the current URL query string.
 *
 * Supported keys:
 * - `assignee`  -> filters.assignee
 * - `title`     -> filters.title
 * - `status`    -> filters.status
 * - `page`      -> query page (1-based, falls back to 1 on invalid input)
 *
 * Unknown query params are ignored so existing shared links keep working.
 */
export function parseDeepLinkFilters(
  search: string = typeof window === 'undefined' ? '' : window.location.search,
): { filters: ManagementListFilters; page: number } {
  const params = new URLSearchParams(search);
  const filters: ManagementListFilters = {};
  for (const key of ['assignee', 'title', 'status'] as const) {
    const value = params.get(key)?.trim();
    if (value) {
      filters[key] = value;
    }
  }
  const rawPage = Number.parseInt(params.get('page') ?? '', 10);
  return { filters, page: Number.isFinite(rawPage) && rawPage >= 1 ? rawPage : 1 };
}
