import type {
  ProductContextOption,
  ProductMemberCandidateRecord,
  ProductMemberRecord,
  ProductMemberRoleOption,
  ProductOwnerCandidateRecord,
  ProductVersionOption,
} from '../data/management';
import { apiRequest } from './apiClient';
import type { ListResponse } from './apiClient';
import { requireAccessToken } from './authClient';

const PRODUCT_CONTEXT_PAGE_SIZE = 100;
const VERSION_CONTEXT_PAGE_SIZE = 100;
const CONTEXT_OPTION_MAX_PAGE_COUNT = 50;

export type ProductFilterOption = {
  code: string;
  id: string;
  name: string;
};

type ProductListItem = {
  code?: string;
  id: string;
  name: string;
};

type ProductVersionListItem = {
  code?: string;
  description?: string | null;
  id: string;
  name: string;
  product_id: string;
  status?: string;
};

function mapProductVersionOption(version: ProductVersionListItem): ProductVersionOption {
  return {
    code: version.code ?? version.id,
    description: version.description ?? undefined,
    id: version.id,
    name: version.name,
    status: version.status ?? '-',
  };
}

function isRequirementSchedulableVersion(version: ProductVersionListItem): boolean {
  return ['active', 'planning'].includes((version.status ?? '').toLowerCase());
}

function isBugAssignableVersion(version: ProductVersionListItem): boolean {
  return (version.status ?? '').toLowerCase() !== 'archived';
}

function isDeploymentEligibleVersion(version: ProductVersionListItem): boolean {
  return (version.status ?? '').toLowerCase() !== 'archived';
}

function mapProductContexts(
  products: ProductListItem[],
  versions: ProductVersionListItem[],
): ProductContextOption[] {
  const versionsByProductId = versions.reduce(
    (groupedVersions, version) => {
      const rows = groupedVersions.get(version.product_id) ?? [];
      rows.push(version);
      groupedVersions.set(version.product_id, rows);
      return groupedVersions;
    },
    new Map<string, ProductVersionListItem[]>(),
  );

  return products.map((product) => ({
    code: product.code ?? product.id,
    id: product.id,
    name: product.name,
    versions: (versionsByProductId.get(product.id) ?? []).map(mapProductVersionOption),
  }));
}

function paginatedListPath(path: string, page: number, pageSize: number) {
  const [basePath, queryString = ''] = path.split('?');
  const params = new URLSearchParams(queryString);
  params.set('page_size', String(pageSize));
  if (page > 1) {
    params.set('page', String(page));
  } else {
    params.delete('page');
  }
  return `${basePath}?${params.toString()}`;
}

async function fetchAllListItems<T>(
  path: string,
  {
    pageSize,
    token,
  }: {
    pageSize: number;
    token: string;
  },
): Promise<T[]> {
  const items: T[] = [];
  let currentPage = 1;
  let currentPageSize = pageSize;

  for (let pageCount = 0; pageCount < CONTEXT_OPTION_MAX_PAGE_COUNT; pageCount += 1) {
    const response = await apiRequest<ListResponse<T>>(
      paginatedListPath(path, currentPage, currentPageSize),
      { token },
    );
    items.push(...response.items);
    const total = response.total ?? items.length;
    if (items.length >= total || response.items.length === 0) {
      break;
    }
    currentPage = (response.page ?? currentPage) + 1;
    currentPageSize = response.page_size ?? currentPageSize;
  }

  return items;
}

export async function fetchProductContextOptions(): Promise<ProductContextOption[]> {
  const token = requireAccessToken();
  const [products, versions] = await Promise.all([
    fetchAllListItems<ProductListItem>('/api/products?active_only=true', {
      pageSize: PRODUCT_CONTEXT_PAGE_SIZE,
      token,
    }),
    fetchAllListItems<ProductVersionListItem>('/api/product-versions', {
      pageSize: VERSION_CONTEXT_PAGE_SIZE,
      token,
    }),
  ]);
  return mapProductContexts(products, versions.filter(isDeploymentEligibleVersion));
}

export async function fetchBugProductContextOptions(): Promise<ProductContextOption[]> {
  const token = requireAccessToken();
  const [products, versions] = await Promise.all([
    fetchAllListItems<ProductListItem>('/api/products?active_only=true', {
      pageSize: PRODUCT_CONTEXT_PAGE_SIZE,
      token,
    }),
    fetchAllListItems<ProductVersionListItem>('/api/product-versions', {
      pageSize: VERSION_CONTEXT_PAGE_SIZE,
      token,
    }),
  ]);
  return mapProductContexts(products, versions.filter(isBugAssignableVersion));
}

export async function fetchRequirementProductContextOptions(): Promise<ProductContextOption[]> {
  const token = requireAccessToken();
  const [products, versions] = await Promise.all([
    fetchAllListItems<ProductListItem>('/api/products?active_only=true', {
      pageSize: PRODUCT_CONTEXT_PAGE_SIZE,
      token,
    }),
    fetchAllListItems<ProductVersionListItem>('/api/product-versions', {
      pageSize: VERSION_CONTEXT_PAGE_SIZE,
      token,
    }),
  ]);
  return mapProductContexts(
    products,
    versions.filter(isRequirementSchedulableVersion),
  );
}

export async function fetchActiveProductOptions(): Promise<ProductFilterOption[]> {
  const token = requireAccessToken();
  const products = await fetchAllListItems<ProductListItem>('/api/products?active_only=true', {
    pageSize: PRODUCT_CONTEXT_PAGE_SIZE,
    token,
  });
  return products.map((product) => ({
    code: product.code ?? product.id,
    id: product.id,
    name: product.name,
  }));
}

type ProductOwnerCandidateListItem = {
  display_name?: string | null;
  id: string;
  username?: string | null;
};

type ProductOwnerCandidateResponse = {
  items: ProductOwnerCandidateListItem[];
  total?: number;
};

export async function fetchProductOwnerCandidates(): Promise<ProductOwnerCandidateRecord[]> {
  const token = requireAccessToken();
  const response = await apiRequest<ProductOwnerCandidateResponse>(
    '/api/products/owner-candidates',
    { token },
  );
  return (response.items ?? []).map((item) => ({
    displayName: item.display_name ?? item.username ?? item.id,
    id: item.id,
    username: item.username ?? item.id,
  }));
}

type ProductMemberListItem = {
  display_name?: string | null;
  id?: string;
  member_role: string;
  member_role_label?: string;
  product_id: string;
  scope_id?: string;
  scope_label?: string;
  scope_type?: string;
  status?: string;
  user_id: string;
  username?: string | null;
};

type ProductMemberCandidateListItem = {
  display_name?: string | null;
  id: string;
  roles?: string[];
  status?: string;
  username?: string | null;
};

type ProductMemberListResponse = {
  items: ProductMemberListItem[];
  revision?: string;
  role_options?: ProductMemberRoleOption[];
  total?: number;
};

type ProductMemberCandidateResponse = {
  items: ProductMemberCandidateListItem[];
  minimum_keyword_length?: number;
  role_options?: ProductMemberRoleOption[];
  total?: number;
};

export type ProductMemberMutationPayload = {
  member_role: string;
  scope_id?: string;
  scope_type?: string;
  user_id: string;
};

function normalizeActiveInactiveStatus(status?: string): 'active' | 'inactive' {
  return status === 'inactive' ? 'inactive' : 'active';
}

function mapProductMemberRecord(member: ProductMemberListItem): ProductMemberRecord {
  return {
    displayName: member.display_name ?? member.username ?? member.user_id,
    id:
      member.id ??
      [
        member.product_id,
        member.user_id,
        member.member_role,
        member.scope_type ?? 'product',
        member.scope_id ?? '*',
      ].join(':'),
    memberRole: member.member_role,
    memberRoleLabel: member.member_role_label ?? member.member_role,
    productId: member.product_id,
    scopeId: member.scope_id ?? '*',
    scopeLabel:
      member.scope_label ?? (member.scope_id === '*' ? '整个产品' : member.scope_id ?? '整个产品'),
    scopeType: member.scope_type ?? 'product',
    status: normalizeActiveInactiveStatus(member.status),
    userId: member.user_id,
    username: member.username ?? member.user_id,
  };
}

function mapProductMemberCandidateRecord(
  candidate: ProductMemberCandidateListItem,
): ProductMemberCandidateRecord {
  return {
    displayName: candidate.display_name ?? candidate.username ?? candidate.id,
    id: candidate.id,
    roles: candidate.roles ?? [],
    status: normalizeActiveInactiveStatus(candidate.status),
    username: candidate.username ?? candidate.id,
  };
}

export async function fetchProductMembers(productId: string): Promise<{
  items: ProductMemberRecord[];
  revision: string;
  roleOptions: ProductMemberRoleOption[];
}> {
  const token = requireAccessToken();
  const members = await apiRequest<ProductMemberListResponse>(
    `/api/products/${productId}/members`,
    { token },
  );
  return {
    items: members.items.map(mapProductMemberRecord),
    revision: members.revision ?? '',
    roleOptions: members.role_options ?? [],
  };
}

export async function fetchProductMemberCandidates(productId: string, keyword?: string): Promise<{
  items: ProductMemberCandidateRecord[];
  minimumKeywordLength: number;
  roleOptions: ProductMemberRoleOption[];
}> {
  const token = requireAccessToken();
  const query = new URLSearchParams();
  const normalizedKeyword = keyword?.trim();
  if (normalizedKeyword) {
    query.set('keyword', normalizedKeyword);
  }
  const suffix = query.toString() ? `?${query.toString()}` : '';
  const candidates = await apiRequest<ProductMemberCandidateResponse>(
    `/api/products/${productId}/member-candidates${suffix}`,
    { token },
  );
  return {
    items: candidates.items.map(mapProductMemberCandidateRecord),
    minimumKeywordLength: candidates.minimum_keyword_length ?? 0,
    roleOptions: candidates.role_options ?? [],
  };
}

export async function replaceProductMembers(
  productId: string,
  members: ProductMemberMutationPayload[],
  expectedRevision?: string,
): Promise<{
  items: ProductMemberRecord[];
  revision: string;
  roleOptions: ProductMemberRoleOption[];
}> {
  const token = requireAccessToken();
  const result = await apiRequest<ProductMemberListResponse>(
    `/api/products/${productId}/members`,
    {
      body: { expected_revision: expectedRevision, members },
      method: 'PUT',
      token,
    },
  );
  return {
    items: result.items.map(mapProductMemberRecord),
    revision: result.revision ?? '',
    roleOptions: result.role_options ?? [],
  };
}
