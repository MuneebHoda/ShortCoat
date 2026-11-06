// Public choices for issue #7's isolated synthetic form, never runtime availability.
export const setupSpecialties = [
  { id: "internal-medicine", name: "Internal Medicine" },
  { id: "general-surgery", name: "General Surgery" },
] as const;

export const comingSoonSpecialties = [
  "Family Medicine",
  "Pediatrics",
  "Pediatric Neurology (Child Neurology)",
  "Psychiatry",
  "Physical Medicine and Rehabilitation (PM&R)",
] as const;

export const setupStyles = [
  {
    id: "traditional",
    name: "Traditional",
    description: "Your experience, motivation and fit for residency.",
  },
  {
    id: "behavioral",
    name: "Behavioral",
    description: "How you have approached real situations.",
  },
  {
    id: "situational_ethics",
    name: "Situational/Ethics",
    description: "How you would think through a scenario or dilemma.",
  },
] as const;

export type SetupSpecialty = (typeof setupSpecialties)[number]["id"];
export type SetupStyle = (typeof setupStyles)[number]["id"];
export type Confidence = 1 | 2 | 3 | 4 | 5;
