from pydantic import BaseModel, Field


class CreateCardRequest(BaseModel):
    contentHtml: str = Field(max_length=20000)
    x: float
    y: float


class UpdateCardRequest(BaseModel):
    contentHtml: str = Field(max_length=20000)


class MoveCardRequest(BaseModel):
    x: float
    y: float
