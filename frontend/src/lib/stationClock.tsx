"use client";

import { createContext, useContext } from "react";

export interface StationClockSnapshot {
  stationNowIso: string;
  timezone: string;
  paused: boolean;
  timeScale: number;
  state: "running" | "paused";
  pauseReason?: "interaction_freeze" | "safety_hold" | null;
  activeHoldCount?: number;
  safetyHold?: boolean;
}

export const StationClockContext = createContext<StationClockSnapshot | null>(null);

export function useStationClock(): StationClockSnapshot | null {
  return useContext(StationClockContext);
}

/** Extract fixed UTC offset from an ISO-8601 string (e.g. "+07:00" or "Z"), defaulting to "+07:00". */
export function extractIsoOffset(iso: string | null | undefined): string {
  if (!iso) return "+07:00";
  const match = iso.match(/([+-]\d{2}:\d{2}|Z)$/);
  return match ? match[1] : "+07:00";
}

function parseOffsetMinutes(offset: string): number {
  if (offset === "Z") return 0;
  const match = offset.match(/^([+-])(\d{2}):(\d{2})$/);
  if (!match) return 7 * 60;
  const sign = match[1] === "-" ? -1 : 1;
  return sign * (Number(match[2]) * 60 + Number(match[3]));
}

export interface StationLocalParts {
  ymd: string;
  hour: number;
  minute: number;
  offset: string;
  totalMinutesInDay: number;
}

/**
 * Compute local YYYY-MM-DD and HH:MM in the station's timezone offset without relying on browser local timezone.
 * When `stationNowIso` is omitted or invalid, falls back to current wall time in `+07:00`.
 */
export function getStationLocalParts(
  stationNowIso?: string | null,
  extraDays = 0,
  extraMinutes = 0,
): StationLocalParts {
  const offset = extractIsoOffset(stationNowIso);
  const offsetMin = parseOffsetMinutes(offset);
  const baseMs = stationNowIso ? Date.parse(stationNowIso) : Number.NaN;
  const epochMs = Number.isNaN(baseMs) ? Date.now() : baseMs;
  const shifted = new Date(epochMs + offsetMin * 60_000 + extraDays * 86_400_000 + extraMinutes * 60_000);
  const ymd = shifted.toISOString().slice(0, 10);
  const hour = shifted.getUTCHours();
  const minute = shifted.getUTCMinutes();
  return {
    ymd,
    hour,
    minute,
    offset,
    totalMinutesInDay: hour * 60 + minute,
  };
}
