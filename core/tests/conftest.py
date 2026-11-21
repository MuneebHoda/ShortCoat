"""Entirely synthetic instruction packs; no faculty wording is copied here."""

from pathlib import Path
from typing import Any

import pytest
import yaml

PRIVATE = "SYNTHETIC_PRIVATE_CANARY"
DOMAINS = ("COMM", "PROF", "TEAM", "SELF", "REAS", "LEAD", "FIT", "APP")


def _question(item_id: str, *, fixed: bool = False) -> dict[str, Any]:
    return {
        "id": item_id,
        "domain": item_id.split("-", 1)[0],
        "type": "G",
        "pool": "core",
        "fixed": fixed,
        "delivery": "natural" if fixed else "scripted",
        "stem": f"{PRIVATE} synthetic question",
        "probes": [f"{PRIVATE} synthetic probe"],
        "strong": f"{PRIVATE} synthetic rubric evidence",
        "weak": f"{PRIVATE} synthetic rubric limitation",
    }


@pytest.fixture
def synthetic_pack(tmp_path: Path) -> Path:
    root = tmp_path / "pack"
    fixed = ("COMM-1", "FIT-1", "FIT-2", "FIT-3", "FIT-4")
    questions = [_question(item_id, fixed=True) for item_id in fixed]
    questions.extend(
        _question(item_id)
        for item_id in (
            "PROF-1",
            "TEAM-1",
            "SELF-1",
            "REAS-1",
            "LEAD-1",
            "COMM-2",
            "PROF-2",
            "TEAM-2",
            "SELF-2",
        )
    )
    questions[2]["variants_from"] = "core/fit_bank.yaml#why_program"
    questions[3]["if_time"] = True
    categories = ("rapport", "hidden_information", "perspective", "healthcare_system")
    documents: dict[str, Any] = {
        "specialties.yaml": {
            "specialties": [
                {"id": "internal-medicine", "name": "Synthetic Medicine", "status": "active"},
                {"id": "general-surgery", "name": "Synthetic Surgery", "status": "active"},
                {"id": "family-medicine", "name": "Synthetic Family", "status": "coming_soon"},
            ]
        },
        "core/acknowledgments.yaml": {
            "version": "synthetic-1",
            "probability": 0.3,
            "phrases": [PRIVATE],
        },
        "core/blocked_phrases.yaml": {
            "version": "synthetic-1",
            "patterns": {
                key: ["synthetic_forbidden"]
                for key in (
                    "ranking",
                    "family_and_relationships",
                    "protected_characteristics",
                    "commitments",
                    "formatting",
                )
            },
        },
        "core/closing_lines.yaml": {
            "version": "synthetic-1",
            **{
                key: PRIVATE
                for key in (
                    "hard_stop",
                    "resume_after_pause",
                    "pause_offer",
                    "technical_trouble",
                    "waiting_on_model",
                    "patient_privacy_reminder",
                    "ending_confirmed",
                    "default_transition",
                )
            },
        },
        "core/cv_question_templates.yaml": {
            "version": "synthetic-1",
            "templates": [
                {
                    "id": "CVT-EDU",
                    "field": "education",
                    "trigger": "synthetic_trigger",
                    "question": PRIVATE,
                    "probes": [PRIVATE],
                    "scored_as": ["APP"],
                },
                {
                    "id": "CVT-RESEARCH",
                    "field": "research_publications",
                    "trigger": "Synthetic research item",
                    "question": "Synthetic project {project}: explain your role and a limitation.",
                    "probes": ["Synthetic next study?"],
                    "scored_as": ["APP"],
                },
                {
                    "id": "CVT-TEACHING",
                    "field": "teaching",
                    "trigger": "Synthetic teaching role",
                    "question": "Synthetic reflection on {role}: how did you know it worked?",
                    "probes": ["Synthetic teaching improvement?"],
                    "scored_as": ["LEAD"],
                },
                {
                    "id": "CVT-HOBBY",
                    "field": "interests",
                    "trigger": "Synthetic interest",
                    "question": "Synthetic interest {interest}.",
                    "probes": [],
                    "scored_as": [],
                },
            ],
            "red_flag_protocol": {
                "ask_once": True,
                "listen_for": [PRIVATE],
                "never": PRIVATE,
                "types": [
                    {
                        "id": "RF-GAP",
                        "label": PRIVATE,
                        "question": PRIVATE,
                        "strong": PRIVATE,
                        "weak": PRIVATE,
                    }
                ],
            },
            "img_usce_verification": [PRIVATE],
        },
        "core/fit_bank.yaml": {
            "version": "synthetic-1",
            "why_program": {
                "with_program_notes": [PRIVATE],
                "without_program_notes": [PRIVATE],
                "probes": [PRIVATE],
            },
            "blocked_wording": [PRIVATE],
            "program_type_emphasis": {
                key: {"note": PRIVATE}
                for key in ("university", "university_affiliated_community", "community")
            },
            "city_region": {
                key: [PRIVATE]
                for key in (
                    "large_coastal_city",
                    "midsize_or_midwest",
                    "rural_or_regional_mission",
                    "home_program",
                )
            },
            "mission_question": PRIVATE,
            "track_question": PRIVATE,
            "img_allowed": [PRIVATE],
        },
        "core/generic_anchors.yaml": {
            "scale": {"min": 1, "max": 5, "step": 0.5, "best": 5},
            "anchors": {str(n): {"label": PRIVATE, "evidence": PRIVATE} for n in range(1, 6)},
            "not_assessed": PRIVATE,
        },
        "core/optional_items.yaml": {
            "version": "synthetic-1",
            "selection": {
                "max_per_interview": 1,
                "probability_included": 0.5,
                "category_weights": {category: 0.25 for category in categories},
            },
            "items": [
                {
                    "id": f"OPT-{code}-1",
                    "category": category,
                    "scored_as": ["COMM"],
                    "delivery": "scripted",
                    "stem": PRIVATE,
                }
                for code, category in zip(("RAP", "HID", "PER", "SYS"), categories, strict=True)
            ],
        },
        "specialties/internal-medicine/pack.yaml": {
            "id": "internal-medicine",
            "name": "Synthetic Medicine",
            "status": "active",
            "version": "synthetic-1",
            "interviewer_role": PRIVATE,
            "blocks": {
                "15": {
                    "open": 2,
                    "competency": 6,
                    "application": 3,
                    "fit": 2,
                    "applicant_questions": 2,
                },
                "30": {
                    "open": 3,
                    "competency": 13,
                    "application": 6,
                    "fit": 3,
                    "applicant_questions": 3,
                    "close": 2,
                },
            },
            "fixed_items": {
                "open": ["COMM-1"],
                "fit": ["FIT-1", "FIT-2"],
                "fit_if_time": ["FIT-3"],
                "applicant_questions": ["FIT-4"],
            },
            "application_block": {
                "cv_questions": {"min": 2, "max": 3},
                "red_flag": {"max": 1, "ask_once": True},
                "img_usce_question": {"max": 1, "applicant_type": "img"},
            },
            "random_draw": {
                "count": 9,
                "eligible_pools": ["core", "extended"],
                "exclude_ids": list(fixed),
                "required_domains": ["PROF", "TEAM", "SELF", "REAS", "LEAD"],
                "fill": {"method": "weighted_by_domain_weight", "max_per_domain": 3},
                "optional_slot": {"source": "core/optional_items.yaml", "max_items": 1},
                "styles_filter": {
                    "traditional": "G",
                    "behavioral": "B",
                    "situational_ethics": "S",
                    "fallback": "Synthetic fallback",
                },
                "avoid_repeats": {
                    "scope": "random_draw_only",
                    "lookback_interviews": 1,
                    "fallback": "Synthetic fallback",
                },
                "log_item_ids": True,
            },
            "delivery": {"scripted": PRIVATE, "natural": PRIVATE},
            "default_probes": {key: [PRIVATE] for key in ("G", "B", "S")},
            "paired_followups": [{"domain": "COMM", "g": PRIVATE, "b": PRIVATE}],
            "program_type_effects": {"weight_adjustments": None},
            "settings": {
                "blinded_mode": False,
                "format": "traditional_structured_hybrid",
                "interviewer_subspecialty": None,
            },
        },
        "specialties/internal-medicine/domains.yaml": {
            "version": "synthetic-1",
            "scale": {"min": 1, "max": 5, "step": 0.5, "best": 5},
            "weights_note": PRIVATE,
            "domains": [
                {
                    "id": domain,
                    "name": f"Synthetic {domain}",
                    "weight": 0.125,
                    "judging": PRIVATE,
                    "anchors": {key: PRIVATE for key in ("1", "3", "5")},
                }
                for domain in DOMAINS
            ],
            "global": {
                "id": "GLOBAL",
                "question": PRIVATE,
                "labels": {str(n): PRIVATE for n in range(1, 6)},
                "consistency_rule": PRIVATE,
                "reported_separately": True,
            },
            "display_flags_default": {
                "show_domain_scores": True,
                "show_weighted_average": True,
                "show_global_rating": True,
            },
        },
        "specialties/internal-medicine/questions.yaml": {
            "version": "synthetic-1",
            "questions": questions,
        },
        "specialties/internal-medicine/vocabulary.yaml": {
            "version": "synthetic-1",
            "terms": [PRIVATE],
            "general": [{"key": "synthetic", "value": PRIVATE}],
        },
    }
    for relative, document in documents.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    for relative in (
        "core/interviewer.md",
        "core/evaluator.md",
        "core/setup_planner.md",
        "core/director_v2.md",
        "core/voice_v2.md",
        "specialties/internal-medicine/interviewer.md",
        "specialties/internal-medicine/evaluator.md",
    ):
        (root / relative).write_text(f"# Synthetic instruction\n\n{PRIVATE}\n", encoding="utf-8")
    (root / "RELEASE").write_text("synthetic-release\n", encoding="utf-8")
    (root / "README.md").write_text("Synthetic non-runtime documentation\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("Synthetic non-runtime agent instruction\n", encoding="utf-8")
    return root
