import type { Metadata } from "next";

import { DemoPreview } from "@/components/demo/DemoPreview";

export const metadata: Metadata = { title: "Bãi sạc 3D | ChargePilot" };

export default function DemoPage() {
  return <DemoPreview />;
}
