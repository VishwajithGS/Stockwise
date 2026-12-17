from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel


def _blank_to_none(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


class SupplierBase(BaseModel):
    contact_name: str | None = Field(default=None, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=50)

    @field_validator("contact_name", "email", "phone", mode="before")
    @classmethod
    def blank_to_none(cls, v):
        return _blank_to_none(v)


class SupplierCreate(SupplierBase):
    name: str = Field(min_length=1, max_length=200)
    avg_lead_time_days: float = Field(7.0, ge=0, le=365)
    lead_time_std_days: float = Field(0.0, ge=0, le=365)
    is_synthetic: bool = False

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v


class SupplierUpdate(SupplierBase):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    avg_lead_time_days: float | None = Field(default=None, ge=0, le=365)
    lead_time_std_days: float | None = Field(default=None, ge=0, le=365)
    is_synthetic: bool | None = None


class SupplierSummary(ORMModel):
    id: int
    name: str
    is_synthetic: bool


class SupplierRead(ORMModel):
    id: int
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    avg_lead_time_days: float
    lead_time_std_days: float
    is_synthetic: bool
    product_count: int = 0
    created_at: datetime
    updated_at: datetime
