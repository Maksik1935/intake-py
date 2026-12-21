from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StrictBool,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.models import Role, Status

Name = Annotated[str, Field(min_length=2, max_length=80)]
ShortText = Annotated[str, Field(max_length=500)]
Title = Annotated[str, Field(min_length=3, max_length=120)]
LongText = Annotated[str, Field(max_length=5000)]
Body = Annotated[str, Field(min_length=1, max_length=2000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Patch(Input):
    """PATCH: хотя бы одно поле, явный null запрещён."""

    model_config = ConfigDict(json_schema_extra={"minProperties": 1})

    @model_validator(mode="after")
    def check_patch(self) -> Self:
        changes = self.model_dump(exclude_unset=True)
        if not changes or None in changes.values():
            raise ValueError("Передайте хотя бы одно поле без null")
        return self


class Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class FieldError(BaseModel):
    field: str
    message: str


class Error(BaseModel):
    code: str
    message: str
    fields: list[FieldError] | SkipJsonSchema[None] = None


class Health(BaseModel):
    status: Literal["ok"]


class Csrf(BaseModel):
    csrf_token: str


class Credentials(BaseModel):
    # Без str_strip_whitespace: пробелы в пароле значимы.
    model_config = ConfigDict(extra="forbid")

    email: Annotated[EmailStr, Field(max_length=254)]
    password: Annotated[SecretStr, Field(min_length=12, max_length=128)]

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def lowercase(cls, value: str) -> str:
        return value.lower()


class User(Read):
    id: UUID
    email: str
    role: Role
    active: bool


class UserPatch(Patch):
    role: Literal["CLIENT", "REVIEWER"] | SkipJsonSchema[None] = None
    active: StrictBool | SkipJsonSchema[None] = None


class CategoryCreate(Input):
    name: Name
    description: ShortText = ""


class CategoryPatch(Patch):
    name: Name | SkipJsonSchema[None] = None
    description: ShortText | SkipJsonSchema[None] = None
    active: StrictBool | SkipJsonSchema[None] = None


class Category(Read):
    id: UUID
    name: str
    description: str
    active: bool


class RequestCreate(Input):
    category_id: UUID
    title: Title
    description: LongText = ""


class RequestPatch(Patch):
    category_id: UUID | SkipJsonSchema[None] = None
    title: Title | SkipJsonSchema[None] = None
    description: LongText | SkipJsonSchema[None] = None


class Request(Read):
    id: UUID
    category_id: UUID
    category_name: str
    client_id: UUID
    reviewer_id: UUID | None
    title: str
    description: str
    status: Status
    created_at: datetime
    updated_at: datetime


class Assignment(Input):
    reviewer_id: UUID


class Reason(Input):
    reason: Body


class CommentCreate(Input):
    body: Body
    internal: StrictBool = False


class Comment(Read):
    id: UUID
    request_id: UUID
    author_id: UUID
    body: str
    internal: bool
    created_at: datetime


class Audit(Read):
    id: UUID
    actor_id: UUID | None
    target_id: UUID
    action: str
    created_at: datetime


class Dashboard(BaseModel):
    DRAFT: int
    SUBMITTED: int
    IN_REVIEW: int
    CHANGES_REQUESTED: int
    COMPLETED: int
    REJECTED: int


class Attachment(Read):
    id: UUID
    request_id: UUID
    filename: str
    size: int
    media_type: Literal["application/pdf", "image/jpeg", "image/png"]
