FROM debian:trixie-slim AS base

LABEL org.opencontainers.image.title="Project Hoardon" \
      org.opencontainers.image.source="https://github.com/gsbcamargo/project-hoardon"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/tracker \
    XDG_DATA_HOME=/data \
    XDG_CACHE_HOME=/tmp/cache

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates python3 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --user-group --no-create-home tracker \
    && install -d -o tracker -g tracker /data \
    && mkdir -p "/home/tracker/.config/unity3d/Elder Game" /game/ChatLogs /game/Reports \
    && ln -s /game "/home/tracker/.config/unity3d/Elder Game/Project Gorgon"

WORKDIR /data
USER tracker
ENTRYPOINT ["/usr/bin/python3", "/opt/tracker/tracker.py"]
CMD ["--help"]

# .dockerignore allows only the runtime Python modules into the build context.
FROM base AS cli
COPY desktop.py tracker.py /opt/tracker/
COPY hoardon/ /opt/tracker/hoardon/

FROM base AS gtk
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
USER tracker

# Only the optional loot-panel commands need OpenCV and Tesseract.
FROM gtk AS ocr
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3-opencv ffmpeg tesseract-ocr tesseract-ocr-eng x11-utils \
    && rm -rf /var/lib/apt/lists/*
USER tracker
COPY desktop.py tracker.py /opt/tracker/
COPY hoardon/ /opt/tracker/hoardon/

FROM gtk AS desktop
COPY desktop.py tracker.py /opt/tracker/
COPY hoardon/ /opt/tracker/hoardon/
ENTRYPOINT ["/usr/bin/python3", "/opt/tracker/desktop.py"]
CMD ["--log-dir", "/game/ChatLogs"]
