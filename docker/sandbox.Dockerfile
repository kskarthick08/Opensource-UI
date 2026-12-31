# syntax=docker/dockerfile:1.7
# Image that the sandbox MCP server spawns per run (never a long-lived service).
# Build:  docker build -f docker/sandbox.Dockerfile -t moa-sandbox:latest .
# Packages are preinstalled because the container runs with --network none (no pip at run time).
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl

RUN pip install --no-cache-dir \
      numpy pandas matplotlib scipy seaborn scikit-learn sympy openpyxl pillow

RUN useradd --system --uid 10002 --create-home sandbox \
    && mkdir -p /work/out && chown -R sandbox:sandbox /work
USER sandbox
WORKDIR /work

# The sandbox MCP server runs this image with:
#   --network none --read-only --tmpfs /work:rw,size=64m --tmpfs /tmp:rw,size=64m
#   --memory 512m --cpus 1 --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges
# Code is written to /work/main.py; files saved to /work/out are collected and uploaded to MinIO.
CMD ["python", "/work/main.py"]
