# Triage agent image. Build from triage-agent/: docker build -t triage-agent triage-agent/
ARG PYTHON_IMAGE=python:3.14-slim@sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76

FROM ${PYTHON_IMAGE} AS build
RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM ${PYTHON_IMAGE}
ENV PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH
COPY --from=build /venv /venv
COPY agent /srv/agent
COPY providers /srv/providers
COPY tools /srv/tools
WORKDIR /srv
USER 10001:10001
EXPOSE 8080
CMD ["uvicorn", "agent.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
