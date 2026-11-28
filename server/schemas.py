from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

Block = Literal["hero", "coupon", "products"]
Identity = Literal["member", "regular", "guest"]
SessionToken = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
RevisionNumber = Annotated[int, Field(strict=True, ge=1)]
Money = Annotated[float, Field(ge=0, le=100_000_000, allow_inf_nan=False)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Campaign(Payload):
    title: str = Field(min_length=1, max_length=120)
    subtitle: str = Field(max_length=500)
    threshold: Money
    discount: Money
    stock: int = Field(strict=True, ge=0, le=10_000_000)
    membersOnly: StrictBool
    startsAt: str = Field(max_length=64)
    claimLabel: str = Field(min_length=1, max_length=36)
    claimedLabel: str = Field(min_length=1, max_length=36)
    recoverTimeout: StrictBool
    blocks: list[Block] = Field(min_length=1, max_length=3)

    @field_validator("blocks")
    @classmethod
    def unique_blocks(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("区块不能重复")
        return value

    @field_validator("startsAt")
    @classmethod
    def timestamp_with_timezone(cls, value):
        if value:
            try:
                instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("开始时间必须是 ISO 格式") from None
            if instant.utcoffset() is None:
                raise ValueError("开始时间需要包含时区偏移")
        return value

    @model_validator(mode="after")
    def valid_offer(self):
        if self.discount <= 0 or (self.threshold and self.discount > self.threshold):
            raise ValueError("优惠金额必须大于零，且不得高于非零门槛")
        return self


def initial_campaign():
    return Campaign(
        title="会员生活节", subtitle="精选好物，会员好礼限时领",
        threshold=200, discount=30, stock=1000, membersOnly=True, startsAt="",
        claimLabel="立即领取", claimedLabel="已领取", recoverTimeout=False,
        blocks=["hero", "coupon", "products"],
    ).model_dump()


class Mutation(Payload):
    revision: RevisionNumber


class Draft(Mutation):
    config: Campaign
    note: str = Field(default="手动更新活动", min_length=1, max_length=500)


class Generate(Mutation):
    prompt: str = Field(min_length=1, max_length=4000)
    selected: Literal["hero", "coupon", "products", "claimLabel", "claimedLabel"] | None = None


class Restore(Mutation):
    target: RevisionNumber


class Claim(Payload):
    identity: Identity
    session: SessionToken
