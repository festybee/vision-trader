from pydantic import BaseModel, EmailStr, Field


class UserBase(BaseModel):
    email: EmailStr
    


class UserCreate(UserBase):
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="User password (8-128 characters)"
    )

class UserLogin(UserBase):
    password: str = Field(
        ...,
        min_length=8,
        max_length=128
    )

class UserResponse(BaseModel):
    id: int
    email: EmailStr

    class Config:
        from_attributes = True
