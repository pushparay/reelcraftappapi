from pydantic import BaseModel, Extra


class RequestBaseModel(BaseModel):
    """Base for request DTOs: unknown fields are rejected, strings stripped."""

    class Config:
        extra = Extra.forbid
        anystr_strip_whitespace = True
        use_enum_values = True


class ResponseBaseModel(BaseModel):
    """Base for response DTOs: built from ORM objects."""

    class Config:
        orm_mode = True
        use_enum_values = True

    def to_dict(self):
        return self.dict()
