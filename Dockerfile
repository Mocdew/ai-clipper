# Clipsmith in a container: Python, ffmpeg with libass (captions), deno (YouTube) and the
# Python environment, ready to run. Everything still runs locally, inside the container.
#
#   docker build -t clipsmith .
#   docker run --rm -v "$PWD:/work" -v clipsmith-models:/opt/clipsmith/models \
#       clipsmith run "<url or file in this folder>" --clips 5 --ai heuristic
#
# Clips land in ./clips-output on your computer. The second -v keeps the Whisper model
# between runs (it's downloaded once, ~500 MB for "small").
FROM python:3.12-slim

# Debian's ffmpeg is built with libass, so captions can be burned in.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
COPY --from=denoland/deno:bin-2.9.8 /deno /usr/local/bin/deno

ENV AI_CLIPPER_HOME=/opt/clipsmith \
    HF_HOME=/opt/clipsmith/models \
    PYTHONUNBUFFERED=1

# The Python packages first, so changing the code doesn't redo this (slow) layer.
COPY scripts/setup_env.py scripts/requirements.txt scripts/requirements.lock /app/scripts/
RUN python3 /app/scripts/setup_env.py --no-gpu \
 && rm -rf /root/.cache

COPY . /app
WORKDIR /work
ENTRYPOINT ["python3", "/app/scripts/clipper_cli.py"]
CMD ["--help"]
