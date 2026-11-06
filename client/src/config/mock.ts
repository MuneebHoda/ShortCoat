import type { PublicConfig } from "./client";

if (!import.meta.env.DEV) {
  throw new Error("SHORTCOAT_CONFIGURATION_PREVIEW_FIXTURE");
}

// Loaded only by the explicit Vite development preview; never a network fallback.
export const mockConfig: PublicConfig = {
  appName: "ShortCoat",
  personaName: "Dr. Morgan",
  specialties: [
    { id: "internal-medicine", name: "Internal Medicine", status: "active" },
    { id: "general-surgery", name: "General Surgery", status: "coming_soon" },
    { id: "family-medicine", name: "Family Medicine", status: "coming_soon" },
    { id: "pediatrics", name: "Pediatrics", status: "coming_soon" },
    {
      id: "pediatric-neurology",
      name: "Pediatric Neurology (Child Neurology)",
      status: "coming_soon",
    },
    { id: "psychiatry", name: "Psychiatry", status: "coming_soon" },
    {
      id: "pmr",
      name: "Physical Medicine and Rehabilitation (PM&R)",
      status: "coming_soon",
    },
  ],
  styles: [
    { id: "traditional", name: "Traditional" },
    { id: "behavioral", name: "Behavioral" },
    { id: "situational_ethics", name: "Situational/Ethics" },
  ],
  targetMinutesOptions: [15, 30],
  features: {
    mockMode: true,
    eyeTrackingEnabled: false,
    showDomainScores: true,
    showWeightedAverage: true,
    showGlobalRating: true,
  },
};
