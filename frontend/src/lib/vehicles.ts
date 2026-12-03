"use client";

import { useQuery } from "@tanstack/react-query";

import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";

/** Tra tên hiển thị từ danh mục xe (`GET /api/v1/vehicles`); fallback về mã xe nếu chưa có. */
export function useVehicleName(vehicleModel: string): string {
  const api = useApiClient();
  const vehicles = useQuery({
    queryKey: ["catalog", "vehicles"],
    queryFn: () => unwrap(api.GET("/api/v1/vehicles")),
    staleTime: 5 * 60_000,
  });
  return vehicles.data?.find((v) => v.vehicle_model === vehicleModel)?.display_name ?? vehicleModel;
}
