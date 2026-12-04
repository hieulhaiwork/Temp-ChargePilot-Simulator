"use client";

import { useQuery } from "@tanstack/react-query";

import { useApiClient } from "@/lib/api/apiScope";
import { unwrap } from "@/lib/api/client";

/** Tra tên hiển thị từ danh mục xe (`GET /api/v1/vehicles`). */
export function useVehicleLabel() {
  const api = useApiClient();
  const vehicles = useQuery({
    queryKey: ["catalog", "vehicles"],
    queryFn: () => unwrap(api.GET("/api/v1/vehicles")),
    staleTime: 5 * 60_000,
  });
  return (vehicleModel: string) =>
    vehicles.data?.find((v) => v.vehicle_model === vehicleModel)?.display_name ??
    (vehicleModel.startsWith("VINFAST_") ? "Mẫu xe đã chọn" : vehicleModel);
}

export function useVehicleName(vehicleModel: string): string {
  return useVehicleLabel()(vehicleModel);
}
