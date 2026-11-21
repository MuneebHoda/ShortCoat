export const setupId = "0f8fad5b-d9cb-469f-a165-70867728950e";
export const sampleStatement =
  "A fictional applicant studied medicine at Example College, volunteered in a student clinic and enjoys teaching peers. This is synthetic test data.";
const profile = {
  education: [
    {
      id: "edu_example",
      degree: "Medical degree",
      institution: "Example College",
      years: null,
      honors: [],
    },
  ],
  experiences: [
    {
      id: "exp_clinic",
      category: "service",
      title: "Student clinic volunteer",
      organization: "Example Clinic",
      timeframe: null,
      highlights: ["Supported a fictional student team"],
    },
  ],
  research: { publicationsCount: null, presentationsCount: null, topics: [] },
  awards: [],
  skillsAndLanguages: [],
  interests: [],
  gapsOrTransitions: [],
  talkingPoints: [
    {
      id: "tp_study",
      text: "Medical studies",
      why: "Fictional education background",
    },
    {
      id: "tp_team",
      text: "Teamwork in a student clinic",
      why: "Fictional service experience",
    },
    {
      id: "tp_reflect",
      text: "Reflecting on volunteer work",
      why: "Fictional service experience",
    },
  ],
};

export function syntheticReview(
  removedIds: readonly string[] = [],
  hasProfile = true,
) {
  const removed = new Set(removedIds);
  const value = structuredClone(profile);
  if (removed.has("edu_example")) {
    value.education = [];
    removed.add("tp_study");
  }
  if (removed.has("exp_clinic")) {
    value.experiences = [];
    removed.add("tp_team");
    removed.add("tp_reflect");
  }
  value.talkingPoints = value.talkingPoints.filter(
    (item) => !removed.has(item.id),
  );
  const facts = [
    ...value.education.map((item, index) => ({
      id: item.id,
      path: ["education", index],
    })),
    ...value.experiences.map((item, index) => ({
      id: item.id,
      path: ["experiences", index],
    })),
    ...value.talkingPoints.map((item, index) => ({
      id: item.id,
      path: ["talkingPoints", index],
    })),
  ];
  return {
    setupId,
    cvProfile: hasProfile ? value : null,
    facts: hasProfile ? facts : [],
    processingOutcome: hasProfile ? "COMPLETE" : null,
    interviewReady: true,
    notices: [],
    removedFactIds: [...removedIds],
    extraction: {},
  };
}
