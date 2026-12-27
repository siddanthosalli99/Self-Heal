# One Dockerfile for the three services and the public page. Build from app/:
#   docker build --build-arg SERVICE=api -t demo-api app/
ARG PYTHON_IMAGE=python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76

FROM ${PYTHON_IMAGE} AS build
RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM ${PYTHON_IMAGE}
ARG SERVICE
ENV SERVICE_NAME=${SERVICE} PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH \
    PROMETHEUS_DISABLE_CREATED_SERIES=true
COPY --from=build /venv /venv
COPY common/app_common.py ${SERVICE}/ /srv/
WORKDIR /srv
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
