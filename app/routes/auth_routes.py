from fastapi import APIRouter, HTTPException, status, Depends, Request
from sqlalchemy.orm import Session
from app import auth, models, schemas
from app.database import get_db
from jose import JWTError, jwt
from app.core.rate_limiter import limiter
import os

import logging
logger = logging.getLogger(__name__)


router = APIRouter(prefix="/auth", tags=["Authentication"])


# ---------- Register Route ----------
@router.post("/register")
def register(user: schemas.UserCreate, db: Session = Depends(get_db)):
    """
    Register a new user (free by default)
    """
    hashed_pw = auth.hash_password(user.password)
    new_user = models.User(
        email=user.email,
        password=hashed_pw,
        is_active=True,
        stripe_subscription_active=False  # free user
    )
    db.add(new_user)
    try:
        db.commit()
        db.refresh(new_user)
    except:
        db.rollback()
        raise HTTPException(status_code=400, detail="Email already registered")
    return {"id": new_user.id, "email": new_user.email}

# ---------- Login Route ----------

@router.post("/login")
@limiter.limit("5/minute")
async def login(request: Request, user: schemas.UserLogin, db: Session = Depends(get_db)):
    """
    Login user and return JWT token
    """
    db_user = db.query(models.User).filter(models.User.email == user.email).first()
    if not db_user or not auth.verify_password(user.password, db_user.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials"
        )

    # Create JWT token
    access_token = auth.create_access_token({"sub": db_user.email})
    refresh_token = auth.create_refresh_token({"sub": db_user.email})

    # Check if user is paid
    is_paid = True if os.getenv("ENV") == "development" else db_user.stripe_subscription_active

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "is_paid": is_paid
    }


@router.post("/refresh")
def refresh_token(refresh_token: str):
    try:
        payload = jwt.decode(refresh_token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])

        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid token type")

        new_access = auth.create_access_token({"sub": payload["sub"]})
        return {"access_token": new_access}

    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")