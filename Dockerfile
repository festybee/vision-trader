FROM python:3.11

WORKDIR /app
COPY . .
RUN pip install -r requirements.txt

RUN mkdir -p /app/logs
CMD ["sh", "-c", "python -c 'from app.database import engine; from app.models import Base; Base.metadata.create_all(bind=engine)' && uvicorn app.main:app --host 0.0.0.0 --port 8000"]