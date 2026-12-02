import type { Metadata } from "next";

import { DemoWorkspace } from "@/components/demo/DemoWorkspace";

export const metadata: Metadata = { title: "Bãi sạc 3D | ChargePilot" };

export default function DemoPage() {
  return <DemoWorkspace />;
}
