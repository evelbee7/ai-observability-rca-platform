# Shared image for every Python service in the platform.
# One image, many commands (12-factor): each compose service only overrides
# `working_dir` and `command`.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY rca_common ./rca_common
COPY services ./services
COPY benchmark ./benchmark
COPY db ./db
COPY scripts ./scripts
RUN pip install --no-cache-dir . && mkdir -p /data

# Non-root runtime user; /data holds the Drain3 persistence state.
RUN useradd --create-home --uid 10001 platform \
    && chown -R platform /data
USER platform

ENTRYPOINT []
