"use client";

import { createContext, useContext } from "react";

import { api } from "@/lib/api/client";

export type ApiClient = typeof api;

export const ApiClientContext = createContext<ApiClient | null>(null);

/**
 * Trả về API client theo ngữ cảnh (client riêng theo vai trò trong /demo,
 * mặc định giữ nguyên singleton `api` của sản phẩm).
 */
export function useApiClient(): ApiClient {
  return useContext(ApiClientContext) ?? api;
}
