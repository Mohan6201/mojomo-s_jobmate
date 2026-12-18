import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
FactText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
FactKind = Literal["name", "email", "phone", "skill", "experience", "experience_years", "education", "link"]
Channel = Literal["employer_ats", "linkedin", "naukri", "internshala", "email"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(StrictModel):
    email: Annotated[str, Field(min_length=1, max_length=254)]
    password: str = Field(min_length=1, max_length=256, repr=False)


class OwnerSetup(StrictModel):
    email: Annotated[str, Field(min_length=1, max_length=254)]
    setup_token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)
    password: str = Field(min_length=12, max_length=256, repr=False)


class MemberRegister(StrictModel):
    email: Annotated[str, Field(min_length=1, max_length=254)]
    password: str = Field(min_length=12, max_length=256, repr=False)
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class ManualFact(StrictModel):
    kind: FactKind
    value: FactText

    @model_validator(mode="after")
    def validate_total_experience(self):
        if self.kind == "experience_years" and (
            not re.fullmatch(r"\d{1,2}(?:\.\d{1,2})?", self.value) or float(self.value) > 75
        ):
            raise ValueError("Enter confirmed total experience as a number from 0 to 75")
        return self


class ProfileApproval(StrictModel):
    expected_revision: int | None = Field(ge=1)
    resume_id: UUID | None = None
    approved_candidate_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=300)
    manual_facts: list[ManualFact] = Field(default_factory=list, max_length=300)


class Salary(StrictModel):
    annual_amount: int = Field(gt=0, le=100_000_000)
    currency: Literal["INR", "USD", "EUR", "GBP", "CAD", "AUD", "SGD"]


class SalaryInput(StrictModel):
    amount: int = Field(gt=0, le=100_000_000)
    currency: Literal["INR", "USD", "EUR", "GBP", "CAD", "AUD", "SGD", "AED"] = "INR"
    period: Literal["year", "month", "hour"] = "year"
    confirmed: bool = False


class Authorization(StrictModel):
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    status: Literal["authorized", "requires_sponsorship", "unknown"]


class DetailedAuthorization(StrictModel):
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    authorized: Literal["yes", "no", "not_sure"] = "not_sure"
    sponsorship_now: Literal["yes", "no", "not_sure"] = "not_sure"
    sponsorship_later: Literal["yes", "no", "not_sure"] = "not_sure"


class NotificationPreferences(StrictModel):
    job_digest: bool = True
    review_reminders: bool = True
    outreach_reminders: bool = True


class ChannelPreferences(StrictModel):
    enabled: bool = False
    daily_limit: int = Field(default=5, ge=0, le=10)
    outreach_limit: int = Field(default=0, ge=0, le=5)


class LocationPriority(StrictModel):
    location: Short
    mode: Literal["remote", "hybrid", "onsite"]


class Preferences(StrictModel):
    tailor_resume: bool = True
    reuse_answers: bool = False
    discovery_answer: str = Field(default="", max_length=600)
    career_goal_answer: str = Field(default="", max_length=600)
    location_priorities: list[LocationPriority] = Field(default_factory=list, max_length=25)
    outreach_tone: Literal["warm", "concise", "formal", "confident"] = "formal"
    target_roles: list[Short] = Field(default_factory=list, max_length=25)
    locations: list[Short] = Field(default_factory=list, max_length=25)
    work_modes: list[Literal["remote", "hybrid", "onsite"]] = Field(default_factory=list, max_length=3)
    employment_types: list[Literal["full_time", "part_time", "internship"]] = Field(
        default_factory=lambda: ["full_time"], max_length=3
    )
    target_stages: list[Short] = Field(default_factory=list, max_length=10)
    timeline: Literal["", "immediate", "1_month", "3_months", "6_months"] = ""
    open_to_relocate: bool | None = None
    nationality: str = Field(default="", max_length=120)
    current_salary: SalaryInput | None = None
    expected_salary: SalaryInput | None = None
    minimum_salary: Salary | None = None
    notice_days: int | None = Field(default=None, ge=0, le=365)
    work_authorization: list[Authorization] = Field(default_factory=list, max_length=20)
    work_authorization_details: list[DetailedAuthorization] = Field(default_factory=list, max_length=20)
    channels: dict[Channel, ChannelPreferences] = Field(default_factory=dict)
    automation_mode: Literal["notify", "review", "autopilot"] = "review"
    approval_required: bool = True
    min_match_score: int = Field(default=75, ge=0, le=100)
    min_route_coverage: int = Field(default=60, ge=0, le=100)
    blocked_employers: list[Short] = Field(default_factory=list, max_length=100)
    target_seniorities: list[Literal["entry", "mid", "senior", "staff", "management"]] = Field(default_factory=list, max_length=5)
    target_categories: list[Short] = Field(default_factory=list, max_length=8)
    must_have_skills: list[Short] = Field(default_factory=list, max_length=15)
    avoid_keywords: list[Short] = Field(default_factory=list, max_length=25)
    notifications: NotificationPreferences = Field(default_factory=NotificationPreferences)
