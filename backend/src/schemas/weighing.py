from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.inputs import Code

Ticket = Annotated[str, Field(pattern=r"^[A-Z0-9][A-Z0-9-]{0,19}$")]


class Reading(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    scale: Literal["pre", "post"]
    ticket: Ticket
    tray: Code
    grams: int = Field(ge=1, le=2_000_000)


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    readings: list[Reading] = Field(default_factory=list, max_length=200)
    seal: bool = False


class WeighingBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: Code
    trays: list[Code] = Field(min_length=1, max_length=200)
    minimum_loss_per_mille: int = Field(ge=0, le=999)
    maximum_loss_per_mille: int = Field(ge=1, le=1000)

    @model_validator(mode="after")
    def unique_policy(self):
        if len(set(self.trays)) != len(self.trays):
            raise ValueError("同一批次内托盘编号必须唯一")
        if self.minimum_loss_per_mille > self.maximum_loss_per_mille:
            raise ValueError("失水上限必须不低于下限")
        return self
