"""Move the existing session-owned setup lease into the private ticket phase."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Request
from matchwise_core.instructions import InstructionSets
from matchwise_core.interview_contracts import EvaluatorInputs, LiveContext, StartRequest
from matchwise_core.selection import NaturalItem

from ..cv.auth import SessionBinding, authenticate
from ..cv.errors import CvError
from ..cv.service import CvService, OwnedSetup
from .ports import InterviewError, Principal, ReviewedSetup


class ReviewedSetupAdapter:
    def __init__(self, cv: CvService, instructions: InstructionSets) -> None:
        self.cv = cv
        self.instructions = instructions

    @staticmethod
    async def _binding(request: Request | None, owner: Principal) -> SessionBinding:
        if request is None or not owner.session_key:
            raise InterviewError("unauthorized")
        binding = await authenticate(request)
        if binding.owner_id != owner.user_id or binding.session_key != owner.session_key:
            raise InterviewError("unauthorized")
        return binding

    def _reviewed(self, owned: OwnedSetup, owner: Principal, start: StartRequest) -> ReviewedSetup:
        configuration = owned.configuration
        if configuration is None or not owned.review_delivered or not owned.can_start():
            raise InterviewError("setup_unavailable")
        if any(
            getattr(configuration, name) != getattr(start, name)
            for name in ("specialty", "applicant_type", "program_type", "styles", "target_minutes")
        ):
            raise InterviewError("setup_mismatch")
        live = owned.live()
        domains = {
            domain.id for domain in self.instructions.specialties[start.specialty].domains.domains
        }
        forbidden_ids = {
            question.id
            for question in self.instructions.specialties[start.specialty].questions.questions
        } | {item.id for item in self.instructions.core.optional_items.items}
        application: list[NaturalItem] = []
        template_domains = {
            item.id: item.scored_as
            for item in self.instructions.core.cv_question_templates.templates
        }
        template_domains.update(
            {
                f"/img_usce_verification/{index}": ("APP",)
                for index, _ in enumerate(
                    self.instructions.core.cv_question_templates.img_usce_verification
                )
            }
        )
        for question in live.cv_questions:
            if (
                question.id is None
                or question.id in forbidden_ids
                or question.id.startswith("RF-")
                or (
                    question.template_ref is not None
                    and (
                        question.template_ref not in template_domains
                        or question.domains != template_domains[question.template_ref]
                    )
                )
                or (
                    not question.domains
                    and not any(
                        template.id == question.template_ref and not template.scored_as
                        for template in self.instructions.core.cv_question_templates.templates
                    )
                )
                or not set(question.domains) <= domains
                or not 1 <= len(question.probes) <= 2
            ):
                raise InterviewError("setup_unavailable")
            application.append(
                NaturalItem(
                    question.id,
                    "application",
                    question.text,
                    question.text,
                    tuple(probe.text for probe in question.probes),
                    None,
                    domains=question.domains,
                )
            )
        flag_id = live.red_flag.type_id if live.red_flag is not None else None
        if live.red_flag is not None and flag_id not in {
            flag.id for flag in self.instructions.core.cv_question_templates.red_flag_protocol.types
        }:
            raise InterviewError("setup_unavailable")
        return ReviewedSetup(
            context=LiveContext(
                applicant_type=configuration.applicant_type,
                program_type=configuration.program_type,
                styles=configuration.styles,
                program_name=configuration.program_name,
                program_notes=configuration.program_notes,
                applicant_summary=(
                    live.cv_profile.model_dump_json(by_alias=True)
                    if live.cv_profile is not None
                    else ""
                ),
                inferred_context="\n".join(fragment.text for fragment in live.inferred_context),
            ),
            application_items=tuple(application),
            red_flag_id=flag_id,
            evaluator_inputs=EvaluatorInputs(
                cv_text=owned.cv.text if owned.cv is not None else None,
                personal_statement_text=(
                    owned.personal_statement.text
                    if owned.personal_statement is not None
                    else owned.documents.personal_statement_text
                ),
            ),
            session_key=owner.session_key,
            red_flag_wording=live.red_flag.text if live.red_flag is not None else None,
        )

    async def validate(
        self, request: Request | None, setup_id: UUID, owner: Principal, start: StartRequest
    ) -> None:
        failure: str | None = None
        owned = None
        try:
            binding = await self._binding(request, owner)
            owned = self.cv.store.read(binding, setup_id)
            if not 0 <= len(self._reviewed(owned, owner, start).application_items) <= 3:
                raise InterviewError("incompatible")
        except CvError as error:
            failure = "forbidden" if error.code == "forbidden" else "setup_unavailable"
        except ValueError:
            failure = "setup_unavailable"
        except InterviewError as error:
            failure = error.code
        finally:
            owned = None
        if failure is not None:
            raise InterviewError(failure)

    @asynccontextmanager
    async def claim(
        self, request: Request | None, setup_id: UUID, owner: Principal, start: StartRequest
    ) -> AsyncIterator[ReviewedSetup]:
        failure: str | None = None
        reviewed = None
        try:
            await self._binding(request, owner)
            assert request is not None
            async with self.cv.claim(request, setup_id) as lease:
                reviewed = self._reviewed(lease.value, owner, start)
                yield reviewed
        except CvError as error:
            failure = "forbidden" if error.code == "forbidden" else "setup_unavailable"
        except ValueError:
            failure = "setup_unavailable"
        except InterviewError as error:
            failure = error.code
        finally:
            reviewed = None
        if failure is not None:
            raise InterviewError(failure)
