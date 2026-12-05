export type ContractStatus =
  | "Draft"
  | "Active"
  | "Expired"
  | "Terminated"
  | "Archived";

export interface ClientRead {
  id: number;
  name: string;
  created_at: string;
  updated_at: string;
}

export interface CategoryRead {
  id: number;
  name: string;
  created_at: string;
}

export interface TagRead {
  id: number;
  name: string;
  created_at: string;
}

export interface ContractRead {
  id: number;
  title: string;
  client_id: number | null;
  client: ClientRead | null;
  effective_date: string | null;
  expiration_date: string | null;
  status: ContractStatus;
  category_id: number | null;
  category: CategoryRead | null;
  tags: TagRead[];
  version_count: number;
  created_at: string;
  updated_at: string;
}

export interface ContractListParams {
  q?: string;
  client_id?: number;
  effective_date_from?: string;
  effective_date_to?: string;
  expiration_date_from?: string;
  expiration_date_to?: string;
  status?: ContractStatus;
  category_id?: number;
  tag_ids?: number[];
}
